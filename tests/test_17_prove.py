"""Chapter 17: measuring, one trip to the disk for many commits, and the whole way once more."""
import os
import random
import re
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from talk import Client, ServerError
from tests.disk import Disk
from tests.harness import ROOT, Lesson, Parts, server_command


class Numbers(Parts):
    def test_percentile_and_recall(self):
        bench = self.load("bench")
        times = [9, 1, 3, 2, 8, 7, 4, 6, 5, 1000]
        self.assertEqual(bench.percentile(times, 0.5), 5)
        self.assertEqual(bench.percentile(times, 0.9), 9)
        self.assertEqual(bench.percentile(times, 0.99), 1000)
        self.assertEqual(bench.percentile([4], 0.01), 4)
        points = [(float(n), 0.0) for n in range(10)]
        self.assertEqual(bench.recall([0, 1, 2, 3], (0.0, 0.0), points), 1)
        self.assertEqual(bench.recall([0, 1, 2, 9], (0.0, 0.0), points), 0.75)
        self.assertEqual(bench.recall([1], (1.5, 0.0), points), 1)       # two are equally near
        self.assertEqual(bench.recall([2], (1.5, 0.0), points), 1)


class Bench(Lesson):
    def test_it_runs(self):
        program = Path(server_command()[-1]).with_name("bench.py")
        done = subprocess.run([sys.executable, str(program), "--port", str(self.server.port), "--rows", "600", "--rounds", "1"],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        found = dict(re.findall(r"^(.*?)  +\d.* recall (\d\.\d+)$", done.stdout, re.M))
        self.assertEqual(float(found["search, no index"]), 1, done.stdout)
        self.assertGreater(float(found["search, ef_search = 160"]), 0.95, done.stdout)
        self.assertRegex(done.stdout, r"INSERT, 8 at a time .* \d+ per second")


class Together(Parts):
    """Many commits, one trip to the disk."""

    def setUp(self):
        super().setUp()
        self.db = self.load("database").Database(str(self.folder / "data"), 64)
        self.run_sql(self.db.session(), "CREATE TABLE t (id integer PRIMARY KEY, x integer); INSERT INTO t SELECT n, 0 FROM generate_series(1, 40) AS n")

    @staticmethod
    def run_sql(session, sql):
        return [list(result.rows) for result in session.run(sql)][-1]

    def slow(self, seconds, calls=None):
        """A disk that needs some time for each fsync."""
        real = os.fsync

        def fsync(number):
            if calls is not None:
                calls.append(number)
            real(number)
            time.sleep(seconds)
        return mock.patch("os.fsync", fsync)

    def crowd(self, count, work):
        problems = []

        def one(me):
            try:
                work(me)
            except BaseException as problem:
                problems.append(problem)
        threads = [threading.Thread(target=one, args=(me,)) for me in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(problems, [])

    def test_they_share_the_trip(self):
        calls = []

        def work(me):
            session = self.db.session()
            for n in range(15):
                self.run_sql(session, f"INSERT INTO t VALUES ({me * 100 + n + 1000}, {me})")
        with self.slow(0.01, calls):
            self.crowd(8, work)
        self.assertLess(len(calls), 60, "120 commits should need far fewer trips")
        self.assertEqual(self.run_sql(self.db.session(), "SELECT count(*) FROM t WHERE id >= 1000"), [(120,)])

    def test_nobody_sees_it_too_early(self):
        """While a commit is on its way to the disk, it does not count yet. Readers need not wait."""
        writer, reader = self.db.session(), self.db.session()
        with self.slow(0.4):
            thread = threading.Thread(target=self.run_sql, args=(writer, "UPDATE t SET x = 1 WHERE id = 1"))
            thread.start()
            time.sleep(0.15)
            start = time.perf_counter()
            self.assertEqual(self.run_sql(reader, "SELECT x FROM t WHERE id = 1"), [(0,)])
            self.assertLess(time.perf_counter() - start, 0.15, "a reader waited for the disk")
            thread.join()
        self.assertEqual(self.run_sql(reader, "SELECT x FROM t WHERE id = 1"), [(1,)])

    def test_the_next_one_waits_for_the_row(self):
        with self.slow(0.01):
            def work(me):
                session = self.db.session()
                for _ in range(10):
                    self.run_sql(session, "UPDATE t SET x = x + 1 WHERE id = 7")
            self.crowd(6, work)
        self.assertEqual(self.run_sql(self.db.session(), "SELECT x FROM t WHERE id = 7"), [(60,)])

    def test_a_new_log_begins_during_the_trip(self):
        real = os.fsync

        def fsync(number):
            if threading.current_thread() is thread:
                time.sleep(0.3)        # the old file has to stay open until we are there
            real(number)
        thread = threading.Thread(target=self.run_sql, args=(self.db.session(), "UPDATE t SET x = 5 WHERE id = 3"))
        with mock.patch("os.fsync", fsync):
            thread.start()
            time.sleep(0.1)
            with self.db.lock:
                self.db.pool.checkpoint()
            thread.join()
        self.run_sql(self.db.session(), "UPDATE t SET x = 6 WHERE id = 4")
        self.db.close()
        db = self.load("database").Database(str(self.folder / "data"), 64)
        self.assertEqual(self.run_sql(db.session(), "SELECT x FROM t WHERE id = 3 OR id = 4 ORDER BY id"), [(5,), (6,)])
        db.close()

    def test_serializable_does_not_forget_who_is_on_the_way(self):
        """Kim commits. While the disk works, Lee begins, reads the old state and signs off, too."""
        kim, lee, other = (self.db.session() for _ in range(3))
        begin = "BEGIN ISOLATION LEVEL SERIALIZABLE; SELECT count(*) FROM t WHERE x = 0"
        self.run_sql(kim, begin)
        self.run_sql(kim, "UPDATE t SET x = 1 WHERE id = 1")
        with self.slow(0.6):
            thread = threading.Thread(target=self.run_sql, args=(kim, "COMMIT"))
            thread.start()
            time.sleep(0.15)
            self.run_sql(other, "SELECT 1")        # it ends, and cleans up
            self.assertEqual(self.run_sql(lee, begin), [(40,)], "Kim's commit does not count yet")
            self.run_sql(lee, "UPDATE t SET x = 1 WHERE id = 2")
            thread.join()
            with self.assertRaises(Exception) as caught:
                self.run_sql(lee, "COMMIT")
        self.assertEqual(getattr(caught.exception, "code", None), "40001", caught.exception)


class PowerCut(Parts):
    """The simulated disk of chapter 10, with six sessions at once."""

    def test_an_answer_is_a_promise(self):
        for seed in range(4):
            with self.subTest(seed=seed):
                self.one_run(random.Random(seed), self.folder / str(seed))

    def one_run(self, rng, folder):
        database, run = self.load("database"), Together.run_sql
        done, begun = set(), set()
        disk = Disk(folder, rng, note=lambda: (set(done), set(begun)))
        with disk:
            db = database.Database(str(folder), 16)
            run(db.session(), "CREATE TABLE t (id integer PRIMARY KEY, note text)")
            disk.wanted, settled = 8, os.fsync

            def slow(number):          # what arrives during the trip is not on the disk
                settled(number)
                time.sleep(0.002)

            def work(me):
                session, dice = db.session(), random.Random(me)
                for n in range(25):
                    number = me * 100 + n
                    begun.add(number)
                    run(session, f"INSERT INTO t VALUES ({number}, '{'owl' * dice.randrange(1, 400)}')")
                    done.add(number)
                    if dice.random() < 0.1:
                        with db.lock, disk.lock:
                            disk.photo()
            with mock.patch("os.fsync", slow):
                Together.crowd(self, 6, work)
                db.close()
        self.assertTrue(disk.photos)
        for place, (confirmed, begun) in disk.photos:
            db = database.Database(str(place), 16)
            there = {n for n, in run(db.session(), "SELECT id FROM t")}
            self.assertLessEqual(confirmed, there, "a confirmed order is missing")
            self.assertLessEqual(there, begun)
            for n in list(there)[:20]:
                self.assertEqual(run(db.session(), f"SELECT id FROM t WHERE id = {n}"), [(n,)])
            db.close()


class TheWholeWay(Lesson):
    """An empty folder, a shop, a crash, and a search by words and meaning."""

    def test_from_nothing_to_a_hybrid_search(self):
        db = self.client(timeout=60)
        db.ask("CREATE TABLE events (id integer PRIMARY KEY, name text, kind text, city text, day date, price integer, about text, meaning vector(64))")
        db.ask((ROOT / "shop" / "events.sql").read_text(encoding="utf-8"))
        db.ask("UPDATE events SET meaning = embed(name || '. ' || about)")
        db.ask("CREATE INDEX ON events USING hnsw (meaning vector_cosine_ops); CREATE INDEX ON events USING bm25 (name, about)")
        db.ask("CREATE TABLE orders (id integer PRIMARY KEY, event_id integer, buyer text)")
        search = ("SELECT name FROM events ORDER BY rrf(meaning <=> embed('a quiet evening with a saxophone'), "
                  "(name, about) <@> 'a quiet evening with a saxophone') LIMIT 5")
        before = db.rows(search)
        self.assertEqual(before[0], ["Ida Solheim Quartet"])
        confirmed, wrong = set(), []

        def sell(me):
            client = Client(self.server.port, timeout=10)
            try:
                for n in range(100000):
                    client.ask(f"INSERT INTO orders VALUES ({n * 5 + me}, 1, 'Ana')")
                    confirmed.add(n * 5 + me)
            except ServerError as problem:
                wrong.append(f"{problem.code} {problem}")
            except OSError:
                client.close()
        sellers = [threading.Thread(target=sell, args=(me,)) for me in range(5)]
        for thread in sellers:
            thread.start()
        time.sleep(0.8)
        self.server.kill()             # somebody pulls the plug
        for thread in sellers:
            thread.join()
        self.assertEqual(wrong, [], "the server gave errors before it was killed")
        db = self.client(self.start(), timeout=60)
        there = {int(n) for n, in db.rows("SELECT id FROM orders")}
        self.assertTrue(confirmed)
        self.assertLessEqual(confirmed, there, "a confirmed order is missing")
        self.assertLessEqual(len(there - confirmed), 5)
        self.assertEqual(db.rows(search), before)


if __name__ == "__main__":
    unittest.main()
