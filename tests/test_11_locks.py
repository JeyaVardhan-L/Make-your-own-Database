"""Chapter 11: waiting, deadlocks, and what each isolation level promises."""
import random
import threading

from tests.harness import Client, Lesson, ServerError

LEVELS = "READ COMMITTED", "REPEATABLE READ", "SERIALIZABLE"
WAITS = 0.25                       # seconds after which we believe that somebody waits


class Person:
    """A client in a thread of its own, so that it can wait while others go on."""

    def __init__(self, client):
        self.client, self.answer, self.thread = client, None, None

    def says(self, sql):
        """Send a statement. Gives the answer, or None if it has to wait."""
        self.finally_gets()
        self.answer = None
        self.thread = threading.Thread(target=self.run, args=(sql,), daemon=True)
        self.thread.start()
        self.thread.join(WAITS)
        return self.answer

    def run(self, sql):
        try:
            last = self.client.ask(sql)[-1]
            self.answer = [tuple(row) for row in last.rows] if last.names else last.tag
        except ServerError as problem:
            self.answer = problem.code

    def finally_gets(self):
        if self.thread:
            self.thread.join(15)
            assert not self.thread.is_alive(), "still waiting"
        return self.answer


# Each scene is played by two people. It gives what they saw and what is left in the table at the end.

def dirty_read(a, b):
    a.says("UPDATE t SET x = 99 WHERE id = 1")
    during = b.says("SELECT x FROM t WHERE id = 1")
    a.says("ROLLBACK")
    return during, b.says("SELECT x FROM t WHERE id = 1"), b.says("COMMIT")


def two_answers(a, b):
    first = a.says("SELECT x FROM t WHERE id = 1")
    b.says("UPDATE t SET x = 99 WHERE id = 1")
    b.says("COMMIT")
    return first, a.says("SELECT x FROM t WHERE id = 1"), a.says("COMMIT")


def new_rows(a, b):
    first = a.says("SELECT count(*) FROM t WHERE x > 5")
    b.says("INSERT INTO t VALUES (3, 30)")
    b.says("COMMIT")
    return first, a.says("SELECT count(*) FROM t WHERE x > 5"), a.says("COMMIT")


def lost_update(a, b):
    a.says("SELECT x FROM t WHERE id = 1")
    b.says("SELECT x FROM t WHERE id = 1")
    a.says("UPDATE t SET x = 11 WHERE id = 1")
    assert b.says("UPDATE t SET x = 12 WHERE id = 1") is None, "this should wait"
    a.says("COMMIT")
    return b.finally_gets(), b.says("COMMIT")


def write_skew(a, b):
    a.says("SELECT sum(x) FROM t")
    b.says("SELECT sum(x) FROM t")
    a.says("UPDATE t SET x = 0 WHERE id = 1")
    b.says("UPDATE t SET x = 0 WHERE id = 2")
    return a.says("COMMIT"), b.says("COMMIT")


def skew_by_new_rows(a, b):
    a.says("SELECT count(*) FROM t WHERE x = 7")
    b.says("SELECT count(*) FROM t WHERE x = 7")
    a.says("INSERT INTO t VALUES (7, 7)")
    b.says("INSERT INTO t VALUES (8, 7)")
    return a.says("COMMIT"), b.says("COMMIT")


def skew_by_deleting(a, b):
    """Only the old versions tell that somebody's answer has changed."""
    a.says("SELECT count(*) FROM t WHERE x < 15")
    b.says("SELECT count(*) FROM t WHERE x > 15")
    a.says("DELETE FROM t WHERE id = 2")
    b.says("DELETE FROM t WHERE id = 1")
    return a.says("COMMIT"), b.says("COMMIT")


def different_rows(a, b):
    a.says("SELECT x FROM t WHERE id = 1")
    b.says("SELECT x FROM t WHERE id = 2")
    a.says("UPDATE t SET x = x + 1 WHERE id = 1")
    b.says("UPDATE t SET x = x + 1 WHERE id = 2")
    return a.says("COMMIT"), b.says("COMMIT")


