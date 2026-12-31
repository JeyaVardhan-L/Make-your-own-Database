"""Pages: blocks of 8 KB that hold records of any length."""
import os
import struct
from contextlib import contextmanager

SIZE = 8192
START = 20                         # the header ends here
SLOT = struct.Struct("!HH")        # where a record starts, and its length
BIGGEST = SIZE - START - SLOT.size


def field(code, at):
    """A number at a fixed place in the page, used like an attribute."""
    shape = struct.Struct("!" + code)

    def read(page):
        return shape.unpack_from(page.data, at)[0]

    def write(page, value):
        shape.pack_into(page.data, at, value)

    return property(read, write)


class Page:
    version = field("Q", 0)        # used from chapter 10 on
    low = field("H", 8)            # the slots end here
    high = field("H", 10)          # the records begin here
    next = field("I", 12)          # used from chapter 6 on
    kind = field("H", 16)          # used from chapter 6 on
    holes = field("H", 18)         # how many slots are empty

    def __init__(self, data=None):
        self.data = bytearray(data or SIZE)
        if self.high == 0:         # a fresh page is all zeros
            self.low, self.high = START, SIZE

    def __len__(self):
        """The number of slots."""
        return (self.low - START) // SLOT.size

    def slot(self, i):
        return SLOT.unpack_from(self.data, START + i * SLOT.size)

    def set_slot(self, i, place, size):
        SLOT.pack_into(self.data, START + i * SLOT.size, place, size)

    def read(self, i):
        """The record in slot i, or None if there is none."""
        if not 0 <= i < len(self):
            return None
        place, size = self.slot(i)
        return bytes(self.data[place:place + size]) if place else None

    def records(self):
        """What is in each slot, all at once."""
        slots = struct.unpack_from(f"!{2 * len(self)}H", self.data, START)
        data = bytes(self.data)
        return [data[place:place + size] if place else None
                for place, size in zip(slots[::2], slots[1::2])]

    def room(self):
        """How long the next record may be."""
        return max(self.high - self.low - SLOT.size, 0)

    def insert(self, record):
        """Store a record. Gives its slot, or None if the page is full."""
        if len(record) > self.room():
            self.compact()
            if len(record) > self.room():
                return None
        if self.holes:             # use an empty slot again
            i = next(i for i in range(len(self)) if not self.slot(i)[0])
            self.holes -= 1
        else:
            i = len(self)
            self.low += SLOT.size
        self.high -= len(record)
        self.data[self.high:self.high + len(record)] = record
        self.set_slot(i, self.high, len(record))
        return i

    def delete(self, i):
        """Empty a slot. The bytes stay until the next compact."""
        self.set_slot(i, 0, 0)
        self.holes += 1

    def compact(self):
        """Push the records together, so that the gaps join the middle."""
        records = self.records()
        self.high = SIZE
        for i, record in enumerate(records):
            if record is not None:
                self.high -= len(record)
                self.data[self.high:self.high + len(record)] = record
                self.set_slot(i, self.high, len(record))

    def insert_at(self, i, record):
        """Put a record between two others. Later slots move up by one."""
        start = START + i * SLOT.size
        self.data[start + SLOT.size:self.low + SLOT.size] = \
            self.data[start:self.low]
        self.low += SLOT.size
        self.high -= len(record)
        self.data[self.high:self.high + len(record)] = record
        self.set_slot(i, self.high, len(record))

    def refill(self, records):
        """Throw everything out and store these records in order."""
        self.low, self.high, self.holes = START, SIZE, 0
        for i, record in enumerate(records):
            self.insert_at(i, record)


class PageFile:
    """A file made of pages. Page n starts at byte n * SIZE."""

    def __init__(self, path):
        if not os.path.exists(path):
            open(path, "xb").close()
        self.disk = open(path, "r+b", buffering=0)
        self.count = os.path.getsize(path) // SIZE

    def load(self, n):
        self.disk.seek(n * SIZE)
        return Page(self.disk.read(SIZE).ljust(SIZE, b"\0"))

    def save(self, n, page):
        self.disk.seek(n * SIZE)
        self.disk.write(page.data)

    def read(self, n):
        """A page to look at. Do not change it."""
        return self.load(n)

    @contextmanager
    def change(self, n):
        """with file.change(3) as page: ... and it is saved afterwards."""
        page = self.load(n)
        yield page
        self.save(n, page)

    def add(self):
        """A new page at the end. Gives its number."""
        self.save(self.count, Page())
        self.count += 1
        return self.count - 1

    def close(self):
        self.disk.close()

    def sync(self):
        """Come back when the disk has everything."""
        os.fsync(self.disk.fileno())
