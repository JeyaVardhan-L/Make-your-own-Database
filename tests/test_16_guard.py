"""Chapter 16: passwords, rights, rules for rows, and limits."""
import math
import random
import threading
import time
import unittest

from talk import Client, ServerError
from tests.harness import Lesson

OWNER, SECRET = "nightowl", "a long secret, with = and ,"


class Recorder(Client):
    """Remembers what it sent during the login."""

    def send(self, kind, body=b""):
        if not hasattr(self, "sent"):
            self.sent = []
        self.sent.append((kind, body))
        super().send(kind, body)


class Guard(Lesson):
    options = ("--nap", "1000")

    def setUp(self):
        super().setUp()
        self.db = self.client(timeout=60)
        self.passwords = {OWNER: SECRET}

    def users(self, *names):
        self.db.ask(f"CREATE USER {OWNER} PASSWORD '{SECRET}'")
        for name in names:
            self.passwords[name] = f"secret of {name}"
            self.db.ask(f"CREATE USER {name} PASSWORD 'secret of {name}'")

    def enter(self, name, password=None, server=None):
        return self.client(server, user=name, password=password or self.passwords[name], timeout=60)

    def refused(self, name, password):
        with self.assertRaises(ServerError) as caught:
            self.enter(name, password)
        self.assertEqual(caught.exception.code, "28P01")
        return str(caught.exception).replace(name, "?")


class Doors(Guard):
    def test_passwords(self):
        early = self.client(user="anybody")
        early.rows("SELECT 1")
        self.users("mira")
        for sql in ("SELECT 1", "CREATE TABLE t (x integer)", "SET max_rows = 1"):
            self.fails("28000", early, sql)        # it came in before there were passwords
        for name in ("anybody", "mira", OWNER):
            with self.assertRaises(ServerError):
                self.client(user=name)     # without a password
        wrong = self.refused("mira", "wrong")
        self.assertEqual(self.refused("nobody", "wrong"), wrong, "a stranger must not learn which names exist")
        self.refused("mira", SECRET)
        self.assertEqual(self.enter("mira").rows("SELECT current_user"), [["mira"]])
        self.fails("42710", self.db, "CREATE USER mira PASSWORD 'x'")
        self.server.kill()
        server = self.start(*self.options)
        self.assertEqual(self.enter("mira", server=server).rows("SELECT 1"), [["1"]])
        for file in self.folder.iterdir():
            self.assertNotIn(b"secret of mira", file.read_bytes(), file.name)

    def test_a_recorded_login_is_useless(self):
        self.users()
        good = Recorder(self.server.port, user=OWNER, password=SECRET, timeout=10)
        self.addCleanup(good.close)
        messages = [body for kind, body in good.sent if kind == b"p"]
        self.assertEqual(len(messages), 2)
        self.assertNotIn(SECRET.encode(), b"".join(messages))
        thief = Client(self.server.port, greet=False, timeout=10)
        self.addCleanup(thief.close)
        thief.send(b"", (3 << 16).to_bytes(4, "big") + f"user\0{OWNER}\0\0".encode())
        self.assertEqual(thief.read()[0], b"R")
        thief.send(b"p", messages[0])
        self.assertEqual(thief.read()[0], b"R")
        thief.send(b"p", messages[1])
        kind, body = thief.read()
        self.assertEqual(kind, b"E")
        self.assertIn(b"28P01", body)

    def salt(self, name):
        client = Client(self.server.port, greet=False, timeout=10)
        self.addCleanup(client.close)
        client.send(b"", (3 << 16).to_bytes(4, "big") + f"user\0{name}\0\0".encode())
        client.read()
        client.send(b"p", b"SCRAM-SHA-256\0\0\0\0\x09n,,n=,r=x")
        return client.read()[1].split(b",")[1:]

    def test_unknown_names_look_like_known_ones(self):
        self.users("mira")
        for name in ("mira", "nobody"):
            self.assertEqual(self.salt(name), self.salt(name), name)
        self.assertEqual([len(part) for part in self.salt("mira")], [len(part) for part in self.salt("nobody")])
        self.assertNotEqual(self.salt("nobody"), self.salt("somebody"))

    def test_nonsense_instead_of_a_login(self):
        self.users()
        for body in (b"", b"PLAIN\0", b"SCRAM-SHA-256\0\0\0\0\x02hi", b"SCRAM-SHA-256\0\0\0\0\x05n,,\xff\xfe"):
            client = Client(self.server.port, greet=False, timeout=10)
            self.addCleanup(client.close)
            client.send(b"", (3 << 16).to_bytes(4, "big") + f"user\0{OWNER}\0\0".encode())
            client.read()
            client.send(b"p", body)
            self.assertEqual(client.read()[0], b"E")
        client = Client(self.server.port, greet=False, timeout=10)
        self.addCleanup(client.close)
        client.send(b"", (3 << 16).to_bytes(4, "big") + f"user\0{OWNER}\0\0".encode())
        client.read()
        client.send(b"Q", b"SELECT 1\0")       # a query in place of the password
        self.assertEqual(client.read()[0], b"E")
        self.assertEqual(self.enter(OWNER).rows("SELECT 1"), [["1"]])


