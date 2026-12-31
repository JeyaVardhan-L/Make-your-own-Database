"""Chapter 13: vectors, distances, and texts that become vectors."""
import math
import random
import struct
import unittest

from talk import source
from tests.harness import Lesson

COLUMNS = "id integer PRIMARY KEY, name text, kind text, city text, day date, price integer, about text, meaning vector(64)"


def small(numbers):
    """The same numbers in 4 bytes each, which is what a vector column keeps."""
    return struct.unpack(f"{len(numbers)}f", struct.pack(f"{len(numbers)}f", *numbers))


def literal(numbers):
    return "[" + ",".join(map(repr, numbers)) + "]"


def cosine(a, b):
    return 1 - math.sumprod(a, b) / math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))


class Vectors(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=30)

    def one(self, sql):
        return self.db.rows("SELECT " + sql)[0][0]

    def test_store_and_read(self):
        self.db.ask("CREATE TABLE v (id integer PRIMARY KEY, name text, place vector(3), day date)")
        self.db.ask("INSERT INTO v VALUES (1, 'a', '[1, 2.5 ,-3]', '2027-01-01'), (2, NULL, NULL, NULL), (3, 'c', '[0.1,1e-7,123456.789]', NULL)")
        expected = [["1", "a", "[1,2.5,-3]", "2027-01-01"], ["2", None, None, None], ["3", "c", "[0.1,1e-07,123456.79]", None]]
        self.assertEqual(self.db.rows("SELECT * FROM v ORDER BY id"), expected)
        self.stop_nicely()
        self.db = self.client(self.start())
        self.assertEqual(self.db.rows("SELECT * FROM v ORDER BY id"), expected)
        self.db.ask("UPDATE v SET place = '[7,8,9]' WHERE id = 2; ANALYZE; VACUUM")
        self.assertEqual(self.db.rows("SELECT id FROM v WHERE place = '[7,8,9]'"), [["2"]])
        self.assertEqual(self.db.rows("SELECT id FROM v ORDER BY place <-> '[7,8,10]' LIMIT 1"), [["2"]])

    def test_distances(self):
        self.assertEqual(self.one("'[1,2,3]'::vector(3) <-> '[4,6,3]'"), "5")
        self.assertEqual(self.one("'[1,2,3]' <#> '[4,6,3]'::vector(3)"), "-25")
        self.assertEqual(self.one("'[1,0]'::vector(2) <=> '[0,9]'"), "1")
        self.assertEqual(self.one("'[2,0]'::vector(2) <=> '[-1,0]'"), "2")
        self.assertEqual(self.one("'[3,4]'::vector(2) <=> '[6,8]'"), "0")
        self.assertIsNone(self.one("'[3,4]'::vector(2) <=> NULL"))

    def test_mistakes(self):
        self.db.ask("CREATE TABLE v (place vector(3))")
        self.fails("22000", self.db, "INSERT INTO v VALUES ('[1,2]')")
        self.fails("22P02", self.db, "INSERT INTO v VALUES ('1,2,3')")
        self.fails("22P02", self.db, "INSERT INTO v VALUES ('[1,two,3]')")
        self.fails("22000", self.db, "SELECT '[1,2]'::vector(2) <-> '[1,2,3]'::vector(3)")
        self.fails("42883", self.db, "SELECT 1 <-> 2")
        self.fails("22023", self.db, "CREATE TABLE w (place vector(0))")
        self.assertEqual(self.db.rows("SELECT count(*) FROM v"), [["0"]])

    def test_the_nearest_ones(self):
        rng = random.Random(13)
        points = {n: small([rng.gauss(0, 1) for _ in range(8)]) for n in range(500)}
        self.db.ask("CREATE TABLE v (id integer PRIMARY KEY, half integer, place vector(8))")
        self.db.ask("INSERT INTO v VALUES " + ", ".join(f"({n}, {n % 2}, '{literal(p)}')" for n, p in points.items()))
        for sign, distance in (("<->", math.dist), ("<=>", cosine), ("<#>", lambda a, b: -math.sumprod(a, b))):
            for _ in range(5):
                query = small([rng.gauss(0, 1) for _ in range(8)])
                best = sorted((n for n in points if n % 2), key=lambda n: distance(points[n], query))[:7]
                found = self.db.rows(f"SELECT id FROM v WHERE half = 1 ORDER BY place {sign} '{literal(query)}' LIMIT 7")
                self.assertEqual([int(n) for n, in found], best, sign)

    def test_two_sizes_and_an_index(self):
        """A vector can be a key, like any other value."""
        self.db.ask("CREATE TABLE a (place vector(2) PRIMARY KEY); CREATE TABLE b (place vector(100))")
        self.db.ask("INSERT INTO a VALUES ('[1,2]'), ('[-1,2]'), ('[1,-2]')")
        self.fails("23505", self.db, "INSERT INTO a VALUES ('[1,2]')")
        self.assertEqual(self.db.rows("SELECT * FROM a ORDER BY place"), [["[-1,2]"], ["[1,-2]"], ["[1,2]"]])
        self.db.ask(f"INSERT INTO b VALUES ('{literal([0.5] * 100)}')")
        self.assertEqual(self.db.rows("SELECT * FROM b"), [["[" + ",".join(["0.5"] * 100) + "]"]])