def the_reader_is_safe(a, b):
    first = a.says("SELECT sum(x) FROM t")
    b.says("SELECT sum(x) FROM t")
    b.says("UPDATE t SET x = x + 1")
    b.says("COMMIT")
    return first, a.says("SELECT sum(x) FROM t"), a.says("COMMIT")


OK, NO = "COMMIT", "40001"
EXPECTED = {
    dirty_read: [([("10",)], [("10",)], OK)] * 3,
    two_answers: [([("10",)], [("99",)], OK)] + [([("10",)], [("10",)], OK)] * 2,
    new_rows: [([("2",)], [("3",)], OK)] + [([("2",)], [("2",)], OK)] * 2,
    lost_update: [("UPDATE 1", OK), (NO, "ROLLBACK"), (NO, "ROLLBACK")],
    write_skew: [(OK, OK), (OK, OK), (OK, NO)],
    skew_by_new_rows: [(OK, OK), (OK, OK), (OK, NO)],
    skew_by_deleting: [(OK, OK), (OK, OK), (OK, NO)],
    different_rows: [(OK, OK)] * 3,
    the_reader_is_safe: [([("30",)], [("32",)], OK)] + [([("30",)], [("30",)], OK)] * 2,
}


def play(scene, level, connect):
    """One scene on a fresh table."""
    setup = connect()
    setup.ask("CREATE TABLE t (id integer PRIMARY KEY, x integer)")
    setup.ask("INSERT INTO t VALUES (1, 10), (2, 20)")
    a, b = Person(connect()), Person(connect())
    for person in (a, b):
        person.says(f"BEGIN ISOLATION LEVEL {level}")
    try:
        return scene(a, b)
    finally:
        for person in (a, b):
            person.finally_gets()
            person.says("ROLLBACK")
        setup.ask("DROP TABLE t")


class Levels(Lesson):
    def test_every_scene_at_every_level(self):
        for scene, expected in EXPECTED.items():
            for level, answer in zip(LEVELS, expected):
                with self.subTest(scene.__name__, level=level):
                    self.assertEqual(play(scene, level, self.client), answer)


