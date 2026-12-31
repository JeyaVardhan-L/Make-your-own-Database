"""Compares the guide's database with PostgreSQL itself.

    PSQL             path of a psql program; several may be joined by os.pathsep
    REAL_POSTGRES    port of a real PostgreSQL on this machine, user nightowl, no password

    python -m unittest tests.extra.test_real_postgres

Tests are skipped, and say so, when these are not set.
"""
import os
import shutil
import struct
import subprocess
import unittest
import unittest.mock

from course import LESSONS
from talk import Client, ServerError
from tests.extra.queries import QUERIES
from tests.harness import Lesson
from tests.test_11_locks import EXPECTED, LEVELS, play

PSQL = [p for p in os.environ.get("PSQL", shutil.which("psql") or "").split(os.pathsep) if p]
REAL = int(os.environ.get("REAL_POSTGRES", 0))


@unittest.skipUnless(PSQL, "set PSQL to the path of psql")
class WithPsql(Lesson):
    def psql(self, program, script, *options):
        done = subprocess.run(
            [program, "-X", "-h", "127.0.0.1", "-p", str(self.server.port), "-U", "nightowl", *options],
            input=script, text=True, encoding="utf-8", capture_output=True, timeout=30,
            env=os.environ | {"PGCONNECT_TIMEOUT": "10"})
        return done.stdout, done.stderr

    def test_the_session_in_chapter_1(self):
        for program in PSQL:
            with self.subTest(program):
                out, err = self.psql(program, "SELECT 1;\nSELEC 1;\n;\nSELECT 2;\n\\q\n")
                self.assertEqual(out.split("\n\n")[0], " ?column? \n----------\n        1\n(1 row)")
                self.assertEqual(out.count("(1 row)"), 2)
                self.assertTrue(err.startswith("ERROR:  "), err)
                self.assertNotIn("WARNING", out + err)

    def test_psql_logs_in_with_a_password(self):
        self.client().ask("CREATE USER nightowl PASSWORD 'blue door, = 7'")
        for program in PSQL:
            with self.subTest(program):
                with unittest.mock.patch.dict("os.environ", PGPASSWORD="blue door, = 7"):
                    out, err = self.psql(program, "SELECT current_user;\n")
                self.assertIn(" nightowl\n(1 row)", out, err)
                with unittest.mock.patch.dict("os.environ", PGPASSWORD="red door"):
                    out, err = self.psql(program, "SELECT 1;\n")
                self.assertEqual(out, "")
                self.assertIn('password authentication failed for user "nightowl"', err)

    def test_the_newest_protocol_psql_can_ask_for(self):
        for program in PSQL:
            with self.subTest(program):
                out, err = self.psql(program, "SELECT 1;\n", "-d", "dbname=x max_protocol_version=latest")
                if "invalid connection option" in err:      # an older psql
                    continue
                self.assertIn("(1 row)", out, err)


@unittest.skipUnless(REAL, "set REAL_POSTGRES to the port of a real server")
class SameBytes(Lesson):
    def both(self):
        real = Client(REAL, "nightowl", "postgres", timeout=10)
        self.addCleanup(real.close)
        return self.client(), real

    def test_answers_are_the_same_byte_for_byte(self):
        ours, real = self.both()
        for sql in (b"SELECT 1", b"SELECT 1;", b"select -42", b"", b";", b" ; "):
            got = []
            for c in (ours, real):
                c.send(b"Q", sql + b"\0")
                messages = [c.read()]
                while messages[-1][0] != b"Z":
                    messages.append(c.read())
                got.append(messages)
            self.assertEqual(*got, sql)

    def test_negotiation_is_the_same(self):
        got = []
        for port, name in ((self.server.port, b"nightowl"), (REAL, b"postgres")):
            c = Client(port, greet=False, timeout=10)
            self.addCleanup(c.close)
            c.send(b"", struct.pack("!i", (3 << 16) + 9999) + b"user\0nightowl\0database\0" + name + b"\0_pq_.owl\0x\0\0")
            got.append(c.read())
        self.assertEqual(*got)


@unittest.skipUnless(REAL, "set REAL_POSTGRES to the port of a real server")
class SameAnswers(Lesson):
    """Every query in queries.py, on both servers. The real one gets a database of its own for this."""
    maxDiff = None

    def ask(self, client, sql):
        try:
            return [(a.tag, a.names, [min(t, 16384) for t in a.types], a.rows) for a in client.ask(sql)]    # an extension's types have no fixed numbers
        except ServerError as problem:
            return problem.code

    def same(self, chapter):
        admin = Client(REAL, "nightowl", "postgres", timeout=60)
        self.addCleanup(admin.close)
        name = f"nightowl_guide_{chapter}"
        admin.ask(f"DROP DATABASE IF EXISTS {name}")
        admin.ask(f"CREATE DATABASE {name}")
        real = Client(REAL, "nightowl", name, timeout=60)
        if chapter >= 13:
            real.ask("CREATE EXTENSION vector")
        ours = self.client(timeout=60)
        try:
            for sql in QUERIES[chapter].strip().splitlines():
                loose = sql.startswith("sorted ")
                sql = sql.removeprefix("sorted ")
                a, b = self.ask(ours, sql), self.ask(real, sql)
                if loose:
                    for answers in (a, b):
                        answers[0][3].sort(key=str)
                with self.subTest(sql):
                    self.assertEqual(a, b, "ours, then PostgreSQL's")
        finally:
            real.close()
            admin.ask(f"DROP DATABASE {name}")


