"""Chapter 15: points for words, and two rankings that become one."""
import math
import random
import re
import time
import unittest
from collections import Counter

from talk import ServerError, source
from tests.harness import Lesson

COLUMNS = "id integer PRIMARY KEY, name text, kind text, city text, day date, price integer, about text, meaning vector(64)"


def split(*texts):
    return re.findall(r"\w+", " ".join(t for t in texts if t).lower())


def bm25(texts, question):
    """Points for each text, straight from the formula. `texts` is a dictionary."""
    words = {n: split(*t) for n, t in texts.items()}
    average, total = sum(map(len, words.values())) / len(words), dict.fromkeys(words, 0.0)
    for word in set(split(question)):
        count = sum(word in w for w in words.values())
        rare = math.log(1 + (len(words) - count + 0.5) / (count + 0.5))
        for n, w in words.items():
            often = w.count(word)
            total[n] += rare * often * 2.2 / (often + 1.2 * (0.25 + 0.75 * len(w) / average))
    return total


class Words(Lesson):
    options = ("--nap", "1000")

    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=60)
        self.rng = random.Random(15)

    def text(self):
        """Words of which some are common and some are rare."""
        return " ".join(f"w{int(60 * self.rng.random() ** 2.5)}" for _ in range(self.rng.randint(1, 30)))

    def fill(self, count):
        self.texts = {n: (self.text(), self.text() if n % 7 else None) for n in range(count)}
        self.db.ask("CREATE TABLE t (id integer PRIMARY KEY, title text, body text)")
        self.add(self.texts)
        self.db.ask("CREATE INDEX found ON t USING bm25 (title, body)")

    def add(self, texts):
        self.db.ask("INSERT INTO t VALUES " + ", ".join(
            f"({n}, '{a}', {'NULL' if b is None else repr(b)})" for n, (a, b) in texts.items()))

    def compare(self, question, limit=10):
        """The index, and every single row, must agree with the formula."""
        wanted = bm25(self.texts, question)
        rows = self.db.rows(f"SELECT id, (title, body) <@> '{question}' AS points FROM t ORDER BY points LIMIT {limit}")
        best = sorted(wanted.values(), reverse=True)[:limit]
        self.assertEqual(len(rows), len(best))
        for (n, points), other in zip(rows, best):
            self.assertAlmostEqual(-float(points), other, 6)
            self.assertAlmostEqual(-float(points), wanted[int(n)], 6)

    def test_the_formula(self):
        self.fill(300)
        plan = self.db.rows("EXPLAIN SELECT id FROM t ORDER BY (title, body) <@> 'w5 w40' LIMIT 10")
        self.assertIn("found", str(plan))
        for question in ("w0", "w5 w40", "w59 w58 w57", "w1 w1 w2 nothing", "nothing"):
            self.compare(question)
        self.compare("w55", limit=300)
        self.stop_nicely()
        self.db = self.client(self.start(*self.options), timeout=60)
        self.compare("w3 w30")

    def test_changes(self):
        self.fill(200)
        more = {n: (self.text(), self.text()) for n in range(500, 560)}
        self.texts |= more
        self.add(more)
        self.compare("w4 w33")
        for n in range(0, 200, 3):
            del self.texts[n]
            self.db.ask(f"DELETE FROM t WHERE id = {n}")
        for n in range(1, 60, 3):
            self.texts[n] = "w4 w4 new", None
            self.db.ask(f"UPDATE t SET title = 'w4 w4 new', body = NULL WHERE id = {n}")
        self.db.ask("BEGIN; DELETE FROM t; ROLLBACK")
        best = self.db.rows("SELECT id FROM t ORDER BY (title, body) <@> 'new' LIMIT 25")
        self.assertEqual({int(n) for n, in best[:20]}, set(range(1, 60, 3)))
        self.db.ask("VACUUM")          # until then, old versions still count when words are weighed
        self.compare("w4 w33")
        self.compare("new w10 w20")
        self.db.ask("DELETE FROM t; VACUUM")
        self.assertEqual(self.db.rows("SELECT id FROM t ORDER BY (title, body) <@> 'w1' LIMIT 5"), [])

    def test_how_words_are_read(self):
        self.db.ask("CREATE TABLE t (id integer, x text); CREATE INDEX ON t USING bm25 (x)")
        self.db.ask("INSERT INTO t VALUES (1, 'Café Noir'), (2, 'the TRAIN, the rain.'), (3, 'brain'), (4, NULL), (5, '')")
        for word, n in (("cafe", "1"), ("CAFÉ!", "1"), ("rain", "2"), ("Train?", "2"), ("brain", "3")):
            self.assertEqual(self.db.rows(f"SELECT id FROM t WHERE x <@> '{word}' < 0"), [[n]], word)
        self.assertEqual(self.db.rows("SELECT id FROM t WHERE x <@> 'rai' < 0"), [])
        self.assertEqual(len(self.db.rows("SELECT id FROM t ORDER BY x <@> 'rain' LIMIT 10")), 5)
        self.assertEqual(self.db.rows("SELECT id FROM t ORDER BY x <@> 'rain' LIMIT 1 OFFSET 0"), [["2"]])
        long = "x" * 5000
        self.db.ask(f"INSERT INTO t VALUES (6, '{long}')")
        self.assertEqual(self.db.rows(f"SELECT id FROM t WHERE x <@> '{long}' < 0"), [["6"]])

    def test_mistakes(self):
        self.db.ask("CREATE TABLE t (id integer, x text, y text); INSERT INTO t VALUES (1, 'a', 'b')")
        self.fails("55000", self.db, "SELECT id FROM t ORDER BY x <@> 'a' LIMIT 1")
        self.fails("42804", self.db, "CREATE INDEX ON t USING bm25 (id)")
        self.fails("0A000", self.db, "CREATE UNIQUE INDEX ON t USING bm25 (x)")
        self.db.ask("CREATE INDEX ON t USING bm25 (x)")
        self.assertEqual(self.db.rows("SELECT id FROM t WHERE x <@> 'a' < 0"), [["1"]])
        self.fails("55000", self.db, "SELECT id FROM t ORDER BY (x, y) <@> 'a' LIMIT 1")
        self.fails("0A000", self.db, "SELECT x <@> y FROM t")
        self.fails("0A000", self.db, "SELECT id FROM t ORDER BY rrf(x <@> 'a', id)")
        self.assertEqual(self.db.rows("SELECT x <@> NULL FROM t"), [[None]])

    def test_after_a_crash(self):
        self.fill(100)
        self.db.ask("BEGIN; DELETE FROM t WHERE id < 50")
        more = {n: (self.text(), self.text()) for n in range(500, 900)}
        for n, row in more.items():
            other = getattr(self, "other", None) or self.client(timeout=60)
            self.other = other
            other.ask(f"INSERT INTO t VALUES ({n}, '{row[0]}', '{row[1]}')")
            self.texts[n] = row
        self.server.kill()
        self.db = self.client(self.start(*self.options), timeout=60)
        self.compare("w2 w22")
        self.db.ask("VACUUM")
        self.compare("w2 w22")


