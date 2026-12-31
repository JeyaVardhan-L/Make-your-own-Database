"""Chapter 10: nothing that was confirmed gets lost, and nothing else appears."""
import os
import random
import threading
import time

from tests.disk import Disk
from tests.harness import Client, Lesson, Parts, ServerError


class Kill(Lesson):
    """The server is killed. The operating system stays alive."""
    options = ("--pages", 64)

    def restart(self):
        self.server.kill()
        self.server = self.start(*self.options)
        return self.client(self.server, timeout=30)

    def test_a_commit_survives(self):
        db = self.client()
        db.ask("CREATE TABLE t (id integer PRIMARY KEY, x text)")
        db.ask("INSERT INTO t VALUES (1, 'one'), (2, 'two')")
        db.ask("BEGIN; UPDATE t SET x = 'new' WHERE id = 1; COMMIT")
        db.ask("BEGIN; UPDATE t SET x = 'never' WHERE id = 2; INSERT INTO t VALUES (3, 'never')")
        db = self.restart()
        self.assertEqual(db.rows("SELECT * FROM t ORDER BY id"), [["1", "new"], ["2", "two"]])
        db.ask("INSERT INTO t VALUES (3, 'three')")
        self.assertEqual(self.restart().rows("SELECT count(*) FROM t"), [["3"]])

    def test_tables_come_and_go(self):
        db = self.client()
        db.ask("CREATE TABLE a (id integer PRIMARY KEY, x integer); INSERT INTO a SELECT n, n % 7 FROM generate_series(1, 900) AS n")
        db.ask("CREATE INDEX ON a (x); ANALYZE")
        db.ask("CREATE TABLE b (id integer UNIQUE); DROP TABLE b")
        db = self.restart()
        self.assertEqual(db.rows("SELECT count(*) FROM a WHERE x = 3"), [["129"]])
        self.fails("42P01", db, "SELECT * FROM b")
        self.fails("23505", db, "INSERT INTO a VALUES (5, 5)")
        db.ask("CREATE TABLE b (id integer UNIQUE)")
        db.ask("DROP TABLE a")
        db = self.restart()
        self.fails("42P01", db, "SELECT * FROM a")
        self.assertEqual(db.rows("SELECT count(*) FROM b"), [["0"]])

    def test_a_large_transaction_that_never_ends(self):
        """It does not fit into the pool, so its pages are in the files already."""
        db = self.client(timeout=60)
        db.ask("CREATE TABLE t (id integer PRIMARY KEY, x text); INSERT INTO t SELECT n, 'old' FROM generate_series(1, 2000) AS n")
        db.ask("BEGIN; UPDATE t SET x = 'a new text that is a good deal longer than the old one was'")
        db = self.restart()
        self.assertEqual(db.rows("SELECT x, count(*) FROM t GROUP BY x"), [["old", "2000"]])

    def test_a_damaged_end_of_the_log(self):
        db = self.client()
        db.ask("CREATE TABLE t (id integer); INSERT INTO t VALUES (1)")
        self.server.kill()
        logs = sorted(self.folder.glob("*.log"))
        if not logs:
            self.skipTest("the log is somewhere else")
        with open(logs[-1], "ab") as file:
            file.write(os.urandom(300))
        self.assertEqual(self.restart().rows("SELECT * FROM t"), [["1"]])

    def test_the_log_does_not_grow_forever(self):
        db = self.client(timeout=60)
        db.ask("CREATE TABLE t (id integer PRIMARY KEY, x text)")
        for n in range(8):
            db.ask(f"INSERT INTO t SELECT n + {n * 1000}, 'some text that takes up space' FROM generate_series(1, 1000) AS n")
        size = sum(path.stat().st_size for path in self.folder.glob("*.log"))
        self.assertLess(size, 4_000_000)

    def test_killed_while_three_clients_buy(self):
        rng, confirmed, wrong = random.Random(10), set(), []
        db = self.client()
        db.ask("CREATE TABLE concerts (id integer PRIMARY KEY, free integer); INSERT INTO concerts VALUES (0, 9000), (1, 9000), (2, 9000);"
               "CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer)")

        def buy(port, who, order):
            client = Client(port, timeout=10)
            try:
                while True:
                    client.ask(f"BEGIN; UPDATE concerts SET free = free - 1 WHERE id = {who}; INSERT INTO orders VALUES ({order}, {who}); COMMIT")
                    confirmed.add(order)
                    order += 3
            except ServerError as problem:
                wrong.append(f"{problem.code} {problem}")
            except OSError:
                client.close()

        for number in range(1, 4):
            threads = [threading.Thread(target=buy, args=(self.server.port, who, number * 30000 + who)) for who in range(3)]
            for thread in threads:
                thread.start()
            time.sleep(rng.uniform(0.2, 0.7))
            self.server.kill()
            for thread in threads:
                thread.join()
            self.assertEqual(wrong, [], "the server gave errors before it was killed")
            db = self.restart()
            there = {int(n) for n, in db.rows("SELECT id FROM orders")}
            self.assertLessEqual(confirmed, there, "a confirmed order is missing")
            self.assertLessEqual(len(there - confirmed), 3, "orders that nobody made")
            self.assertEqual(int(db.rows("SELECT 27000 - sum(free) FROM concerts")[0][0]), len(there), "seats and orders do not fit")
            confirmed |= there


