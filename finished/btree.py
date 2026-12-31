"""A B+tree: a sorted set of byte strings, spread over pages."""
import struct
from bisect import bisect_left, bisect_right

from errors import DatabaseError
from pages import SIZE, SLOT

LEAF, INNER = 1, 2                 # the two kinds of pages
CHILD = struct.Struct("!I")        # in an inner page: a page number first
BIGGEST_ENTRY = SIZE // 4


class BTree:
    """Page 0 is always the root. Leaves are linked from left to right."""

    def __init__(self, file):
        self.file = file
        if not file.count:
            with file.change(file.add()) as page:
                page.kind = LEAF

    def child(self, page, entry):
        """Which entry of an inner page leads to this one?"""
        return bisect_right(range(len(page)), entry,
                            key=lambda i: page.read(i)[CHILD.size:]) - 1

    def leaf(self, entry):
        """The number of the leaf where this entry belongs."""
        n = 0
        while (page := self.file.read(n)).kind == INNER:
            n, = CHILD.unpack_from(page.read(self.child(page, entry)))
        return n

    def scan(self, low=b"", high=None):
        """All entries from `low` up to, but not including, `high`."""
        n = self.leaf(low)
        while True:
            page = self.file.read(n)
            entries, n = page.records(), page.next
            for entry in entries[bisect_left(entries, low):]:
                if high is not None and entry >= high:
                    return
                yield entry
            if not n:
                return

    def insert(self, entry):
        if len(entry) > BIGGEST_ENTRY:
            raise DatabaseError("54000", "this value is too long for an index")
        if self.full(0, entry):
            self.grow()
        n = 0
        while (page := self.file.read(n)).kind == INNER:
            i = self.child(page, entry)
            below, = CHILD.unpack_from(page.read(i))
            if self.full(below, entry):
                self.split(n, i, below)    # and look at this page again
            else:
                n = below
        with self.file.change(n) as page:
            page.insert_at(bisect_left(range(len(page)), entry,
                                       key=page.read), entry)

    def full(self, n, entry):
        page = self.file.read(n)
        need = len(entry) if page.kind == LEAF else BIGGEST_ENTRY + CHILD.size
        return page.room() < need

    def split(self, parent, i, n):
        """Move the upper half of page n to a new page on its right."""
        new = self.file.add()
        with (self.file.change(parent) as above, self.file.change(n) as left,
              self.file.change(new) as right):
            records = left.records()
            middle = len(records) // 2
            if left.next == 0 and left.kind == LEAF:
                middle = len(records) * 9 // 10    # see below
            left.refill(records[:middle])
            right.refill(records[middle:])
            right.kind = left.kind
            if left.kind == LEAF:
                left.next, right.next = new, left.next
                first = records[middle]
            else:
                first = records[middle][CHILD.size:]
            above.insert_at(i + 1, CHILD.pack(new) + first)

    def grow(self):
        """Move the root's content one level down. The root stays page 0."""
        new = self.file.add()
        with self.file.change(0) as root, self.file.change(new) as page:
            page.refill(root.records())
            page.kind = root.kind
            root.refill([CHILD.pack(new)])
            root.kind = INNER

    def remove(self, entries):
        """Take entries out. A page can become empty, but it stays."""
        for n in {self.leaf(entry) for entry in entries}:
            with self.file.change(n) as page:
                page.refill([entry for entry in page.records()
                             if entry not in entries])
