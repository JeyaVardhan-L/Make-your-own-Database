"""Chapter 7: joins, compared with a simple model in Python."""
import random

from tests.harness import Lesson


class Join(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client()

    def fill(self):
        rng = random.Random(7)
        a = [(n, rng.choice([1, 2, 3, 4, None]), rng.randrange(5)) for n in range(40)]
        b = [(rng.choice([1, 2, 3, 9, None]), rng.randrange(5), f"b{n}") for n in range(30)]
        self.db.ask("CREATE TABLE a (id integer, k integer, x integer); CREATE TABLE b (k integer, x integer, name text)")
        for name, rows in (("a", a), ("b", b)):
            self.db.ask(f"INSERT INTO {name} VALUES " + ", ".join(
                "(" + ", ".join("NULL" if v is None else repr(v) for v in row) + ")" for row in rows))
        return a, b

    def same(self, sql, expected):
        found = [[None if v is None else v for v in row] for row in self.db.rows(sql)]
        expected = [[None if v is None else str(v) for v in row] for row in expected]
        self.assertEqual(sorted(found, key=str), sorted(expected, key=str), sql)

    def test_inner_join(self):
        a, b = self.fill()
        pairs = [(l[0], r[2]) for l in a for r in b if None not in (l[1], r[0]) and l[1] == r[0]]
        self.same("SELECT a.id, b.name FROM a JOIN b ON a.k = b.k", pairs)
        self.same("SELECT a.id, name FROM b INNER JOIN a ON b.k = a.k", pairs)
        self.same("SELECT id, name FROM a, b WHERE a.k = b.k", pairs)
        self.same("SELECT id, name FROM a, b WHERE a.k = b.k AND a.x > 2 AND b.x < 3",
                  [(l[0], r[2]) for l in a for r in b if None not in (l[1], r[0]) and l[1] == r[0] and l[2] > 2 and r[1] < 3])
        self.same("SELECT id, name FROM a JOIN b ON a.k = b.k AND a.x < b.x",
                  [(l[0], r[2]) for l in a for r in b if None not in (l[1], r[0]) and l[1] == r[0] and l[2] < r[1]])

    def test_other_conditions(self):
        a, b = self.fill()
        self.same("SELECT id, name FROM a JOIN b ON a.x > b.x + 2", [(l[0], r[2]) for l in a for r in b if l[2] > r[1] + 2])
        self.same("SELECT count(*) FROM a CROSS JOIN b", [(1200,)])
        self.same("SELECT count(*) FROM a, b", [(1200,)])
        self.same("SELECT id, name FROM a JOIN b ON a.k = b.k OR a.id = 1",
                  [(l[0], r[2]) for l in a for r in b if (None not in (l[1], r[0]) and l[1] == r[0]) or l[0] == 1])

    def test_left_join(self):
        a, b = self.fill()

        def left(on, where=lambda l, r: True):
            out = []
            for l in a:
                partners = [r for r in b if on(l, r)] or [(None, None, None)]
                out += [(l[0], r[2]) for r in partners if where(l, r)]
            return out

        equal = lambda l, r: None not in (l[1], r[0]) and l[1] == r[0]
        self.same("SELECT id, name FROM a LEFT JOIN b ON a.k = b.k", left(equal))
        self.same("SELECT id, name FROM a LEFT OUTER JOIN b ON a.k = b.k AND b.x > 2", left(lambda l, r: equal(l, r) and r[1] > 2))
        self.same("SELECT id, name FROM a LEFT JOIN b ON a.k = b.k AND a.x > 2", left(lambda l, r: equal(l, r) and l[2] > 2))
        self.same("SELECT id, name FROM a LEFT JOIN b ON a.k = b.k WHERE b.x > 2", left(equal, lambda l, r: r[1] is not None and r[1] > 2))
        self.same("SELECT id, name FROM a LEFT JOIN b ON a.k = b.k WHERE b.name IS NULL", left(equal, lambda l, r: r[2] is None))
        self.same("SELECT id, name FROM a LEFT JOIN b ON a.x < b.x - 3 WHERE a.id < 9", left(lambda l, r: l[2] < r[1] - 3, lambda l, r: l[0] < 9))

    def test_three_tables(self):
        a, b = self.fill()
        self.db.ask("CREATE TABLE c (x integer PRIMARY KEY, word text); INSERT INTO c VALUES (0, 'zero'), (1, 'one'), (2, 'two')")
        words = {0: "zero", 1: "one", 2: "two"}
        self.same("SELECT a.id, b.name, c.word FROM a JOIN b ON a.k = b.k JOIN c ON c.x = b.x",
                  [(l[0], r[2], words[r[1]]) for l in a for r in b if None not in (l[1], r[0]) and l[1] == r[0] and r[1] in words])
        self.same("SELECT a.id, w.word, v.word FROM a LEFT JOIN c AS w ON w.x = a.x JOIN c AS v ON v.x + 1 = a.k WHERE w.word IS NULL",
                  [(l[0], None, words[l[1] - 1]) for l in a if l[2] not in words and l[1] and l[1] - 1 in words])

    def test_columns_and_names(self):
        db = self.db
        db.ask("CREATE TABLE a (id integer, n text); CREATE TABLE b (id integer, m text); INSERT INTO a VALUES (1, 'x'); INSERT INTO b VALUES (1, 'y')")
        self.assertEqual(db.ask("SELECT * FROM a JOIN b ON a.id = b.id")[0].names, ["id", "n", "id", "m"])
        answer, = db.ask("SELECT b.*, a.n FROM a JOIN b ON a.id = b.id")
        self.assertEqual((answer.names, answer.rows), (["id", "m", "n"], [["1", "y", "x"]]))
        self.fails("42702", db, "SELECT id FROM a, b")
        self.fails("42P01", db, "SELECT c.id FROM a, b")
        self.fails("42P01", db, "SELECT c.* FROM a, b")
        self.fails("42712", db, "SELECT 1 FROM a, a")
        self.assertEqual(db.rows("SELECT x.n, y.n FROM a x, a y"), [["x", "x"]])

    def test_the_plan(self):
        self.fill()
        plan = "\n".join(row[0] for row in self.db.rows("EXPLAIN SELECT * FROM a JOIN b ON a.k = b.k")).lower()
        self.assertIn("hash join", plan)
