"""Chapter 6: the B+tree, indexes and keys."""
import random

from tests.harness import Lesson, Parts


class Tree(Parts):
    def test_against_a_sorted_list(self):
        """Random entries of very different lengths, with a pool that is much too small."""
        btree, pool = self.load("btree"), self.load("pool").Pool(str(self.folder), size=12)
        self.addCleanup(pool.close)
        rng = random.Random(6)
        tree, model = btree.BTree(pool.open("t.db")), set()
        for n in range(6000):
            entry = rng.randbytes(rng.choice([3, 8, 30, 300 if n % 9 else btree.BIGGEST_ENTRY]))
            if entry not in model:
                model.add(entry)
                tree.insert(entry)
        everything = sorted(model)
        self.assertEqual(list(tree.scan()), everything)
        for _ in range(200):
            low, high = sorted((rng.randbytes(2), rng.randbytes(2)))
            self.assertEqual(list(tree.scan(low, high)), [e for e in everything if low <= e < high])

    def test_entries_in_order_leave_full_pages(self):
        btree, pool = self.load("btree"), self.load("pool").Pool(str(self.folder), size=50)
        self.addCleanup(pool.close)
        tree = btree.BTree(pool.open("t.db"))
        for n in range(20000):
            tree.insert(b"%016d" % n)
        self.assertLess(tree.file.count, 20000 * 20 / 8000 * 1.35)

    def test_an_entry_that_is_too_long(self):
        btree, pool = self.load("btree"), self.load("pool").Pool(str(self.folder), size=50)
        self.addCleanup(pool.close)
        with self.assertRaises(self.load("errors").DatabaseError):
            btree.BTree(pool.open("t.db")).insert(b"x" * 5000)


class Indexes(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client()

    def plan(self, sql):
        return "\n".join(row[0] for row in self.db.rows("EXPLAIN " + sql)).lower()

    def test_an_index_never_changes_an_answer(self):
        """The same random queries with and without indexes."""
        db, rng = self.db, random.Random(6)
        db.ask("CREATE TABLE a (n integer, t text, d date, f double precision); CREATE TABLE b (n integer, t text, d date, f double precision)")
        rows = []
        for i in range(600):
            n, t, d, f = rng.randrange(-20, 20), rng.choice(["owl", "ow", "o", "", "z\u00eb"]), rng.randrange(1, 29), rng.randrange(-9, 9) / 4
            rows.append("(" + ", ".join("NULL" if rng.random() < 0.1 else v for v in (str(n), f"'{t}'", f"'2027-02-{d:02}'", str(f))) + ")")
        for table in "ab":
            db.ask(f"INSERT INTO {table} VALUES {', '.join(rows)}")
        db.ask("CREATE INDEX ON b (n, d); CREATE INDEX ON b (t, n); CREATE INDEX ON b (d); CREATE INDEX ON b (f)")
        used = 0
        for _ in range(120):
            tests = []
            for _ in range(rng.choice([1, 2, 3])):
                column = rng.choice("ntdf")
                value = {"n": str(rng.randrange(-21, 21)), "t": f"'{rng.choice(['owl', 'ow', 'o', '', 'p'])}'", "d": f"'2027-02-{rng.randrange(1, 29):02}'",
                         "f": str(rng.randrange(-9, 9) / 4)}[column]
                op = rng.choice(["=", "<", "<=", ">", ">=", "<>"])
                tests.append(f"{column} {op} {value}" if rng.random() < 0.8 else f"{value} {op} {column}")
            where = " AND ".join(tests)
            a, b = (sorted(db.rows(f"SELECT * FROM {table} WHERE {where}"), key=str) for table in "ab")
            self.assertEqual(a, b, where)
        self.assertIn("index scan", self.plan("SELECT * FROM b WHERE t = 'owl' AND n = 4"))

    def test_primary_key(self):
        db = self.db
        db.ask("CREATE TABLE t (id integer PRIMARY KEY, email text UNIQUE)")
        db.ask("INSERT INTO t VALUES (1, 'a'), (2, NULL), (3, NULL)")
        self.assertIn("duplicate key", self.fails("23505", db, "INSERT INTO t VALUES (1, 'b')"))
        self.fails("23505", db, "INSERT INTO t VALUES (4, 'a')")
        self.fails("23502", db, "INSERT INTO t (email) VALUES ('c')")
        self.assertEqual(db.rows("SELECT id FROM t ORDER BY id"), [["1"], ["2"], ["3"]])
        db.ask("CREATE TABLE s (row text, seat integer, PRIMARY KEY (row, seat))")
        db.ask("INSERT INTO s VALUES ('A', 1), ('A', 2), ('B', 1)")
        self.fails("23505", db, "INSERT INTO s VALUES ('A', 2)")

    def test_an_index_on_rows_that_exist_already(self):
        db = self.db
        db.ask("CREATE TABLE t (n integer); INSERT INTO t SELECT n % 100 FROM generate_series(1, 5000) AS n")
        db.ask("CREATE INDEX t_n ON t (n)")
        self.assertEqual(db.rows("SELECT count(*) FROM t WHERE n = 7"), [["50"]])
        self.fails("23505", db, "CREATE UNIQUE INDEX ON t (n)")
        self.assertEqual(db.rows("SELECT count(*) FROM t WHERE n = 7"), [["50"]])
        db.ask("DROP INDEX t_n")
        self.assertNotIn("index", self.plan("SELECT * FROM t WHERE n = 7"))
        self.fails("42704", db, "DROP INDEX t_n")

    def test_indexes_survive_a_restart(self):
        self.db.ask("CREATE TABLE t (id integer PRIMARY KEY, name text); INSERT INTO t SELECT n, 'name ' || n FROM generate_series(1, 3000) AS n")
        self.stop_nicely()
        self.db = self.client(self.start())
        self.assertEqual(self.db.rows("SELECT name FROM t WHERE id = 2999"), [["name 2999"]])
        self.fails("23505", self.db, "INSERT INTO t VALUES (2999, 'again')")
        self.assertIn("t_pkey", self.plan("SELECT * FROM t WHERE id = 5"))

    def test_insert_from_a_query(self):
        db = self.db
        db.ask("CREATE TABLE a (n integer, t text); CREATE TABLE b (t text, x bigint, n integer)")
        self.assertEqual(db.ask("INSERT INTO a SELECT n, 'no ' || n FROM generate_series(1, 10) AS n")[0].tag, "INSERT 0 10")
        db.ask("INSERT INTO b (n, t) SELECT n * 2, t FROM a WHERE n > 8")
        self.assertEqual(db.rows("SELECT * FROM b ORDER BY n"), [["no 9", None, "18"], ["no 10", None, "20"]])
        self.assertEqual(db.ask("INSERT INTO a SELECT * FROM a")[0].tag, "INSERT 0 10")
        self.fails("42804", db, "INSERT INTO a SELECT t, t FROM a")