RIGHTS = """
SELECT * FROM b
GRANT SELECT ON b TO mira
SELECT * FROM b ORDER BY id
SELECT count(*), sum(x) FROM b
SELECT id FROM b WHERE wish::integer = 1
SELECT id FROM b WHERE customer = 'ben' OR true ORDER BY id
SELECT e.id, b.id, b.wish FROM e LEFT JOIN b ON b.id = e.id ORDER BY e.id
SELECT e.id, b.id FROM e JOIN b ON b.id = e.id
GRANT SELECT ON e TO mira
SELECT e.id, b.id, b.wish FROM e LEFT JOIN b ON b.id = e.id ORDER BY e.id
SELECT e.id, b.id FROM e JOIN b ON b.id = e.id AND b.wish::integer = 1
SELECT id FROM b FOR UPDATE
INSERT INTO b VALUES (10, 'mira', 1, '1')
UPDATE b SET x = 0
DELETE FROM b
DROP TABLE b
CREATE TABLE c (x integer)
GRANT ALL ON b TO mira
INSERT INTO b VALUES (10, 'mira', 1, '1')
INSERT INTO b VALUES (11, 'ben', 1, '1')
INSERT INTO b VALUES (12, NULL, 1, '1')
UPDATE b SET x = x + 1
UPDATE b SET customer = 'ben' WHERE id = 10
UPDATE b SET x = 1 WHERE wish::integer = 1 AND id = 10
DELETE FROM b WHERE customer = 'ben'
DELETE FROM b WHERE id < 5
SELECT * FROM b ORDER BY id
SELECT id FROM b ORDER BY id FOR UPDATE
CREATE POLICY few ON b TO mira USING (x < 3)
SELECT * FROM b ORDER BY id
DROP POLICY own ON b
SELECT * FROM b ORDER BY id
REVOKE DELETE, UPDATE ON b FROM mira
DELETE FROM b
SELECT count(*) FROM b
REVOKE ALL ON b FROM mira
SELECT count(*) FROM b
"""


@unittest.skipUnless(REAL, "set REAL_POSTGRES to the port of a real server")
class SameRights(Lesson):
    """Chapter 16. GRANT, REVOKE and the policies come from the owner, and everything else from mira."""
    maxDiff = None

    def script(self, owner, mira):
        owner.ask("CREATE TABLE b (id integer PRIMARY KEY, customer text, x integer, wish text); CREATE TABLE e (id integer PRIMARY KEY)")
        owner.ask("INSERT INTO b VALUES " + ", ".join(f"({n}, {who}, {n % 4}, {wish})" for n, who, wish in (
            (1, "'mira'", "'1'"), (2, "'ben'", "'secret'"), (3, "NULL", "'hidden'"), (4, "'mira'", "'2'"), (5, "'ben'", "NULL"), (6, "'mira'", "'3'"))))
        owner.ask("INSERT INTO e VALUES (1), (2), (3), (6), (9)")
        owner.ask("CREATE POLICY own ON b USING (customer = current_user)")
        for sql in RIGHTS.strip().splitlines():
            who = owner if sql.split()[0] in ("GRANT", "REVOKE") or "POLICY" in sql else mira
            try:
                yield sql, [(a.tag, a.rows) for a in who.ask(sql)]
            except ServerError as problem:
                yield sql, problem.code

    def test_rights_and_rules(self):
        admin = Client(REAL, "nightowl", "postgres", timeout=60)
        self.addCleanup(admin.close)
        for sql in ("DROP DATABASE IF EXISTS nightowl_guide_rights", "DROP ROLE IF EXISTS mira", "CREATE DATABASE nightowl_guide_rights", "CREATE USER mira"):
            admin.ask(sql)
        ours = self.client(timeout=60)
        ours.ask("CREATE USER nightowl PASSWORD 'a'; CREATE USER mira PASSWORD 'b'")
        real = [Client(REAL, name, "nightowl_guide_rights", timeout=60) for name in ("nightowl", "mira")]
        try:
            theirs = self.script(*real)
            for number, (sql, a) in enumerate(self.script(ours, self.client(user="mira", password="b", timeout=60))):
                b = next(theirs)[1]
                if number == 0:        # the real server wants this, too, and now its table exists
                    real[0].ask("ALTER TABLE b ENABLE ROW LEVEL SECURITY")
                with self.subTest(sql):
                    self.assertEqual(a, b, "ours, then PostgreSQL's")
        finally:
            for client in real:
                client.close()
            admin.ask("DROP DATABASE nightowl_guide_rights")
            admin.ask("DROP ROLE mira")


@unittest.skipUnless(REAL, "set REAL_POSTGRES to the port of a real server")
class SameEncounters(unittest.TestCase):
    """The scenes of chapter 11, played on PostgreSQL. What the guide says about the levels should hold there, too."""

    def test_every_scene_at_every_level(self):
        admin = Client(REAL, "nightowl", "postgres", timeout=60)
        self.addCleanup(admin.close)
        admin.ask("DROP DATABASE IF EXISTS nightowl_guide_scenes")
        admin.ask("CREATE DATABASE nightowl_guide_scenes")
        clients = []

        def connect():
            clients.append(Client(REAL, "nightowl", "nightowl_guide_scenes", timeout=30))
            # Otherwise it reads the whole table, because the table is so small, and remembers all of it as read.
            clients[-1].ask("SET enable_seqscan = off")
            return clients[-1]

        try:
            for scene, expected in EXPECTED.items():
                for level, answer in zip(LEVELS, expected):
                    with self.subTest(scene.__name__, level=level):
                        self.assertEqual(play(scene, level, connect), answer)
        finally:
            for client in clients:
                client.close()
            admin.ask("DROP DATABASE nightowl_guide_scenes")


for chapter in QUERIES:
    if chapter <= len(LESSONS):
        setattr(SameAnswers, f"test_chapter_{chapter:02}", lambda self, n=chapter: self.same(n))
