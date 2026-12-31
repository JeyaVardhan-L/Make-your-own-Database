"""Chapter 9: transactions, versions, UPDATE and DELETE."""
import random

from tests.harness import Lesson

SNAPSHOT = "BEGIN ISOLATION LEVEL REPEATABLE READ"


class Transactions(Lesson):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.client(), self.client()
        self.a.ask("CREATE TABLE t (id integer PRIMARY KEY, x integer, note text);"
                   "INSERT INTO t VALUES (1, 10, 'one'), (2, 20, 'two'), (3, 30, NULL)")

    def x(self, client, where="true"):
        return [int(x) for x, in client.rows(f"SELECT x FROM t WHERE {where} ORDER BY id")]

    def test_update_and_delete(self):
        self.assertEqual(self.a.ask("UPDATE t SET x = x + 1, note = 'n' || id WHERE id > 1")[0].tag, "UPDATE 2")
        self.assertEqual(self.a.rows("SELECT * FROM t ORDER BY id"), [["1", "10", "one"], ["2", "21", "n2"], ["3", "31", "n3"]])
        self.assertEqual(self.a.ask("DELETE FROM t WHERE note = 'n2'")[0].tag, "DELETE 1")
        self.assertEqual(self.x(self.a), [10, 31])
        self.assertEqual(self.a.ask("DELETE FROM t")[0].tag, "DELETE 2")
        self.assertEqual(self.x(self.a), [])
        self.fails("42703", self.a, "UPDATE t SET nope = 1")
        self.fails("42601", self.a, "UPDATE t SET x = 1, x = 2")
        self.fails("42804", self.a, "UPDATE t SET x = 'a' || 'b'")

    def test_others_see_nothing_before_the_commit(self):
        self.a.ask("BEGIN")
        self.assertEqual(self.a.state, "T")
        self.a.ask("UPDATE t SET x = 99 WHERE id = 1; DELETE FROM t WHERE id = 2; INSERT INTO t VALUES (4, 40)")
        self.assertEqual(self.x(self.a), [99, 30, 40])
        self.assertEqual(self.x(self.b), [10, 20, 30])
        self.a.ask("COMMIT")
        self.assertEqual(self.a.state, "I")
        self.assertEqual(self.x(self.b), [99, 30, 40])

    def test_rollback(self):
        self.a.ask("BEGIN; UPDATE t SET x = 0; DELETE FROM t WHERE id = 1; INSERT INTO t VALUES (9, 9); ROLLBACK")
        self.assertEqual(self.x(self.a), [10, 20, 30])
        self.assertEqual(self.x(self.a, "id = 1"), [10], "through the index")
        self.a.ask("INSERT INTO t VALUES (9, 9)")
        self.a.ask("UPDATE t SET x = 11 WHERE id = 1")
        self.assertEqual(self.x(self.b), [11, 20, 30, 9])

    def test_an_error_ends_the_transaction(self):
        self.a.ask("BEGIN; UPDATE t SET x = 0")
        self.fails("23505", self.a, "INSERT INTO t VALUES (2, 2)")
        self.assertEqual(self.a.state, "E")
        self.fails("25P02", self.a, "SELECT 1")
        self.assertEqual(self.a.ask("COMMIT")[0].tag, "ROLLBACK")
        self.assertEqual(self.a.state, "I")
        self.assertEqual(self.x(self.a), [10, 20, 30])

    def test_one_message_is_one_transaction(self):
        self.fails("22012", self.a, "UPDATE t SET x = 0; INSERT INTO t VALUES (4, 1 / 0)")
        self.assertEqual(self.x(self.a), [10, 20, 30])
        self.fails("23505", self.a, "INSERT INTO t VALUES (4, 1), (5, 1), (1, 1)")
        self.assertEqual(self.x(self.a), [10, 20, 30])

    def test_isolation_levels(self):
        for begin, second in (("BEGIN", 11), ("BEGIN ISOLATION LEVEL READ COMMITTED", 12), (SNAPSHOT, 12)):
            before = self.x(self.b, "id = 1")
            self.a.ask(begin)
            self.assertEqual(self.x(self.a, "id = 1"), before)
            self.b.ask("UPDATE t SET x = x + 1 WHERE id = 1")
            again = self.x(self.a, "id = 1")
            self.assertEqual(again, before if begin == SNAPSHOT else [second], begin)
            self.assertEqual([x for x in self.x(self.a) if x < 20], again, "a scan and the index agree")
            self.a.ask("COMMIT")
        self.assertEqual(self.x(self.a, "id = 1"), [13])

    def test_a_snapshot_starts_with_the_first_query(self):
        self.a.ask(SNAPSHOT)
        self.b.ask("UPDATE t SET x = 1 WHERE id = 1")
        self.assertEqual(self.x(self.a, "id = 1"), [1])
        self.a.ask("ROLLBACK")

    def test_an_old_snapshot_cannot_overwrite(self):
        self.a.ask(SNAPSHOT)
        self.x(self.a)
        self.b.ask("UPDATE t SET x = x + 1 WHERE id = 1")
        self.fails("40001", self.a, "UPDATE t SET x = x + 1 WHERE id = 1")
        self.a.ask("ROLLBACK")
        self.assertEqual(self.x(self.a, "id = 1"), [11])

    def test_unique_values_and_versions(self):
        self.a.ask("UPDATE t SET x = 5 WHERE id = 1")
        self.a.ask("BEGIN; DELETE FROM t WHERE id = 1; INSERT INTO t VALUES (1, 7); COMMIT")
        self.assertEqual(self.x(self.a, "id = 1"), [7])
        self.fails("23505", self.a, "UPDATE t SET id = 2 WHERE id = 3")
        self.a.ask("UPDATE t SET id = 4 WHERE id = 3")
        self.a.ask("INSERT INTO t VALUES (3, 3)")
        self.a.ask("CREATE UNIQUE INDEX ON t (x)")
        self.a.ask("UPDATE t SET x = 1000 WHERE id = 1")
        self.fails("23505", self.a, "UPDATE t SET x = 1000 WHERE id = 2")

    def test_a_scan_does_not_meet_its_own_updates(self):
        self.a.ask("CREATE INDEX ON t (x)")
        self.a.ask("INSERT INTO t SELECT n, n FROM generate_series(100, 2000) AS n; ANALYZE")
        self.a.ask("UPDATE t SET x = x + 100 WHERE x < 130 AND x >= 100")
        self.assertEqual(self.x(self.a, "id >= 100 AND id < 130"), list(range(200, 230)))

    def test_a_client_that_leaves(self):
        self.b.ask("BEGIN; UPDATE t SET x = 0")
        self.b.close()
        self.eventually(lambda: self.tries("UPDATE t SET x = x + 1"))
        self.assertEqual(self.x(self.a), [11, 21, 31])

    def tries(self, sql):
        try:
            return self.a.ask(sql)
        except Exception:
            return False

    def test_tables_are_made_outside(self):
        self.a.ask("BEGIN")
        self.fails("25001", self.a, "CREATE TABLE u (id integer)")
        self.a.ask("ROLLBACK")

    def test_hidden_columns(self):
        (made, removed), = self.a.rows("SELECT xmin, xmax FROM t WHERE id = 1")
        self.assertGreater(int(made), 0)
        self.assertEqual(int(removed), 0)

    def test_after_a_restart(self):
        self.a.ask("UPDATE t SET x = 1 WHERE id = 1")
        self.b.ask("BEGIN; UPDATE t SET x = 2 WHERE id = 2")
        self.stop_nicely()
        a = self.client(self.start())
        self.assertEqual(self.x(a), [1, 20, 30])
        a.ask("UPDATE t SET x = 21 WHERE id = 2")
        self.assertEqual(self.x(a), [1, 21, 30])

    def test_many_random_transactions(self):
        """Money moves between accounts. The sum never changes, for anyone."""
        self.a.ask("CREATE TABLE account (id integer PRIMARY KEY, money integer);"
                   "INSERT INTO account SELECT n, 100 FROM generate_series(1, 8) AS n")
        rng, model = random.Random(9), dict.fromkeys(range(1, 9), 100)
        self.b.ask(SNAPSHOT)
        old = self.b.rows("SELECT * FROM account ORDER BY id")
        for _ in range(60):
            one, two, much = rng.randint(1, 8), rng.randint(1, 8), rng.randint(1, 50)
            self.a.ask(f"BEGIN; UPDATE account SET money = money - {much} WHERE id = {one}")
            self.assertEqual(self.client().rows("SELECT sum(money) FROM account"), [["800"]])
            self.a.ask(f"UPDATE account SET money = money + {much} WHERE id = {two}")
            good = rng.random() < 0.6
            self.a.ask("COMMIT" if good else "ROLLBACK")
            if good:
                model[one] -= much
                model[two] += much
        self.assertEqual(self.a.rows("SELECT * FROM account ORDER BY id"), [[str(k), str(v)] for k, v in model.items()])
        self.assertEqual(self.b.rows("SELECT * FROM account ORDER BY id"), old)
