"""Chapter 12: garbage goes, everything else stays."""
import random
import threading
import time

import tests.test_10_log as before
from tests.harness import Client, Lesson, ServerError


class Cleaning(Lesson):
    options = ("--nap", 3600)      # only when we ask for it

    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=60)

    def size(self):
        """Bytes in the files of tables and indexes."""
        self.server.kill()         # a restart brings the files up to date
        self.server = self.start(*self.options)
        self.db = self.client(timeout=60)
        return sum(path.stat().st_size for path in self.folder.glob("*.db"))

    def page(self, sql):
        return int(self.db.rows(sql)[0][0].strip("()").split(",")[0])

    def fill(self, count=2000):
        self.db.ask("CREATE TABLE t (id integer PRIMARY KEY, x integer, note text); CREATE INDEX ON t (x)")
        self.db.ask(f"INSERT INTO t SELECT n, n % 10, 'some text for order ' || n FROM generate_series(1, {count}) AS n")

    def test_the_file_stops_growing(self):
        self.fill()
        self.db.ask("UPDATE t SET x = x + 1")
        self.db.ask("VACUUM t")
        self.db.ask("UPDATE t SET x = x + 1")
        self.db.ask("VACUUM")
        first = self.size()
        for _ in range(4):
            self.db.ask("VACUUM; UPDATE t SET x = x + 1")
        self.assertLess(self.size(), first * 1.2)
        self.assertEqual(self.db.rows("SELECT count(*), sum(x) FROM t"), [["2000", str(9000 + 6 * 2000)]])
        self.assertEqual(self.db.rows("SELECT id, note FROM t WHERE x = 7 AND id < 20 ORDER BY id"),
                         [["1", "some text for order 1"], ["11", "some text for order 11"]])

    def test_deleted_and_rolled_back(self):
        self.fill()
        last = self.page("SELECT ctid FROM t WHERE id = 2000")
        self.db.ask("DELETE FROM t WHERE id > 1000; VACUUM")
        self.db.ask("INSERT INTO t SELECT n, 5, 'some text for order ' || n FROM generate_series(3001, 3900) AS n")
        self.assertLessEqual(self.page("SELECT ctid FROM t WHERE id = 3900"), last)
        self.db.ask("BEGIN; INSERT INTO t SELECT n, 5, 'never' FROM generate_series(5001, 7000) AS n; ROLLBACK")
        self.db.ask("VACUUM")
        full = self.size()
        self.db.ask("VACUUM; INSERT INTO t SELECT n, 5, 'yes' FROM generate_series(5001, 7000) AS n")
        self.assertLess(self.size(), full * 1.1)
        self.assertEqual(self.db.rows("SELECT count(*) FROM t WHERE note = 'yes'"), [["2000"]])
        self.fails("23505", self.db, "INSERT INTO t VALUES (5001, 1, '')")
        self.assertEqual(self.db.ask("INSERT INTO t VALUES (1500, 1, 'free again')")[0].tag, "INSERT 0 1")

    def test_an_old_reader_keeps_what_it_sees(self):
        self.fill(1000)
        reader = self.client()
        reader.ask("BEGIN ISOLATION LEVEL REPEATABLE READ")
        first = reader.rows("SELECT id, x, note FROM t ORDER BY id")
        for _ in range(3):
            self.db.ask("UPDATE t SET x = x + 1, note = 'new'; VACUUM")
        self.db.ask("DELETE FROM t WHERE id > 500; VACUUM; INSERT INTO t SELECT n, 0, 'newer' FROM generate_series(501, 1000) AS n; VACUUM")
        self.assertEqual(reader.rows("SELECT id, x, note FROM t ORDER BY id"), first)
        self.assertEqual(reader.rows("SELECT note FROM t WHERE id = 700"), [["some text for order 700"]])
        self.assertEqual(len(reader.rows("SELECT id FROM t WHERE x = 3")), 100)
        reader.ask("COMMIT")
        self.db.ask("VACUUM")
        place = self.page("SELECT ctid FROM t WHERE id = 1")
        for _ in range(3):
            self.db.ask("UPDATE t SET x = x + 1; VACUUM")
        self.assertLess(abs(self.page("SELECT ctid FROM t WHERE id = 1") - place), 60)

    def test_somebody_waits_while_the_vacuum_runs(self):
        self.fill(100)
        a, b = self.client(), self.client(timeout=30)
        a.ask("BEGIN; UPDATE t SET x = 100 WHERE id = 1")
        answer = []
        thread = threading.Thread(target=lambda: answer.append(b.ask("UPDATE t SET x = x + 1 WHERE id = 1")[0].tag))
        thread.start()
        time.sleep(0.2)
        a.ask("UPDATE t SET x = x + 1 WHERE id = 1")
        for _ in range(3):
            self.db.ask("UPDATE t SET note = 'other' WHERE id > 1; VACUUM")
        a.ask("COMMIT")
        self.db.ask("VACUUM")
        thread.join(20)
        self.assertEqual(answer, ["UPDATE 1"])
        self.assertEqual(self.db.rows("SELECT x FROM t WHERE id = 1"), [["102"]])

    def test_the_command(self):
        self.fill(10)
        self.assertEqual([a.tag for a in self.db.ask("VACUUM; VACUUM t; VACUUM ANALYZE t; vacuum analyze")], ["VACUUM"] * 4)
        self.fails("42P01", self.db, "VACUUM nothing")
        self.db.ask("BEGIN")
        self.fails("25001", self.db, "VACUUM")
        self.db.ask("ROLLBACK")

    def test_against_a_model(self):
        """Random changes, a vacuum now and then, and a dictionary that knows what should be there."""
        rng, model = random.Random(12), {}
        self.db.ask("CREATE TABLE t (id integer PRIMARY KEY, x integer, note text); CREATE INDEX ON t (x); CREATE INDEX ON t (note, x)")
        for step in range(400):
            what, n = rng.random(), rng.randrange(120)
            text = rng.choice("abc") * rng.randrange(1, 400)
            trial = dict(model)
            if what < 0.45 and n not in trial:
                sql, trial[n] = f"INSERT INTO t VALUES ({n}, {step % 30}, '{text}')", (step % 30, text)
            elif what < 0.75:
                sql = f"UPDATE t SET x = {step % 30}, note = '{text}' WHERE id >= {n} AND id < {n + 9}"
                trial |= {k: (step % 30, text) for k in trial if n <= k < n + 9}
            elif what < 0.9:
                sql = f"DELETE FROM t WHERE x = {n % 30}"
                trial = {k: v for k, v in trial.items() if v[0] != n % 30}
            else:
                self.db.ask("VACUUM t")
                continue
            if rng.random() < 0.8:
                self.db.ask(sql)
                model = trial
            else:
                self.db.ask(f"BEGIN; {sql}; ROLLBACK")
            if step % 40 == 0:
                self.compare(model)
        self.size()
        self.db.ask("VACUUM")
        self.compare(model)

    def compare(self, model):
        rows = {int(k): (int(x), note) for k, x, note in self.db.rows("SELECT id, x, note FROM t")}
        self.assertEqual(rows, model)
        for x in range(0, 30, 3):
            by_x = [int(k) for k, in self.db.rows(f"SELECT id FROM t WHERE x = {x} ORDER BY id")]
            self.assertEqual(by_x, sorted(k for k, v in model.items() if v[0] == x))
        for k in list(model)[:10]:
            self.assertEqual(self.db.rows(f"SELECT x FROM t WHERE id = {k}"), [[str(model[k][0])]])

    def test_everybody_at_once(self):
        """Money moves between accounts, somebody cleans all the time, and the sum never changes."""
        self.db.ask("CREATE TABLE account (id integer PRIMARY KEY, money integer); INSERT INTO account SELECT n, 100 FROM generate_series(0, 49) AS n")
        stop, wrong = threading.Event(), []

        def loop(work, seed):
            client, rng = Client(self.server.port, timeout=30), random.Random(seed)
            try:
                while not stop.is_set():
                    try:
                        work(client, rng)
                    except ServerError as problem:
                        if problem.code not in ("40001", "40P01"):
                            raise
                        client.ask("ROLLBACK")
            except Exception as problem:
                wrong.append(repr(problem))
            finally:
                client.close()

        def move(client, rng):
            a, b = rng.sample(range(50), 2)
            client.ask(f"BEGIN; UPDATE account SET money = money - 1 WHERE id = {a}; UPDATE account SET money = money + 1 WHERE id = {b}")
            client.ask(rng.choice(["COMMIT", "COMMIT", "ROLLBACK"]))

        def look(client, rng):
            client.ask("BEGIN ISOLATION LEVEL REPEATABLE READ")
            for _ in range(3):
                answer = client.rows("SELECT count(*), sum(money) FROM account")
                one = client.rows(f"SELECT count(*) FROM account WHERE id = {rng.randrange(50)}")
                if answer != [["50", "5000"]] or one != [["1"]]:
                    wrong.append((answer, one))
            client.ask("COMMIT")

        def tidy(client, rng):
            client.ask("VACUUM account")

        threads = [threading.Thread(target=loop, args=(work, seed)) for seed, work in enumerate([move, move, move, look, look, tidy])]
        for thread in threads:
            thread.start()
        time.sleep(4)
        stop.set()
        for thread in threads:
            thread.join()
        self.assertEqual(wrong[:3], [])
        self.assertEqual(self.db.rows("SELECT count(*), sum(money) FROM account"), [["50", "5000"]])


