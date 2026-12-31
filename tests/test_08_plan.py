"""Chapter 8: statistics and the choice of a plan."""
import random
import re

from tests.harness import Lesson


class Plan(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=60)

    def plan(self, sql):
        return "\n".join(row[0] for row in self.db.rows("EXPLAIN " + sql)).lower()

    def guess(self, sql):
        """The number of rows expected from the topmost step that has a guess."""
        return int(re.search(r"guess (\d+) rows", self.plan(sql))[1])

    def shop(self):
        self.db.ask("""
            CREATE TABLE concerts (id integer PRIMARY KEY, band text, hall integer);
            CREATE TABLE halls (id integer PRIMARY KEY, city text);
            CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer, price integer, note text);
            INSERT INTO halls SELECT n, 'City ' || n % 5 FROM generate_series(1, 20) AS n;
            INSERT INTO concerts SELECT n, 'Band ' || n, 1 + n % 20 FROM generate_series(1, 100) AS n;
            INSERT INTO orders SELECT n, 1 + n * 7 % 100, n * 7919 % 5000, NULL FROM generate_series(1, 5000) AS n;
            CREATE INDEX ON orders (price); CREATE INDEX ON orders (concert_id); ANALYZE""")

    def test_the_index_is_used_only_when_it_helps(self):
        self.shop()
        self.assertIn("index scan", self.plan("SELECT * FROM orders WHERE price < 50"))
        self.assertIn("table scan", self.plan("SELECT * FROM orders WHERE price > 50"))
        self.assertIn("index scan", self.plan("SELECT * FROM orders WHERE price > 2000 AND price < 2050"))
        self.assertIn("orders_pkey", self.plan("SELECT * FROM orders WHERE price > 50 AND id = 7"))

    def test_guesses(self):
        self.shop()
        for where, real, off in (("price < 1000", 1000, 150), ("price >= 4000", 1000, 150), ("concert_id = 5", 50, 5),
                                 ("price > 1000 AND price < 2000", 1000, 200), ("note IS NULL", 5000, 1), ("id = 3", 1, 1),
                                 ("price < 1000 OR price >= 4000", 2000, 500), ("NOT price < 1000", 4000, 150)):
            with self.subTest(where):
                self.assertAlmostEqual(self.guess(f"SELECT * FROM orders WHERE {where}"), real, delta=off)
        self.assertAlmostEqual(self.guess("SELECT * FROM orders o JOIN concerts c ON o.concert_id = c.id"), 5000, delta=100)

    def test_a_few_rows_are_looked_up(self):
        self.shop()
        self.assertIn("lookup join", self.plan("SELECT * FROM orders o JOIN concerts c ON o.concert_id = c.id WHERE c.id = 5"))
        self.assertIn("hash join", self.plan("SELECT * FROM orders o JOIN concerts c ON o.concert_id = c.id"))

    def test_the_order_of_the_tables_does_not_matter(self):
        self.shop()
        joins = "o.concert_id = c.id AND c.hall = h.id AND h.city = 'City 2' AND o.price < 3000"
        answers = set()
        for tables in ("orders o, concerts c, halls h", "halls h, orders o, concerts c", "concerts c, halls h, orders o"):
            answers.add(str(sorted(self.db.rows(f"SELECT o.id, c.band, h.city FROM {tables} WHERE {joins}"))))
            self.assertNotIn("nested loop", self.plan(f"SELECT * FROM {tables} WHERE {joins}"))
        self.assertEqual(len(answers), 1)
        self.assertGreater(len(answers.pop()), 1000)

    def test_any_plan_gives_the_same_answer(self):
        """Random joins on tables with and without indexes and statistics."""
        db, rng = self.db, random.Random(8)
        rows = {name: ", ".join(f"({rng.choice([*range(12), 'NULL'])}, {rng.randrange(8)}, {i})" for i in range(90)) for name in "ab"}
        for kind in ("plain", "smart"):
            for name in "ab":
                db.ask(f"CREATE TABLE {kind}_{name} (k integer, x integer, n integer); INSERT INTO {kind}_{name} VALUES {rows[name]}")
        db.ask("CREATE INDEX ON smart_a (k); CREATE INDEX ON smart_b (k, x); CREATE INDEX ON smart_b (n); ANALYZE smart_a; ANALYZE smart_b")
        for _ in range(60):
            on = rng.choice(["a.k = b.k", "a.k = b.k AND a.x = b.x", "a.x < b.x AND a.k = b.k", "a.n = b.n + 1"])
            if rng.random() < 0.4:
                on += f" AND b.x > {rng.randrange(8)}"
            where = rng.choice(["true", f"a.n < {rng.randrange(90)}", f"a.k = {rng.randrange(12)}", f"b.n = {rng.randrange(90)}", "b.k IS NULL"])
            join = rng.choice(["JOIN", "LEFT JOIN"])
            both = [sorted(db.rows(f"SELECT a.n, b.n FROM {kind}_a a {join} {kind}_b b ON {on} WHERE {where}"), key=str) for kind in ("plain", "smart")]
            self.assertEqual(*both, f"{join} ON {on} WHERE {where}")

    def test_explain_analyze(self):
        self.shop()
        text = "\n".join(row[0] for row in self.db.rows("EXPLAIN ANALYZE SELECT * FROM orders WHERE price < 50"))
        self.assertIn("found 50", text)
        self.assertRegex(text, r"\d+\.\d+ ms")

    def test_statistics_survive_a_restart(self):
        self.shop()
        before = self.plan("SELECT * FROM orders WHERE price < 1000")
        self.stop_nicely()
        self.db = self.client(self.start())
        self.assertEqual(self.plan("SELECT * FROM orders WHERE price < 1000"), before)
        self.db.ask("DROP TABLE orders; ANALYZE")