class Rights(Guard):
    def setUp(self):
        super().setUp()
        self.db.ask("CREATE TABLE a (id integer PRIMARY KEY, x integer); CREATE TABLE b (id integer PRIMARY KEY, x integer)")
        self.db.ask("INSERT INTO a VALUES (1, 1), (2, 2); INSERT INTO b VALUES (1, 1)")
        self.users("mira")
        self.mira = self.enter("mira")

    def test_nothing_is_allowed_at_first(self):
        for sql in ("SELECT * FROM a", "SELECT 1 FROM b, a", "INSERT INTO a VALUES (9, 9)", "UPDATE a SET x = 1", "DELETE FROM a",
                    "EXPLAIN SELECT * FROM a", "EXPLAIN ANALYZE SELECT * FROM a", "CREATE TABLE c (x integer)", "CREATE INDEX ON a (x)", "DROP TABLE a",
                    "VACUUM", "ANALYZE a", "CREATE USER eve PASSWORD 'x'", "DROP USER nightowl", "GRANT ALL ON a TO mira", "REVOKE ALL ON a FROM mira",
                    "ALTER USER mira SET max_rows = 0", "CREATE POLICY p ON a USING (true)", "DROP POLICY p ON a", "SELECT 1; DROP TABLE a"):
            self.fails("42501", self.mira, sql)
        self.assertEqual(self.mira.rows("SELECT 1 + 1"), [["2"]])
        self.assertEqual(self.db.rows("SELECT count(*) FROM a"), [["2"]])

    def test_grant_and_revoke(self):
        self.db.ask("GRANT SELECT ON a TO mira")
        self.assertEqual(len(self.mira.rows("SELECT * FROM a")), 2)
        for sql in ("SELECT * FROM a FOR UPDATE", "SELECT * FROM a JOIN b ON a.id = b.id", "INSERT INTO a SELECT 9, 9", "DELETE FROM a"):
            self.fails("42501", self.mira, sql)
        self.db.ask("GRANT DELETE, UPDATE ON b TO mira")
        for sql in ("DELETE FROM b WHERE x = 1", "UPDATE b SET x = 2 WHERE x = 1"):    # the count would tell what x is
            self.fails("42501", self.mira, sql)
        self.db.ask("REVOKE ALL ON b FROM mira")
        self.db.ask("GRANT INSERT ON b TO mira")
        self.mira.ask("INSERT INTO b SELECT id + 10, x FROM a")
        self.fails("42501", self.mira, "INSERT INTO b SELECT id + 20, x FROM b")
        self.db.ask("GRANT ALL ON b TO mira")
        self.mira.ask("UPDATE b SET x = 5 WHERE id > 10; DELETE FROM b WHERE id = 11")
        self.db.ask("REVOKE UPDATE, DELETE ON b FROM mira")
        self.fails("42501", self.mira, "UPDATE b SET x = 5")
        self.assertEqual(self.mira.rows("SELECT id, x FROM b ORDER BY id"), [["1", "1"], ["12", "5"]])
        self.server.kill()             # rights must survive this
        server = self.start(*self.options)
        mira = self.enter("mira", server=server)
        self.assertEqual(len(mira.rows("SELECT * FROM b")), 2)
        self.fails("42501", mira, "DELETE FROM b")

    def test_a_removed_user(self):
        self.db.ask("GRANT SELECT ON a TO mira; DROP USER mira")
        with self.assertRaises(ServerError):
            self.mira.ask("SELECT * FROM a")
        self.refused("mira", self.passwords["mira"])
        self.fails("42501", self.db, "DROP USER nightowl")
        self.fails("42704", self.db, "DROP USER mira")
        self.fails("42704", self.db, "GRANT SELECT ON a TO mira")

    def test_limits(self):
        self.db.ask("ALTER USER mira SET max_rows = 100; ALTER USER mira SET statement_timeout = 300")
        mira = self.enter("mira")
        self.assertEqual(len(mira.rows("SELECT * FROM generate_series(1, 100) AS n")), 100)
        self.fails("54000", mira, "SELECT * FROM generate_series(1, 101) AS n")
        start = time.perf_counter()
        self.fails("57014", mira, "SELECT count(*) FROM generate_series(1, 3000) AS a, generate_series(1, 30000) AS b")
        self.assertLess(time.perf_counter() - start, 3)
        for sql in ("SET max_rows = 101", "SET max_rows = 0", "SET statement_timeout = 0", "SET statement_timeout = 301"):
            self.fails("42501", mira, sql)
        mira.ask("SET max_rows = 5")
        self.fails("54000", mira, "SELECT * FROM generate_series(1, 6) AS n")
        self.fails("22023", self.db, "ALTER USER mira SET hnsw.ef_search = 0")
        self.fails("42704", self.db, "ALTER USER mira SET nonsense = 1")

    def test_waiting_has_a_limit_too(self):
        self.db.ask("GRANT ALL ON a TO mira; BEGIN; UPDATE a SET x = 7 WHERE id = 1")
        self.mira.ask("SET statement_timeout = 300")
        start = time.perf_counter()
        self.fails("57014", self.mira, "UPDATE a SET x = 8 WHERE id = 1")
        self.assertTrue(0.25 < time.perf_counter() - start < 3)
        self.db.ask("COMMIT")
        self.mira.ask("UPDATE a SET x = 9 WHERE id = 1")


