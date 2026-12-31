"""Chapter 4: SQL, expressions and tables, through a real connection."""
from tests.harness import Lesson


class Sql(Lesson):
    def value(self, expression):
        return self.db.rows(f"SELECT {expression}")[0][0]

    def setUp(self):
        super().setUp()
        self.db = self.client()

    def test_arithmetic(self):
        for expression, expected in {
                "1 + 2 * 3": "7", "(1 + 2) * 3": "9", "10 - 4 - 3": "3", "-7 / 2": "-3", "7 / -2": "-3",
                "-7 % 3": "-1", "7.0 / 2": "3.5", "2 - -3": "5", "- (4 + 1)": "-5", "1 + 2.5": "3.5",
                "2147483647::bigint + 1": "2147483648", "abs(-4)": "4", "2.0 * 3": "6"}.items():
            with self.subTest(expression):
                self.assertEqual(self.value(expression), expected)

    def test_text_and_dates(self):
        for expression, expected in {
                "'Don''t'": "Don't", "upper('owl') || '!'": "OWL!", "length('Zo\u00eb')": "3", "'a' || 1": "a1",
                "'2027-05-14'::date + 20": "2027-06-03", "'2027-05-14'::date - '2027-05-01'": "13",
                "'12'::integer + 1": "13", "'x' LIKE '_'": "t", "'Nightowl' LIKE 'N%t_w%'": "t",
                "'50%' LIKE '5.%'": "f", "coalesce(NULL, 'b', 'c')": "b"}.items():
            with self.subTest(expression):
                self.assertEqual(self.value(expression), expected)

    def test_three_answers(self):
        for expression, expected in {
                "NULL = NULL": None, "NULL IS NULL": "t", "1 IS NOT NULL": "t", "false AND NULL::boolean": "f",
                "true AND NULL::boolean": None, "true OR NULL::boolean": "t", "false OR NULL::boolean": None,
                "NOT NULL::boolean": None, "1 IN (2, NULL)": None, "1 IN (1, NULL)": "t", "1 NOT IN (2, 3)": "t",
                "3 BETWEEN 1 AND 5": "t", "3 NOT BETWEEN 1 AND 5": "f", "1 + NULL": None}.items():
            with self.subTest(expression):
                self.assertEqual(self.value(expression), expected)

    def test_strength_of_operators(self):
        for expression, expected in {
                "true OR false AND false": "t", "NOT true OR true": "t", "NOT 1 = 2": "t",
                "1 + 1 = 2 AND 2 * 2 = 4": "t", "'1' || '2' = '12'": "t"}.items():
            with self.subTest(expression):
                self.assertEqual(self.value(expression), expected)

    def test_tables(self):
        db = self.db
        self.assertEqual(db.ask("CREATE TABLE orders (id integer, buyer text NOT NULL, price integer, paid boolean, day date)")[0].tag, "CREATE TABLE")
        answer, = db.ask("INSERT INTO orders VALUES (1, 'Ana', 4500, true, '2027-05-14'), (2, 'Bo', 3200, false, '2027-05-14')")
        self.assertEqual(answer.tag, "INSERT 0 2")
        db.ask("INSERT INTO Orders (buyer, id) VALUES ('Cy', 3)")
        answer, = db.ask("SELECT * FROM orders")
        self.assertEqual(answer.names, ["id", "buyer", "price", "paid", "day"])
        self.assertEqual(answer.types, [23, 25, 23, 16, 1082])
        self.assertEqual(answer.tag, "SELECT 3")
        self.assertEqual(answer.rows, [["1", "Ana", "4500", "t", "2027-05-14"], ["2", "Bo", "3200", "f", "2027-05-14"],
                                       ["3", "Cy", None, None, None]])
        answer, = db.ask("SELECT id * 10 AS ten, lower(buyer), price euros, id::text, 1 FROM orders WHERE price > 4000")
        self.assertEqual((answer.names, answer.rows), (["ten", "lower", "euros", "id", "?column?"], [["10", "ana", "4500", "1", "1"]]))
        self.assertEqual(len(db.rows("SELECT id FROM orders WHERE price < 4000 OR price >= 4000")), 2)
        db.ask("DROP TABLE orders")
        self.fails("42P01", db, "SELECT * FROM orders")
        db.ask("CREATE TABLE orders (n integer)")
        self.assertEqual(db.rows("SELECT * FROM orders"), [])

    def test_errors_have_the_codes_of_postgres(self):
        db = self.db
        db.ask("CREATE TABLE t (a integer NOT NULL, b text)")
        for sql, code in {
                "SELECT 1 +": "42601", "SELECT 'open": "42601", "SELECT 1 1": "42601", "SELEC 1": "42601",
                "SELECT c FROM t": "42703", "INSERT INTO t (c) VALUES (1)": "42703", "SELECT 1 / 0": "22012",
                "SELECT nothing(1)": "42883", "SELECT 1 = 'x'": "22P02", "SELECT '2027-02-30'::date": "22P02|22008",
                "SELECT a FROM t WHERE a": "42804", "SELECT a = b FROM t": "42883", "INSERT INTO t (b) VALUES ('x')": "23502",
                "SELECT 2147483647 + 1": "22003", "INSERT INTO t VALUES (3000000000)": "22003",
                "CREATE TABLE t (a integer)": "42P07", "CREATE TABLE u (a color)": "42704", "SELECT true + 1": "42883",
                "CREATE TABLE u (a integer, a text)": "42701", "DROP TABLE u": "42P01", "SELECT true::date": "42846",
                "INSERT INTO t VALUES (1, 'a', 2)": "42601"}.items():
            with self.subTest(sql):
                self.fails(code.split("|")[0], db, sql)
        self.assertEqual(db.rows("SELECT * FROM t"), [])

    def test_everything_is_still_there_after_a_restart(self):
        db = self.db
        db.ask("CREATE TABLE a (n integer, t text); CREATE TABLE b (x boolean NOT NULL); DROP TABLE a; CREATE TABLE a (t text)")
        values = ", ".join(f"('{'owl ' * (i % 40)}{i}')" for i in range(1500))
        db.ask(f"INSERT INTO a VALUES {values}")
        before = db.rows("SELECT * FROM a")
        db.ask("CREATE TABLE done (n integer)")
        self.stop_nicely()
        db = self.client(self.start())
        self.assertEqual(db.rows("SELECT * FROM a"), before)
        self.assertEqual(db.rows("SELECT * FROM b"), [])
        self.fails("23502", db, "INSERT INTO b VALUES (NULL)")
        self.assertEqual(db.ask("CREATE TABLE c (n integer)")[0].tag, "CREATE TABLE")

    def test_many_clients_at_once(self):
        """Twenty clients insert into one table at the same time. No row may get lost."""
        from concurrent.futures import ThreadPoolExecutor
        self.db.ask("CREATE TABLE seats (who integer, n integer)")

        def work(who):
            client = self.client()
            for n in range(15):
                client.ask(f"INSERT INTO seats VALUES ({who}, {n})")

        with ThreadPoolExecutor(20) as pool:
            list(pool.map(work, range(20)))
        rows = self.db.rows("SELECT who, n FROM seats")
        self.assertEqual(sorted((int(a), int(b)) for a, b in rows), [(a, b) for a in range(20) for b in range(15)])