class Both(Lesson):
    options = ("--nap", "1000")

    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=60)
        self.db.ask(f"CREATE TABLE events ({COLUMNS})")
        self.db.ask(source("\\i shop/events.sql"))
        self.db.ask("UPDATE events SET meaning = embed(name || '. ' || about)")
        self.db.ask("CREATE INDEX ON events USING bm25 (name, about); VACUUM ANALYZE")

    def names(self, order, where="", limit=5):
        return [name for name, in self.db.rows(f"SELECT name FROM events {where} ORDER BY {order} LIMIT {limit}")]

    def merged(self, text, where="", limit=40, depth=40):
        """The same ranking, calculated here."""
        total = Counter()
        for order, only in ((f"meaning <=> embed('{text}')", ""), (f"(name, about) <@> '{text}'", f"(name, about) <@> '{text}' < 0")):
            condition = " AND ".join(filter(None, [where.replace("WHERE ", ""), only]))
            for place, name in enumerate(self.names(order, condition and "WHERE " + condition, depth), 1):
                total[name] += 1 / (60 + place)
        return dict(total)

    def test_the_story(self):
        self.assertNotIn("Rain Trio", self.names("meaning <=> embed('Rain Trio')", limit=10))
        self.assertEqual(self.names("(name, about) <@> 'Rain Trio'")[0], "Rain Trio")
        both = "rrf(meaning <=> embed('{0}'), (name, about) <@> '{0}')"
        self.assertIn("Rain Trio", self.names(both.format("Rain Trio"), limit=10))
        self.assertEqual(self.names(both.format("a quiet evening with a saxophone"))[0], "Ida Solheim Quartet")
        self.assertIn("Blue Hour Piano", self.names(both.format("something calm for a Sunday evening")))

    def test_rrf(self):
        for text in ("rain trio", "calm piano", "loud guitars and drums", "nothing"):
            for where in ("", "WHERE city = 'Vienna'", "WHERE price < 20 AND kind <> 'jazz'"):
                wanted = self.merged(text, where)
                found = self.names(f"rrf(meaning <=> embed('{text}'), (name, about) <@> '{text}')", where, 30)
                self.assertEqual(len(found), min(30, len(wanted)))
                points = [wanted[name] for name in found]
                for a, b in zip(points, sorted(wanted.values(), reverse=True)):
                    self.assertAlmostEqual(a, b, 9)

    def test_with_a_graph(self):
        self.db.ask("CREATE TABLE a (id integer PRIMARY KEY, x text, m vector(64))")
        self.db.ask("INSERT INTO a SELECT a.id * 1000 + b.id, a.name || '. ' || b.about, embed(a.name || '. ' || b.about) FROM events AS a, events AS b WHERE a.id <= 5")
        self.db.ask("CREATE INDEX words ON a USING bm25 (x); CREATE INDEX graph ON a USING hnsw (m vector_cosine_ops); ANALYZE")
        sql = "SELECT id FROM a ORDER BY rrf(m <=> embed('rain in the night'), x <@> 'rain in the night') LIMIT 5"
        plan = str(self.db.rows("EXPLAIN " + sql))
        self.assertTrue("words" in plan and "graph" in plan, plan)
        self.assertEqual(len(self.db.rows(sql)), 5)


if __name__ == "__main__":
    unittest.main()