class Rules(Guard):
    def setUp(self):
        super().setUp()
        rng = self.rng = random.Random(16)
        self.db.ask("CREATE TABLE b (id integer PRIMARY KEY, customer text, x integer, wish text); CREATE TABLE e (id integer PRIMARY KEY, x integer, kind text)")
        who = ["'mira'"] * 2 + ["'ben'"] * 5 + ["'eve'"] * 5 + ["NULL"]
        self.db.ask("INSERT INTO b VALUES " + ", ".join(f"({n}, {rng.choice(who)}, {rng.randrange(40)}, 'wish {n}')" for n in range(600)))
        self.db.ask("INSERT INTO e VALUES " + ", ".join(f"({n}, {rng.randrange(40)}, 'k{n % 3}')" for n in range(60)))
        self.users("mira", "ben", "nina")
        self.db.ask("GRANT ALL ON b TO mira, ben, nina; GRANT SELECT ON e TO mira; CREATE POLICY own ON b USING (customer = current_user)")
        self.mira = self.enter("mira")

    def test_every_query_obeys(self):
        """Whatever the plan is, the answer is the one that the owner gets with the rule written out."""
        rule = "{0}.customer = 'mira'"
        tables = (("b", rule.format("b")), ("b AS q", rule.format("q")), ("e JOIN b ON e.x = b.x", rule.format("b")),
                  ("e JOIN b ON e.id = b.id", rule.format("b")), ("b JOIN e ON b.id = e.id", rule.format("b")),
                  ("b JOIN b AS c ON b.x = c.x", rule.format("b") + " AND " + rule.format("c")), ("b, e", rule.format("b")))
        tests = ("{t}.x < 10", "{t}.id = 77", "{t}.id < 300 OR {t}.x = 3", "{t}.wish LIKE '%7%'", "NOT {t}.x > 5", "{t}.customer = 'ben'",
                 "{t}.customer IS NULL", "true OR {t}.customer = 'ben'")
        for round in range(3):
            for source, hidden in tables:
                t = "q" if "q" in source else "b"
                for test in tests:
                    test = test.format(t=t)
                    for what in (f"{t}.id, {t}.customer", "count(*)", f"min({t}.id), sum({t}.x)"):
                        end = f" ORDER BY {t}.id, {t}.x" if "customer" in what else ""
                        mine = self.mira.rows(f"SELECT {what} FROM {source} WHERE {test}{end}")
                        real = self.db.rows(f"SELECT {what} FROM {source} WHERE {hidden} AND ({test}){end}")
                        self.assertEqual(mine, real, f"{source} {test}")
            # a left join keeps the rows of the other table
            mine = self.mira.rows("SELECT e.id, b.id FROM e LEFT JOIN b ON b.id = e.id AND b.x > 3 ORDER BY e.id")
            real = self.db.rows("SELECT e.id, b.id FROM e LEFT JOIN b ON b.id = e.id AND b.x > 3 AND b.customer = 'mira' ORDER BY e.id")
            self.assertEqual(mine, real)
            self.db.ask(["ANALYZE", "CREATE INDEX ON b (x); CREATE INDEX ON b (customer)", "VACUUM"][round])

    def test_changes(self):
        before = self.db.rows("SELECT * FROM b WHERE customer IS NULL OR customer <> 'mira' ORDER BY id")
        mine = int(self.mira.rows("SELECT count(*) FROM b")[0][0])
        self.assertEqual(self.mira.ask("UPDATE b SET x = 99")[0].tag, f"UPDATE {mine}")
        self.assertEqual(self.mira.ask("DELETE FROM b WHERE id < 300 OR customer = 'ben'")[0].tag.split()[0], "DELETE")
        for sql in ("INSERT INTO b VALUES (900, 'ben', 1, 'x')", "INSERT INTO b VALUES (900, NULL, 1, 'x')", "UPDATE b SET customer = 'ben'",
                    "INSERT INTO b SELECT 900, 'ben', 1, 'x'"):
            self.fails("42501", self.mira, sql)
        self.mira.ask("INSERT INTO b VALUES (901, 'mira', 1, 'x')")
        self.assertEqual(self.db.rows("SELECT * FROM b WHERE customer IS NULL OR customer <> 'mira' ORDER BY id"), before)
        self.assertEqual(len(self.mira.rows("SELECT id FROM b FOR UPDATE")), int(self.mira.rows("SELECT count(*) FROM b")[0][0]))

    def test_errors_do_not_tell(self):
        """A condition of the user must never see a row that is hidden."""
        self.mira.ask("DELETE FROM b")
        for test in ("wish::integer = 1", "1 / (x - x) = 1", "wish::integer = 1 AND customer = 'ben'", "customer = 'ben' OR wish::integer = 1"):
            self.assertEqual(self.mira.rows(f"SELECT id FROM b WHERE {test}"), [], test)
            self.assertEqual(self.mira.rows(f"SELECT e.id FROM e JOIN b ON e.id = b.id AND {test.replace('x', 'b.x')}"), [], test)
            self.assertEqual(self.mira.ask(f"DELETE FROM b WHERE {test}")[0].tag, "DELETE 0")
        plan = str(self.mira.rows("EXPLAIN ANALYZE SELECT id FROM b WHERE id = 5"))
        self.assertNotIn("ben", plan)

    def test_several_rules(self):
        self.db.ask("CREATE POLICY small ON b TO nina USING (x < 3 AND customer IS NOT NULL)")
        nina = self.enter("nina")
        self.assertEqual(nina.rows("SELECT id FROM b ORDER BY id"), self.db.rows("SELECT id FROM b WHERE x < 3 AND customer IS NOT NULL ORDER BY id"))
        self.fails("42710", self.db, "CREATE POLICY small ON b USING (true)")
        self.fails("42703", self.db, "CREATE POLICY other ON b USING (nope = 1)")
        self.fails("42804", self.db, "CREATE POLICY other ON b USING (x)")
        self.db.ask("DROP POLICY own ON b")
        self.assertEqual(self.mira.rows("SELECT id FROM b"), [], "there are rules, but none for mira")
        self.server.kill()
        self.server = self.start(*self.options)
        self.assertEqual(self.enter("mira").rows("SELECT id FROM b"), [])
        self.db = self.enter(OWNER)
        self.db.ask("DROP POLICY small ON b")
        self.assertEqual(len(self.enter("mira").rows("SELECT id FROM b")), 600)
        self.db.ask("CREATE POLICY own ON b USING (false); DROP TABLE b; CREATE TABLE b (id integer); GRANT SELECT ON b TO mira; INSERT INTO b VALUES (1)")
        self.assertEqual(self.enter("mira").rows("SELECT id FROM b"), [["1"]])