class PowerCut(Parts):
    """A simulated disk forgets what was not forced to it."""
    runs, photos = 4, 8

    def test_power_cuts(self):
        for seed in range(self.runs):
            with self.subTest(seed=seed):
                self.one_run(random.Random(seed), self.folder / str(seed))

    @staticmethod
    def ask(session, sql):
        return [list(result.rows) for result in session.run(sql)][-1]

    def one_run(self, rng, folder):
        """Three sessions move money and leave marks with every transaction."""
        ask, database = self.ask, self.load("database")
        done, doubt, moved = set(), [None], {}
        disk = Disk(folder, rng, note=lambda: (set(done), doubt[0]))
        with disk:
            db = database.Database(str(folder), 16)
            ask(db.session(), "CREATE TABLE account (id integer PRIMARY KEY, money integer); CREATE INDEX ON account (money);"
                "INSERT INTO account SELECT n, 100 FROM generate_series(0, 29) AS n;"
                "CREATE TABLE mark (id integer PRIMARY KEY, note text); CREATE INDEX ON mark (note)")
            disk.wanted = self.photos
            sessions, busy = [db.session() for _ in range(3)], [None] * 3
            for number in rng.sample(range(10000), 60):
                k = rng.randrange(3)
                if busy[k] is None:
                    a, b, much = k * 10 + rng.randrange(10), k * 10 + rng.randrange(10), rng.randrange(1, 9)
                    notes = ["".join(rng.choices("abcdefgh", k=4)) * rng.randrange(1, 220) for _ in range(rng.randrange(1, 50))]
                    moved[number], busy[k] = (a, b, much, notes), number
                    ask(sessions[k], f"BEGIN; UPDATE account SET money = money - {much} WHERE id = {a}")
                    ask(sessions[k], f"INSERT INTO mark VALUES {', '.join(f"({number * 100 + i}, '{note}')" for i, note in enumerate(notes))}")
                    ask(sessions[k], f"UPDATE account SET money = money + {much} WHERE id = {b}")
                else:
                    mine, busy[k] = busy[k], None
                    if rng.random() < 0.8:
                        doubt[0] = mine
                        ask(sessions[k], "COMMIT")
                        done.add(mine)
                        doubt[0] = None
                        if len(done) in (6, 12, 18):
                            disk.photo()       # right after an answer
                    else:
                        ask(sessions[k], "ROLLBACK")
            db.close()
        self.assertTrue(disk.photos)
        for place, (confirmed, maybe) in disk.photos:
            self.look(database.Database(str(place), 16), confirmed, maybe, moved)
            db = database.Database(str(place), 16)
            self.assertEqual(ask(db.session(), "SELECT note FROM mark WHERE id = -1"), [("after",)])
            db.close()

    def look(self, db, confirmed, maybe, moved):
        ask, session = self.ask, db.session()
        marks = dict(ask(session, "SELECT id, note FROM mark"))
        there = {n // 100 for n in marks}
        self.assertLessEqual(confirmed, there, "a confirmed transaction is missing")
        self.assertLessEqual(there, confirmed | {maybe}, "a transaction that never committed")
        model = dict.fromkeys(range(30), 100)
        for number in there:
            a, b, much, notes = moved[number]
            model[a] -= much
            model[b] += much
            self.assertEqual([marks.pop(number * 100 + i, None) for i in range(len(notes))], notes)
            self.assertEqual(ask(session, f"SELECT note FROM mark WHERE id = {number * 100}"), [(notes[0],)])
        self.assertEqual(marks, {})
        self.assertEqual(dict(ask(session, "SELECT id, money FROM account")), model)
        ask(session, "ANALYZE")
        by_note = ask(session, "SELECT note FROM mark WHERE note >= 'c' AND note < 'd'")
        self.assertEqual(sorted(x for x, in by_note), sorted(x for n in there for x in moved[n][3] if x[0] == "c"),
                         "an index and its table do not fit")
        for n in range(0, 30, 5):
            self.assertIn((n,), ask(session, f"SELECT id FROM account WHERE money = {model[n]}"))
        ask(session, "INSERT INTO mark VALUES (-1, 'after')")
        db.close()
