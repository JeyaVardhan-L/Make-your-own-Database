"""Chapter 14: the graph index. What it finds is compared with a search through everything."""
import math
import random
import struct
import threading
import time
import unittest

from talk import ServerError
from tests.harness import Lesson

SIZE = 16


def small(numbers):
    return struct.unpack(f"{len(numbers)}f", struct.pack(f"{len(numbers)}f", *numbers))


def literal(numbers):
    return "[" + ",".join(map(repr, numbers)) + "]"


def cosine(a, b):
    return 1 - math.sumprod(a, b) / math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))


class Graph(Lesson):
    options = ("--nap", "1000")        # the vacuum comes when the test asks for it

    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=60)
        self.rng = random.Random(14)
        self.groups = [self.near([0] * SIZE, 1) for _ in range(25)]

    def near(self, middle, spread):
        return small([x + self.rng.gauss(0, spread) for x in middle])

    def fill(self, count, operators="vector_cosine_ops"):
        self.points = {n: self.near(self.groups[n % 25], 0.35) for n in range(1, count + 1)}
        self.db.ask(f"CREATE TABLE v (id integer PRIMARY KEY, part integer, price integer, place vector({SIZE}))")
        self.add(self.points)
        if operators:
            self.db.ask(f"CREATE INDEX graph ON v USING hnsw (place {operators}); ANALYZE")

    def add(self, points):
        rows = [f"({n}, {n % 100}, 10, '{literal(p)}')" for n, p in points.items()]
        for i in range(0, len(rows), 500):
            self.db.ask("INSERT INTO v VALUES " + ", ".join(rows[i:i + 500]))

    def search(self, goal, sign="<=>", limit=10, where=""):
        sql = f"SELECT id FROM v {where} ORDER BY place {sign} '{literal(goal)}' LIMIT {limit}"
        return [int(n) for n, in self.db.rows(sql)]

    def plan(self, sql):
        return "\n".join(row[0] for row in self.db.rows("EXPLAIN " + sql))

    def recall(self, distance=cosine, sign="<=>", rounds=30):
        """Which part of the ten nearest ones does the index find?"""
        good = 0
        for _ in range(rounds):
            goal = self.near(self.rng.choice(self.groups), 0.35)
            best = sorted(self.points, key=lambda n: distance(self.points[n], goal))[:10]
            good += len(set(best) & set(self.search(goal, sign)))
        return good / 10 / rounds

    def test_finds_the_nearest(self):
        self.fill(1500)
        self.assertIn("graph", self.plan(f"SELECT id FROM v ORDER BY place <=> '{literal(self.groups[0])}' LIMIT 10"))
        self.assertGreater(self.recall(), 0.95)
        self.db.ask("SET hnsw.ef_search = 1000")
        self.assertGreater(self.recall(rounds=10), 0.99)
        self.stop_nicely()
        self.db = self.client(self.start(*self.options), timeout=60)
        self.assertIn("graph", self.plan(f"SELECT id FROM v ORDER BY place <=> '{literal(self.groups[0])}' LIMIT 10"))
        self.assertGreater(self.recall(), 0.95)

    def test_the_ruler(self):
        self.fill(800, "vector_l2_ops")
        self.assertGreater(self.recall(math.dist, "<->"), 0.95)
        goal = literal(self.groups[0])
        self.assertIn("graph", self.plan(f"SELECT id FROM v ORDER BY '{goal}' <-> place LIMIT 3"))
        for other in (f"place <=> '{goal}' LIMIT 3", f"place <-> '{goal}'", f"place <-> '{goal}' DESC LIMIT 3",
                      f"place <-> '{goal}', id LIMIT 3", "place <-> NULL LIMIT 3"):
            self.assertNotIn("graph", self.plan("SELECT id FROM v ORDER BY " + other), other)
        exact = sorted(self.points, key=lambda n: cosine(self.points[n], self.groups[0]))[:10]
        self.assertEqual(self.search(self.groups[0]), exact, "without a fitting index, the answer is exact")

    def test_one_by_one(self):
        """Rows that come after the index was made, some of them rolled back."""
        self.fill(600)
        more = {n: self.near(self.groups[n % 25], 0.35) for n in range(601, 1001)}
        self.points |= more
        self.add(more)
        self.db.ask("BEGIN")
        self.add({n: self.near(self.groups[n % 25], 0.35) for n in range(2001, 2101)})
        self.db.ask("ROLLBACK")
        self.assertGreater(self.recall(), 0.95)

    def test_the_same_vector_many_times(self):
        self.fill(400)
        for price in range(60):
            self.db.ask(f"UPDATE v SET price = {price} WHERE id = 7")
        self.assertEqual(self.search(self.points[7], limit=1), [7])
        goal = literal(self.points[7])
        self.assertEqual(self.db.rows(f"SELECT id, price FROM v ORDER BY place <=> '{goal}' LIMIT 1"), [["7", "59"]])
        self.assertGreater(self.recall(), 0.95)
        self.db.ask("VACUUM")
        self.assertEqual(self.db.rows(f"SELECT id, price FROM v ORDER BY place <=> '{goal}' LIMIT 1"), [["7", "59"]])
        self.db.ask(f"INSERT INTO v SELECT 1000 + n, 1, 1, '{goal}'::vector({SIZE}) FROM generate_series(1, 50) AS n")
        self.assertEqual(sorted(self.search(self.points[7], limit=51)), [7, *range(1001, 1051)])
        self.db.ask("DELETE FROM v WHERE id = 7 OR id > 1010; VACUUM")
        self.assertEqual(sorted(self.search(self.points[7], limit=10)), list(range(1001, 1011)))

    def test_after_the_vacuum(self):
        self.fill(1200)
        self.db.ask("DELETE FROM v WHERE part < 60")
        self.points = {n: p for n, p in self.points.items() if n % 100 >= 60}
        self.assertGreater(self.recall(), 0.95, "before the vacuum")
        self.db.ask("VACUUM")
        self.assertGreater(self.recall(), 0.95, "after the vacuum")
        more = {n: self.near(self.groups[n % 25], 0.35) for n in range(3001, 3601)}
        self.points |= more
        self.add(more)
        self.assertGreater(self.recall(), 0.95, "after new rows took the places")
        self.db.ask("DELETE FROM v; VACUUM")
        self.assertEqual(self.search(self.groups[0]), [])
        self.points = {1: self.groups[0]}
        self.add(self.points)
        self.assertEqual(self.search(self.groups[3]), [1])

    def test_a_condition(self):
        self.fill(1500)
        for where, fits in (("WHERE part < 30", lambda n: n % 100 < 30), ("WHERE part = 5", lambda n: n % 100 == 5),
                            ("WHERE price + part = 12", lambda n: n % 100 == 2), ("WHERE id = 77", lambda n: n == 77)):
            goal, found = self.groups[1], self.search(self.groups[1], where=where)
            best = sorted(filter(fits, self.points), key=lambda n: cosine(self.points[n], goal))[:10]
            self.assertEqual(len(found), len(best), where)
            self.assertGreaterEqual(len(set(found) & set(best)), 0.8 * len(best), where)
            self.assertTrue(all(map(fits, found)), where)

    def test_nobody_near_fits(self):
        """The whole group around the goal is ruled out, which the planner cannot know."""
        self.fill(2000)
        where = "WHERE part <> 1 AND part <> 26 AND part <> 51 AND part <> 76"
        self.assertIn("graph", self.plan(f"SELECT id FROM v {where} ORDER BY place <=> '{literal(self.groups[1])}' LIMIT 10"))
        best = sorted((n for n in self.points if n % 25 != 1), key=lambda n: cosine(self.points[n], self.groups[1]))[:10]
        found = self.search(self.groups[1], where=where)
        self.assertEqual(len(found), 10)
        self.assertGreaterEqual(len(set(found) & set(best)), 8)

    def test_everything_can_be_reached(self):
        self.fill(700)
        found = self.search(self.groups[2], limit=700)
        self.assertEqual(sorted(found), sorted(self.points))
        goal = f"place <=> '{literal(self.groups[2])}'"
        self.db.ask("SET hnsw.ef_search = 20")
        rows = self.db.rows(f"SELECT {goal} FROM v WHERE part >= 0 ORDER BY {goal} LIMIT 60 OFFSET 10")
        far = [float(x) for x, in rows]
        self.assertEqual(far, sorted(far))

    def test_no_vector(self):
        self.fill(300)
        self.db.ask(f"INSERT INTO v VALUES (901, 1, 1, NULL), (902, 1, 1, '{literal([0.0] * SIZE)}')")
        self.assertEqual(len(self.search(self.groups[0])), 10)
        self.db.ask("DELETE FROM v WHERE id > 900; VACUUM")
        self.assertGreater(self.recall(rounds=5), 0.9)

    def test_mistakes(self):
        self.db.ask("CREATE TABLE v (id integer, place vector(3), other vector(3))")
        for code, rest in (("42704", "hnsw (place)"), ("42704", "hnsw (place nice_ops)"), ("42704", "tree (place)"),
                           ("42804", "hnsw (id vector_l2_ops)"), ("0A000", "hnsw (place, other vector_l2_ops)"),
                           ("42703", "hnsw (nope vector_l2_ops)")):
            self.fails(code, self.db, "CREATE INDEX ON v USING " + rest)
        self.db.ask("CREATE INDEX ON v USING btree (id)")
        self.db.ask("CREATE INDEX ON v USING hnsw (place vector_l2_ops)")
        self.db.ask("DROP INDEX v_place_idx")
        self.fails("22023", self.db, "SET hnsw.ef_search = 0")
        self.fails("22023", self.db, "SET hnsw.ef_search = 1001")
        self.fails("42704", self.db, "SET speed = 11")
        self.assertEqual(self.db.ask("SET hnsw.ef_search TO 77")[0].tag, "SET")

    def test_after_a_crash(self):
        """The graph and the table agree, wherever the server was stopped."""
        self.fill(300)
        done, asked, wrong, more = [], set(), [], {n: self.near(self.groups[n % 25], 0.35) for n in range(301, 1500)}

        def work():
            db = self.client(self.server, timeout=60)
            try:
                for n, p in more.items():
                    db.ask(f"INSERT INTO v VALUES ({n}, 1, 1, '{literal(p)}')")
                    if n % 20 == 0:
                        asked.add(n - 300)
                        db.ask(f"DELETE FROM v WHERE id = {n - 300}; VACUUM v")
                    done.append(n)
            except ServerError as problem:
                wrong.append(f"{problem.code} {problem}")
            except OSError:
                pass
        thread = threading.Thread(target=work)
        thread.start()
        time.sleep(self.rng.uniform(0.6, 1.2))
        self.server.kill()
        thread.join()
        self.assertEqual(wrong, [], "the server gave errors before it was killed")
        self.db = self.client(self.start(*self.options), timeout=60)
        there = {int(n) for n, in self.db.rows("SELECT id FROM v")}
        self.assertLessEqual(set(done), there | asked, "a confirmed row is missing")
        self.assertFalse(there & {n - 300 for n in done if n % 20 == 0}, "a deleted row is back")
        self.assertGreater(len(done), 20)
        everything = {**self.points, **more}
        self.points = {n: everything[n] for n in there}
        self.assertEqual(sorted(self.search(self.groups[0], limit=len(there))), sorted(there))
        self.assertGreater(self.recall(), 0.95)
        self.db.ask("VACUUM")
        self.assertGreater(self.recall(), 0.95)


if __name__ == "__main__":
    unittest.main()
