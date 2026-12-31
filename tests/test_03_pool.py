"""Chapter 3: the buffer pool. Loads the reader's modules directly."""
import random

from tests.harness import Parts


class PoolTest(Parts):
    def pool(self, size):
        pool = self.load("pool").Pool(str(self.folder), size=size)
        self.addCleanup(pool.close)
        return pool

    def test_never_more_pages_than_allowed(self):
        pool = self.pool(4)
        file = pool.open("a.db")
        for n in range(20):
            file.add()
            self.assertLessEqual(len(pool.frames), 4)

    def test_changes_survive_being_thrown_out(self):
        """Random changes with a tiny pool, compared with a plain dictionary."""
        pool, rng, model = self.pool(5), random.Random(3), {}
        files = [pool.open("a.db"), pool.open("b.db")]
        for step in range(3000):
            f = rng.randrange(2)
            if files[f].count < 30 and rng.random() < 0.05:
                files[f].add()
            elif files[f].count:
                n = rng.randrange(files[f].count)
                self.assertEqual(files[f].read(n).next, model.get((f, n), 0))
                with files[f].change(n) as page:
                    page.next = model[f, n] = step
        pool.close()
        again = self.pool(50)
        for (f, n), value in model.items():
            self.assertEqual(again.open("ab"[f] + ".db").read(n).next, value)

    def test_a_page_in_use_stays(self):
        pool = self.pool(3)
        file = pool.open("a.db")
        for _ in range(10):
            file.add()
        with file.change(0) as page:
            for n in range(1, 10):
                file.read(n)
            self.assertIs(file.read(0), page, "the page was thrown out while somebody worked on it")
            page.next = 99
        self.assertEqual(file.read(0).next, 99)

    def test_all_pages_in_use_is_an_error_and_not_a_hang(self):
        pool = self.pool(2)
        file = pool.open("a.db")
        for _ in range(3):
            file.add()
        with file.change(0), file.change(1):
            with self.assertRaises(self.load("errors").DatabaseError):
                file.read(2)
        file.read(2)

    def test_an_error_does_not_leave_a_pin_behind(self):
        pool = self.pool(2)
        file = pool.open("a.db")
        for _ in range(4):
            file.add()
        problem = self.load("errors").DatabaseError
        for n in range(4):
            with self.assertRaises(problem):
                with file.change(n):
                    raise problem("XX000", "on purpose")
        for n in range(4):
            file.read(n)

    def test_a_page_used_again_and_again_stays(self):
        pool = self.pool(4)
        file = pool.open("a.db")
        for _ in range(20):
            file.add()
        file.read(0)
        pool.misses = 0
        for n in range(1, 20):
            file.read(0)
            file.read(n)
        self.assertLessEqual(pool.misses, 21, "page 0 was used all the time and should have stayed")