class Waiting(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client()
        self.db.ask("CREATE TABLE seats (id integer PRIMARY KEY, buyer text, price integer);"
                    "INSERT INTO seats SELECT n, NULL, 10 FROM generate_series(1, 5) AS n")
        self.a, self.b, self.c = (Person(self.client(timeout=30)) for _ in range(3))

    def buyers(self):
        return [row[0] for row in self.db.rows("SELECT buyer FROM seats ORDER BY id")]

    def test_the_condition_is_checked_again(self):
        self.a.says("BEGIN; UPDATE seats SET buyer = 'Ana' WHERE id = 2")
        self.assertIsNone(self.b.says("UPDATE seats SET buyer = 'Bo' WHERE id = 2 AND buyer IS NULL"))
        self.assertIsNone(self.c.says("UPDATE seats SET price = price + 1 WHERE buyer IS NULL"))
        self.a.says("UPDATE seats SET price = 50 WHERE id = 2")
        self.a.says("COMMIT")
        self.assertEqual(self.b.finally_gets(), "UPDATE 0")
        self.assertEqual(self.c.finally_gets(), "UPDATE 4")
        self.assertEqual(self.db.rows("SELECT buyer, price FROM seats WHERE id = 2"), [["Ana", "50"]])

    def test_after_a_rollback(self):
        self.a.says("BEGIN; UPDATE seats SET buyer = 'Ana', price = 99 WHERE id = 2")
        self.assertIsNone(self.b.says("UPDATE seats SET buyer = 'Bo', price = price + 1 WHERE id = 2 AND buyer IS NULL"))
        self.a.says("ROLLBACK")
        self.assertEqual(self.b.finally_gets(), "UPDATE 1")
        self.assertEqual(self.db.rows("SELECT buyer, price FROM seats WHERE id = 2"), [["Bo", "11"]])

    def test_a_deleted_row(self):
        self.a.says("BEGIN; DELETE FROM seats WHERE id = 2")
        self.assertIsNone(self.b.says("DELETE FROM seats WHERE id < 4"))
        self.a.says("COMMIT")
        self.assertEqual(self.b.finally_gets(), "DELETE 2")

    def test_waiting_for_a_unique_value(self):
        for end, answer in (("COMMIT", "23505"), ("ROLLBACK", "INSERT 0 1")):
            self.db.ask("DELETE FROM seats WHERE id = 9")
            self.a.says("BEGIN; INSERT INTO seats VALUES (9, 'Ana', 1)")
            self.assertIsNone(self.b.says("INSERT INTO seats VALUES (9, 'Bo', 1)"))
            self.a.says(end)
            self.assertEqual(self.b.finally_gets(), answer)
        self.assertEqual(self.db.rows("SELECT buyer FROM seats WHERE id = 9"), [["Bo"]])

    def test_only_one_of_two_who_waited_gets_the_value(self):
        self.a.says("BEGIN; INSERT INTO seats VALUES (9, 'Ana', 1)")
        self.assertIsNone(self.b.says("INSERT INTO seats VALUES (9, 'Bo', 1)"))
        self.assertIsNone(self.c.says("INSERT INTO seats VALUES (9, 'Cy', 1)"))
        self.a.says("ROLLBACK")
        self.assertEqual(sorted([self.b.finally_gets(), self.c.finally_gets()]), ["23505", "INSERT 0 1"])

    def test_deadlock(self):
        self.a.says("BEGIN; UPDATE seats SET buyer = 'Ana' WHERE id = 1")
        self.b.says("BEGIN; UPDATE seats SET buyer = 'Bo' WHERE id = 2")
        self.c.says("BEGIN; UPDATE seats SET buyer = 'Cy' WHERE id = 3")
        self.assertIsNone(self.a.says("UPDATE seats SET buyer = 'Ana' WHERE id = 2"))
        self.assertIsNone(self.b.says("UPDATE seats SET buyer = 'Bo' WHERE id = 3"))
        self.assertEqual(self.c.says("UPDATE seats SET buyer = 'Cy' WHERE id = 1"), "40P01")
        self.assertEqual(self.b.finally_gets(), "UPDATE 1", "the others go on without a ROLLBACK from the loser")
        self.b.says("COMMIT")
        self.assertEqual(self.a.finally_gets(), "UPDATE 1")
        self.a.says("COMMIT")
        self.c.says("ROLLBACK")
        self.assertEqual(self.buyers()[:3], ["Ana", "Ana", "Bo"])

    def test_for_update(self):
        self.a.says("BEGIN")
        self.assertEqual(self.a.says("SELECT buyer FROM seats WHERE id = 1 FOR UPDATE"), [(None,)])
        self.assertEqual(self.b.says("SELECT buyer FROM seats WHERE id = 1"), [(None,)], "reading never waits")
        self.assertEqual(self.b.says("UPDATE seats SET price = 1 WHERE id = 2"), "UPDATE 1")
        self.assertIsNone(self.b.says("SELECT buyer FROM seats WHERE id = 1 FOR UPDATE"))
        self.a.says("UPDATE seats SET buyer = 'Ana' WHERE id = 1")
        self.a.says("COMMIT")
        self.assertEqual(self.b.finally_gets(), [("Ana",)])
        self.b.says("BEGIN; SELECT * FROM seats ORDER BY id LIMIT 1 FOR UPDATE")
        self.assertIsNone(self.c.says("DELETE FROM seats WHERE id = 1"))
        self.b.says("ROLLBACK")
        self.assertEqual(self.c.finally_gets(), "DELETE 1")
        self.fails("0A000", self.db, "SELECT count(*) FROM seats FOR UPDATE")

    def test_new_tables_and_indexes_wait(self):
        self.a.says("BEGIN; UPDATE seats SET price = 7 WHERE id = 1")
        self.assertIsNone(self.b.says("CREATE INDEX ON seats (price)"))
        self.a.says("COMMIT")
        self.assertEqual(self.b.finally_gets(), "CREATE INDEX")
        self.assertEqual(self.db.rows("SELECT id FROM seats WHERE price = 7"), [["1"]])

    def test_a_client_that_leaves_lets_others_go_on(self):
        self.a.says("BEGIN; UPDATE seats SET buyer = 'Ana' WHERE id = 1")
        self.assertIsNone(self.b.says("UPDATE seats SET buyer = 'Bo' WHERE id = 1"))
        self.a.client.close()
        self.assertEqual(self.b.finally_gets(), "UPDATE 1")

    def test_no_change_gets_lost(self):
        """Eight clients count one number up, and some of them change their mind."""
        def work(seed, done):
            rng, client = random.Random(seed), Client(self.server.port, timeout=60)
            for _ in range(25):
                client.ask("BEGIN; UPDATE seats SET price = price + 1 WHERE id = 1")
                good = rng.random() < 0.7
                client.ask("COMMIT" if good else "ROLLBACK")
                done.append(good)
            client.close()
        done = []
        threads = [threading.Thread(target=work, args=(seed, done)) for seed in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(done), 200)
        self.assertEqual(self.db.rows("SELECT price FROM seats WHERE id = 1"), [[str(10 + sum(done))]])


class Histories(Lesson):
    """Random transactions side by side. Could the result come from running them one after the other?

    Every value that is written is new, so a read tells whose work it saw. From this we can draw
    arrows: "must come before". If the arrows form a circle, no order fits."""
    keys = 5

    def history(self, level, seed, clients=5, each=14):
        db = self.client()
        db.ask(f"CREATE TABLE h{seed} (id integer PRIMARY KEY, x integer); INSERT INTO h{seed} SELECT n, 0 FROM generate_series(1, {self.keys}) AS n")
        done = []

        def work(who):
            rng, client = random.Random(seed * 100 + who), Client(self.server.port, timeout=60)
            for n in range(each):
                name, seen, wrote = (who + 1) * 1000 + n, {}, []
                try:
                    client.ask(f"BEGIN ISOLATION LEVEL {level}")
                    low = rng.randint(1, self.keys)
                    where = rng.choice([f"id = {low}", f"id >= {low}", "true"])
                    for key, x in client.rows(f"SELECT id, x FROM h{seed} WHERE {where}"):
                        seen[int(key)] = int(x)
                    for key in rng.sample(sorted(seen), min(len(seen), rng.randint(0, 2))):
                        client.ask(f"UPDATE h{seed} SET x = {name} WHERE id = {key}")
                        wrote.append(key)
                    client.ask("COMMIT")
                    done.append((name, seen, wrote))
                except ServerError as problem:
                    assert problem.code in ("40001", "40P01"), problem
                    client.ask("ROLLBACK")
            client.close()

        threads = [threading.Thread(target=work, args=(who,)) for who in range(clients)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return done

    @staticmethod
    def circle(history):
        """Is there a circle? Every writer has read the value it replaces, so the order of writes is known."""
        next_writer = {}
        for name, seen, wrote in history:
            for key in wrote:
                if (key, seen[key]) in next_writer:
                    return True    # two replaced the same value: a lost update
                next_writer[key, seen[key]] = name
        after = {name: set() for name, _, _ in history}
        for name, seen, wrote in history:
            for key, writer in seen.items():
                if writer:
                    after[writer].add(name)            # I saw it, so it came first
                if (later := next_writer.get((key, writer))) and later != name:
                    after[name].add(later)             # I did not see what replaced it
        free = {name: 0 for name in after}
        for names in after.values():
            for name in names:
                free[name] += 1
        ready = [name for name, count in free.items() if not count]
        for name in ready:
            for other in after[name]:
                free[other] -= 1
                if not free[other]:
                    ready.append(other)
        return len(ready) < len(after)

    def test_the_check_itself(self):
        self.assertFalse(self.circle([(1, {1: 0}, [1]), (2, {1: 1}, [1])]))
        self.assertTrue(self.circle([(1, {1: 0}, [1]), (2, {1: 0}, [1])]))
        self.assertTrue(self.circle([(1, {1: 0, 2: 0}, [1]), (2, {1: 0, 2: 0}, [2])]))

    def test_serializable_histories(self):
        committed = 0
        for seed in range(6):
            history = self.history("SERIALIZABLE", seed)
            committed += len(history)
            self.assertFalse(self.circle(history), f"seed {seed}")
        self.assertGreater(committed, 100)

    def test_weaker_levels_do_show_circles(self):
        self.assertTrue(any(self.circle(self.history("REPEATABLE READ", seed)) for seed in range(20)),
                        "write skew was expected here, so the test above may be too weak")
