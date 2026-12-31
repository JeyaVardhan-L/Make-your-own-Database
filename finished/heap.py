"""A heap: records in a file, in no particular order."""
from errors import DatabaseError
from pages import BIGGEST


class Heap:
    def __init__(self, file):
        self.file = file
        self.spare = []            # pages where a vacuum has made room

    def insert(self, record):
        """Store a record. Gives its place: a page and a slot."""
        if len(record) > BIGGEST:
            raise DatabaseError("54000", "this row does not fit into a page")
        while self.spare:
            slot = self.try_page(self.spare[0], record)
            if slot is not None:
                return self.spare[0], slot
            self.spare.pop(0)      # this one is full again
        last = self.file.count - 1
        slot = self.try_page(last, record) if last >= 0 else None
        if slot is None:
            last = self.file.add()
            slot = self.try_page(last, record)
        return last, slot

    def try_page(self, n, record):
        with self.file.change(n) as page:
            return page.insert(record)

    def clear(self, n, slots):
        """Empty some slots of a page, and join the free space."""
        with self.file.change(n) as page:
            for slot in slots:
                page.delete(slot)
            page.compact()

    def read(self, place):
        page, slot = place
        return self.file.read(page).read(slot)

    def delete(self, place):
        page, slot = place
        with self.file.change(page) as page:
            page.delete(slot)

    def scan(self):
        """Every record with its place, page after page."""
        for n in range(self.file.count):
            records = self.file.read(n).records()
            for slot, record in enumerate(records):
                if record is not None:
                    yield (n, slot), record

    def overwrite(self, place, start):
        """Replace the first bytes of a record."""
        n, slot = place
        with self.file.change(n) as page:
            at, _ = page.slot(slot)
            page.data[at:at + len(start)] = start