class ByItself(Lesson):
    options = ("--nap", 0.1)

    def test_the_cleaner(self):
        db = self.client(timeout=60)
        db.ask("CREATE TABLE concerts (id integer PRIMARY KEY, free integer); INSERT INTO concerts VALUES (1, 9000), (2, 9000)")
        pages = []
        for _ in range(12):
            for _ in range(150):
                db.ask("UPDATE concerts SET free = free - 1 WHERE id = 1")
            time.sleep(0.15)
            pages.append(int(db.rows("SELECT ctid FROM concerts WHERE id = 1")[0][0].strip("()").split(",")[0]))
        self.assertLess(max(pages[4:]), 5, f"the row wanders through the file: {pages}")
        self.assertEqual(db.rows("SELECT id, free FROM concerts ORDER BY id"), [["1", "7200"], ["2", "9000"]])


class Killed(Lesson):
    options = ("--pages", 64, "--nap", 3600)

    def test_killed_during_a_vacuum(self):
        rng, wrong = random.Random(4), []
        db = self.client(timeout=60)
        db.ask("CREATE TABLE t (id integer PRIMARY KEY, x integer); CREATE INDEX ON t (x); INSERT INTO t SELECT n, 0 FROM generate_series(1, 4000) AS n")
        for number in range(1, 5):
            db.ask(f"UPDATE t SET x = {number}")

            def vacuum():
                try:
                    db.ask("VACUUM; VACUUM; VACUUM")
                except ServerError as problem:
                    wrong.append(f"{problem.code} {problem}")
                except OSError:
                    pass
            thread = threading.Thread(target=vacuum)
            thread.start()
            time.sleep(rng.uniform(0.0, 0.25))
            self.server.kill()
            thread.join()
            self.assertEqual(wrong, [], "the server gave errors before it was killed")
            self.server = self.start(*self.options)
            db = self.client(timeout=60)
            self.assertEqual(db.rows("SELECT count(*), min(x), max(x) FROM t"), [["4000", str(number), str(number)]])
            self.assertEqual(len(db.rows(f"SELECT id FROM t WHERE x = {number} AND id > 0")), 4000)
            self.assertEqual(db.rows(f"SELECT count(*) FROM t WHERE x = {number - 1}"), [["0"]])
            for k in rng.sample(range(1, 4001), 20):
                self.assertEqual(db.rows(f"SELECT x FROM t WHERE id = {k}"), [[str(number)]])


class PowerCutWithVacuum(before.PowerCut):
    """The power cuts of chapter 10 again, while somebody cleans in between."""

    @staticmethod
    def ask(session, sql):
        if sql in ("COMMIT", "ROLLBACK"):
            cleaner = session.session()
            cleaner.transaction = None
            list(cleaner.run("VACUUM"))
        return before.PowerCut.ask(session, sql)