class Meaning(Lesson):
    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=30)

    def far(self, a, b):
        return float(self.db.rows(f"SELECT embed('{a}') <=> embed('{b}')")[0][0])

    def test_similar_texts_are_close(self):
        for same, a, b in (("calm music", "a quiet concert", "a broken engine"), ("trumpet", "trombone", "invoice"),
                           ("children", "kids", "electricity"), ("sad songs", "melancholy melodies", "quick lunch")):
            self.assertLess(self.far(same, a), self.far(same, b), same)

    def test_what_does_not_matter(self):
        self.assertAlmostEqual(self.far("Calm Music", "music calm"), 0, 6)
        self.assertAlmostEqual(self.far("café", "CAFE"), 0, 6)
        self.assertAlmostEqual(self.far("piano", "piano piano piano"), 0, 6)

    def test_the_numbers(self):
        """The first numbers, calculated from the model itself, before its numbers were stored in one byte."""
        for text, wanted in EXPECTED.items():
            place = [float(x) for x in self.db.rows(f"SELECT embed('{text}')")[0][0].strip("[]").split(",")]
            self.assertEqual(len(place), 64)
            self.assertAlmostEqual(math.hypot(*place), 1, 5)
            for a, b in zip(place, wanted):
                self.assertAlmostEqual(a, b, 2, text)

    def test_nothing_to_go_by(self):
        self.assertEqual(self.db.rows("SELECT embed(''), embed(NULL)"), [[None, None]])

    def test_the_shop(self):
        self.db.ask(f"CREATE TABLE events ({COLUMNS})")
        self.assertEqual(self.db.ask(source("\\i shop/events.sql"))[0].tag, "INSERT 0 200")
        self.assertEqual(self.db.ask("UPDATE events SET meaning = embed(name || '. ' || about)")[0].tag, "UPDATE 200")

        def search(text, more=""):
            return [name for name, in self.db.rows(f"SELECT name FROM events {more} ORDER BY meaning <=> embed('{text}') LIMIT 5")]
        self.assertEqual(search("something calm for a Sunday evening")[:2], ["Blue Hour Piano", "Hush"])
        self.assertEqual(search("I cannot sleep")[0], "The Art of Falling Asleep")
        self.assertIn("The Late Shift", search("I cannot sleep", "WHERE city = 'Vienna'"))


EXPECTED = {
    "something calm for a Sunday evening": [-0.3981, -0.0486, 0.0071, 0.1728, -0.2232, 0.3612],
    "The vibraphonist plays Overtures!": [-0.0602, -0.0636, -0.1905, 0.0833, 0.005, 0.0063],
}


if __name__ == "__main__":
    unittest.main()