class Search(Guard):
    def setUp(self):
        super().setUp()
        rng = self.rng = random.Random(61)
        self.points, self.who = {}, {}
        middles = [[rng.gauss(0, 1) for _ in range(12)] for _ in range(20)]
        for n in range(1500):
            self.points[n] = [round(x + rng.gauss(0, 0.4), 3) for x in middles[n % 20]]
            self.who[n] = "ben" if n % 3 == 0 else "mira" if n % 20 in (4, 5) else "eve"     # all of mira's are in two corners
        self.db.ask("CREATE TABLE v (id integer PRIMARY KEY, customer text, words text, place vector(12))")
        self.db.ask("INSERT INTO v VALUES " + ", ".join(f"({n}, '{self.who[n]}', 'w{n % 7} w{n % 11}', '{p}')" for n, p in self.points.items()))
        self.db.ask("CREATE INDEX graph ON v USING hnsw (place vector_l2_ops); CREATE INDEX ON v USING bm25 (words); ANALYZE")
        self.users("mira", "ben")
        self.db.ask("GRANT SELECT ON v TO mira, ben; CREATE POLICY own ON v USING (customer = current_user)")

    def test_the_nearest_permitted_ones(self):
        for name in ("ben", "mira"):
            user, good = self.enter(name), 0
            for _ in range(25):
                goal = [round(x + self.rng.gauss(0, 0.4), 3) for x in self.points[self.rng.randrange(1500)]]
                found = [int(n) for n, in user.rows(f"SELECT id FROM v ORDER BY place <-> '{goal}' LIMIT 8")]
                self.assertEqual(len(found), 8)
                self.assertEqual({self.who[n] for n in found}, {name})
                best = sorted((n for n in self.points if self.who[n] == name), key=lambda n: math.dist(self.points[n], goal))[:8]
                good += len(set(best) & set(found))
            self.assertGreater(good / 200, 0.95, name)
        plan = str(self.enter("ben").rows(f"EXPLAIN SELECT id FROM v ORDER BY place <-> '{self.points[1]}' LIMIT 8"))
        self.assertIn("graph", plan)

    def test_other_rankings(self):
        ben = self.enter("ben")
        for order in ("words <@> 'w3 w5'", f"rrf(place <-> '{self.points[3]}', words <@> 'w3 w5')"):
            found = ben.rows(f"SELECT customer FROM v ORDER BY {order} LIMIT 30")
            self.assertEqual(found, [["ben"]] * 30)

    def test_time_runs_out_in_the_graph(self):
        self.db.ask("ALTER USER ben SET statement_timeout = 1")
        ben = self.enter("ben")
        self.fails("57014", ben, f"SELECT id FROM v WHERE words LIKE '%nothing%' ORDER BY place <-> '{self.points[1]}' LIMIT 200")


if __name__ == "__main__":
    unittest.main()
