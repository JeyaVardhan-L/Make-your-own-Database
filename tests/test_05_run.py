"""Chapter 5: grouping, sorting and limits."""
import random
from collections import defaultdict

from tests.harness import Lesson


class Run(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client()

    def fill(self, count=400):
        """Random orders, and the same ones as Python tuples."""
        rng = random.Random(5)
        self.db.ask("CREATE TABLE orders (id integer, concert text, seats integer, price double precision)")
        rows = [(n, rng.choice(["Rain Trio", "Low Tide", "Brass Night", None]), rng.choice([1, 2, 3, None]),
                 rng.randrange(100) / 4) for n in range(count)]
        values = ", ".join("(" + ", ".join("NULL" if v is None else repr(v) for v in row) + ")" for row in rows)
        self.db.ask(f"INSERT INTO orders VALUES {values}")
        return rows

    def test_groups_against_python(self):
        rows = self.fill()
        groups = defaultdict(list)
        for row in rows:
            groups[row[1]].append(row)
        expected = {}
        for concert, members in groups.items():
            seats = [r[2] for r in members if r[2] is not None]
            prices = [r[3] for r in members]
            expected[concert] = (len(members), len(seats), sum(seats), min(prices), max(prices), sum(prices) / len(prices))
        found = self.db.rows("SELECT concert, count(*), count(seats), sum(seats), min(price), max(price), avg(price) FROM orders GROUP BY concert")
        self.assertEqual({r[0]: tuple(float(v) for v in r[1:]) for r in found}, expected)

    def test_sorting_against_python(self):
        rows = self.fill()
        found = self.db.rows("SELECT id FROM orders ORDER BY concert, seats DESC, id")
        rows.sort(key=lambda r: r[0])
        rows.sort(key=lambda r: (r[2] is None, r[2]), reverse=True)
        rows.sort(key=lambda r: (r[1] is None, r[1]))
        self.assertEqual([int(r[0]) for r in found], [r[0] for r in rows])

    def test_a_limit_gives_the_same_rows_as_sorting_everything(self):
        self.fill()
        for order in ("price, id", "price DESC, id DESC", "seats DESC, id", "concert, price DESC, id"):
            everything = self.db.rows(f"SELECT id FROM orders ORDER BY {order}")
            self.assertEqual(self.db.rows(f"SELECT id FROM orders ORDER BY {order} LIMIT 7 OFFSET 5"), everything[5:12], order)
        self.assertEqual(self.db.rows("SELECT id FROM orders LIMIT 0"), [])
        self.assertEqual(len(self.db.rows("SELECT id FROM orders OFFSET 390")), 10)

    def test_empty_groups(self):
        self.db.ask("CREATE TABLE t (a integer)")
        self.assertEqual(self.db.rows("SELECT count(*), count(a), sum(a), avg(a), min(a) FROM t"), [["0", "0", None, None, None]])
        self.assertEqual(self.db.rows("SELECT a, count(*) FROM t GROUP BY a"), [])
        self.assertEqual(self.db.rows("SELECT count(*) FROM t HAVING count(*) > 0"), [])

    def test_expressions_around_groups(self):
        db = self.db
        db.ask("CREATE TABLE t (a integer, b integer)")
        db.ask("INSERT INTO t VALUES (1, 10), (1, 20), (2, 30), (NULL, 40), (NULL, 50)")
        self.assertEqual(db.rows("SELECT a + 1 AS n, sum(b) * 2 FROM t GROUP BY a ORDER BY sum(b) DESC"), [[None, "180"], ["2", "60"], ["3", "60"]])
        self.assertEqual(db.rows("SELECT a % 2, count(*) FROM t GROUP BY a % 2 ORDER BY 1"), [["0", "1"], ["1", "2"], [None, "2"]])
        self.assertEqual(db.rows("SELECT a % 2 AS odd, count(*) FROM t WHERE a IS NOT NULL GROUP BY odd ORDER BY 2, odd"), [["0", "1"], ["1", "2"]])
        self.assertEqual(db.rows("SELECT x.a FROM t AS x GROUP BY a HAVING max(x.b) > 25 ORDER BY a"), [["2"], [None]])
        self.assertEqual(db.rows("SELECT DISTINCT a FROM t ORDER BY a DESC"), [[None], ["2"], ["1"]])
        self.assertEqual(db.ask("SELECT sum(b) AS total, avg(b) FROM t")[0].names, ["total", "avg"])

    def test_errors(self):
        self.db.ask("CREATE TABLE t (a integer, b integer)")
        for sql, code in {
                "SELECT a, count(*) FROM t": "42803", "SELECT a FROM t WHERE count(*) > 1": "42803",
                "SELECT a FROM t WHERE sum(a) > 1": "42803", "SELECT b FROM t GROUP BY a": "42803",
                "SELECT a FROM t ORDER BY 2": "42P10", "SELECT DISTINCT a FROM t ORDER BY b": "42P10",
                "SELECT a FROM t LIMIT x": "42601", "SELECT sum('a'::text)": "42883",
                "SELECT * FROM t GROUP BY a": "42803", "SELECT a FROM t HAVING a > 1": "42803"}.items():
            with self.subTest(sql):
                self.fails(code, self.db, sql)
