"""Chapter 2: pages, a heap and rows as bytes. Loads the reader's modules directly."""
import random
from datetime import date

from tests.harness import Parts


class Pages(Parts):
    def test_a_page_against_a_simple_model(self):
        """Thousands of random steps, compared with a plain dictionary."""
        pages = self.load("pages")
        rng = random.Random(2)
        for _ in range(8):
            page, model = pages.Page(), {}
            for _ in range(700):
                if model and rng.random() < 0.4:
                    slot = rng.choice(list(model))
                    page.delete(slot)
                    del model[slot]
                else:
                    record = rng.randbytes(rng.choice([1, 20, 200, 900]))
                    free = pages.SIZE - pages.START - sum(map(len, model.values())) - 4 * len(page)
                    slot = page.insert(record)
                    if slot is None:
                        self.assertGreater(len(record) + 4, free, "it would have fitted")
                    else:
                        self.assertNotIn(slot, model, "this slot was taken")
                        model[slot] = record
                page = pages.Page(page.data)
                self.assertEqual({i: page.read(i) for i in range(len(page)) if page.read(i) is not None}, model)

    def test_the_biggest_record_fits_exactly(self):
        pages = self.load("pages")
        self.assertEqual(pages.Page().insert(b"x" * pages.BIGGEST), 0)
        self.assertIsNone(pages.Page().insert(b"x" * (pages.BIGGEST + 1)))

    def test_a_slot_that_does_not_exist(self):
        page = self.load("pages").Page()
        page.insert(b"one")
        self.assertIsNone(page.read(1))
        self.assertIsNone(page.read(-1))

    def test_a_heap_survives_a_restart(self):
        pages, heap = self.load("pages"), self.load("heap")
        path = self.folder / "h.db"
        file = pages.PageFile(path)
        h = heap.Heap(file)
        records = {h.insert(bytes([n % 251]) * (n % 700 + 1)): n for n in range(500)}
        self.assertGreater(file.count, 5)
        for place in list(records)[::3]:
            h.delete(place)
            del records[place]
        file.close()
        self.assertEqual(path.stat().st_size, file.count * pages.SIZE)
        file = pages.PageFile(path)
        self.addCleanup(file.close)
        h = heap.Heap(file)
        self.assertEqual({place: record for place, record in h.scan()},
                         {place: bytes([n % 251]) * (n % 700 + 1) for place, n in records.items()})

    def test_a_record_that_is_too_big(self):
        pages, heap = self.load("pages"), self.load("heap")
        file = pages.PageFile(self.folder / "big.db")
        self.addCleanup(file.close)
        with self.assertRaises(self.load("errors").DatabaseError):
            heap.Heap(file).insert(b"x" * 9000)

    def test_rows_come_back_as_they_were(self):
        v = self.load("values")
        types = [v.INTEGER, v.TEXT, v.BIGINT, v.DOUBLE, v.BOOLEAN, v.DATE, v.TEXT, v.INTEGER, v.TEXT]
        rows = [(1, "Zo\u00eb", 2 ** 60, 0.1, True, date(2027, 5, 14), "", -5, "last"),
                (None,) * 9, (None, "x", None, -1e300, False, None, None, 0, None),
                (-2 ** 31, "\0 \n'\"", -2 ** 63, float("inf"), None, date(1, 1, 1), "\U0001f989", 2 ** 31 - 1, "")]
        layout = v.Layout(types)
        for row in rows:
            self.assertEqual(layout.decode(layout.encode(row)), row)
