# 2. Rows in pages

Cut the file into blocks of equal size, so that one change touches one small part of the disk.

Nightowl's orders are in one long text file. Yesterday a buyer asked for a different seat. To change that one line, the script read the whole file and wrote the whole file again. With a few hundred orders nobody notices. With a few million it takes minutes, and every order is at risk while it happens.

The trouble is that lines have different lengths. If a new line is longer than the old one, everything after it has to move.

## Blocks of the same size

Databases cut their files into *pages*. A page is a block of 8192 bytes, or 8 KB. Page 0 starts at byte 0, page 1 at byte 8192, page 2 at byte 16384. To find any page you multiply. To change a row, you read one page, change it in memory and write that page back. Nothing else moves.

Rows inside a page still have different lengths. So a page needs a clever inner order:

[Figure: A page fills up](https://jeyavardhan-l.github.io/Make-your-own-Database/pages.html#page) Add rows of different lengths and watch the two ends grow towards each other. Then delete one from the middle.

Records are packed from the end of the page towards the front. At the front there is a list of *slots*. Each slot says where one record starts and how long it is. The free space is in the middle, and the page is full when the two ends meet.

Why this detour through slots? Because a record can now move inside its page without anybody noticing. Its slot number stays the same. The pair *(page number, slot number)* is the row's address, and in later chapters many things will remember such addresses. This guide calls it a *place*. PostgreSQL calls it a `ctid`.

This layout is called a *slotted page*, and nearly every database uses some form of it.

## Step 1: a page

A page starts with a short header of 20 bytes. Two of its numbers do the work: `low` is where the slots end, and `high` is where the records begin.

```python new pages.py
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
```

`field` saves a lot of typing. After `low = field("H", 8)`, reading `page.low` takes two bytes from position 8 and turns them into a number. Setting it writes those bytes. `H` is a number of 2 bytes, `I` has 4 and `Q` has 8.

The header has room for things you do not need yet. If the layout changed in chapter 10, you would have to go back and change everything that depends on it.

## Step 2: put a record in, take one out

```python inside pages.py Page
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
```

`delete` is cheap, because it only empties the slot. That leaves a gap where the record was. When a new record does not fit any more, `compact` closes all the gaps at once. The records move, and their slot numbers do not.

> **Trap.** Never close the gap in the slot list itself. If slot 3 disappeared and slot 4 became slot 3, every address that points to slot 4 would now lead to the wrong row.

## Step 3: a file of pages

```python add pages.py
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
```

`read` and `change` look like more than you need. They mark the difference between looking at a page and changing it. In the next chapter, a class with the same three methods `read`, `change` and `add` will keep pages in memory. In chapter 10, `change` will also write a diary. The code that uses them stays as it is.

## Step 4: a heap

A table needs to store rows without caring where. A file used like that is called a *heap*, because rows lie in it in no particular order.

```python new heap.py
"""A heap: records in a file, in no particular order."""
from errors import DatabaseError
from pages import BIGGEST


class Heap:
    def __init__(self, file):
        self.file = file

    def insert(self, record):
        """Store a record. Gives its place: a page and a slot."""
        if len(record) > BIGGEST:
            raise DatabaseError("54000", "this row does not fit into a page")
        if self.file.count:
            last = self.file.count - 1
            with self.file.change(last) as page:
                slot = page.insert(record)
            if slot is not None:
                return last, slot
        new = self.file.add()
        with self.file.change(new) as page:
            return new, page.insert(record)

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
```

New rows go into the last page. If there is no room, the file grows by one page. Space that is freed in older pages stays unused for now. Chapter 12 takes care of that.

## Step 5: a row as bytes

A heap stores bytes, and a row has values: a number, a text, a date. How do you turn one into the other so that you can get it back?

[Figure: One row, byte by byte](https://jeyavardhan-l.github.io/Make-your-own-Database/pages.html#row) Change the values and see which bytes they become. Switch a value to NULL and watch where it goes.

The table knows the type of every column, so the bytes need no labels. A row starts with 8 bytes in which every column has one bit, and the bit says whether its value is missing. Then come the numbers, which always take the same space. A text can have any length, so only its length stands here, as a number. The texts themselves follow at the end, one after the other.

```python add values.py
BIGINT = Type("bigint", 20, 8)
DOUBLE = Type("double precision", 701, 8)
BOOLEAN = Type("boolean", 16, 1)
DATE = Type("date", 1082, 4)
TEXT = Type("text", 25, -1)

CODES = {"integer": "i", "bigint": "q", "double precision": "d",
         "boolean": "?", "date": "i"}      # anything else: a length


class Layout:
    """How the rows of one table become bytes, and rows again."""

    def __init__(self, types):
        codes = [CODES.get(type_.name, "I") for type_ in types]
        self.fixed = struct.Struct("!Q" + "".join(codes))
        self.long = [i for i, type_ in enumerate(types) if type_.size < 0]
        self.dates = [i for i, type_ in enumerate(types) if type_ == DATE]

    def encode(self, row):
        missing, values, texts = 0, list(row), []
        for i in self.dates:
            if row[i] is not None:
                values[i] = row[i].toordinal()     # days since the year 1
        for i in self.long:
            if row[i] is not None:
                texts.append(row[i].encode())
                values[i] = len(texts[-1])
        for i, value in enumerate(row):
            if value is None:
                missing |= 1 << i
                values[i] = 0
        return self.fixed.pack(missing, *values) + b"".join(texts)

    def decode(self, data):
        missing, *row = self.fixed.unpack_from(data)
        at = self.fixed.size
        for i in self.long:
            end = at + row[i]
            row[i], at = data[at:end].decode(), end
        for i in self.dates:
            row[i] = date.fromordinal(row[i] or 1)
        if missing:
            for i in range(len(row)):
                if missing >> i & 1:
                    row[i] = None
        return tuple(row)
```

```python imports values.py
import struct
from datetime import date
```

`missing |= 1 << i` sets bit number `i`, and `missing >> i & 1` reads it back. With 64 bits, a table can have at most 64 columns.

A `Struct` reads all the numbers of a row in one go. This function will run for every row that your database ever looks at, so it is one of the few places where speed is worth some thought.

## See it work

`psql` cannot reach any of this yet, because your server does not know what a table is. That comes in chapter 4. So try the parts by hand. Save this as `try.py` in `workspace` and run it with `python try.py`:

```python try
import os
from datetime import date

from heap import Heap
from pages import PageFile
from values import DATE, INTEGER, TEXT, Layout

if os.path.exists("try.db"):
    os.remove("try.db")
layout = Layout([INTEGER, TEXT, DATE])
file = PageFile("try.db")
heap = Heap(file)
places = [heap.insert(layout.encode((n, "row " * (n % 9), None)))
          for n in range(1000)]
heap.delete(places[500])
order = heap.insert(layout.encode((1, "Ana", date(2027, 5, 14))))
file.close()

heap = Heap(PageFile("try.db"))    # open it again, from the disk
assert layout.decode(heap.read(order)) == (1, "Ana", date(2027, 5, 14))
assert heap.read(places[500]) is None
assert layout.decode(heap.read(places[501]))[0] == 501
assert len(list(heap.scan())) == 1000
```

It prints nothing if all is well. The file `try.db` is a whole number of pages long. Look at its size: it can be divided by 8192.

Now the checker. In this chapter and the next it loads your files directly, so the names of the classes and functions have to match.

```
python check.py 2
```

## Common traps

> **A record without a slot of its own.** If you remember a row by its byte position, the first `compact` breaks every address. Always go through the slot.

> **Counting characters.** `len("Zoë")` is 3, and its UTF-8 form has 4 bytes. Write the length after you have turned the text into bytes.

> **Forgetting the slot in the sum.** A new record needs its own length and 4 more bytes for the slot. `room` takes care of that. A page that is only a few bytes short is the case that finds this mistake.

## How PostgreSQL does it

- **The same page.** PostgreSQL uses 8 KB pages with slots in front and rows at the back too. It calls the slots *line pointers*.
- **More about each row.** Every row has a header of at least 23 bytes in PostgreSQL. You will add a smaller one in chapter 9.
- **Missing values.** In PostgreSQL a missing value takes no space besides its bit. Yours still has an empty number field, which makes reading faster and simpler.
- **Padding.** PostgreSQL lines numbers up at positions that can be divided by 4 or 8, because processors like that. It costs a few empty bytes here and there. You pack everything tightly.
- **Long values.** A row must fit into a page in your database. PostgreSQL moves long values into a second table and compresses them. It calls this TOAST.
- **Finding room.** PostgreSQL keeps a small map of the free space in every page. You only look at the last page, until chapter 12.

## Say it out loud

**In:** Why does a database page have a slot list, when each row could simply be found by its byte position?

**Out:** Indexes and other parts remember the addresses of rows. If an address were a byte position, moving a row inside its page would break all of them. With slots, the address is the page and the slot number. The page can push its rows together whenever it needs space, and it only has to update the slots.

## Test yourself

<details><summary>At which byte of the file does page 5 start?</summary>

At byte 40960, which is 5 times 8192. Pages are counted from 0.
</details>

<details><summary>You delete a row. Does the file get smaller?</summary>

No. The slot is empty, and the space can be used again by another row in the same page. The file keeps its size.
</details>

<details><summary>A price is NULL. Why not simply store 0?</summary>

Because 0 is a price too. The number field does contain a 0, but the bit at the start of the row says that it means nothing.
</details>

<details><summary>What happens to the slot numbers when a page is compacted?</summary>

Nothing. The records move and the slots are told where they are now. That is the reason for having slots.
</details>
