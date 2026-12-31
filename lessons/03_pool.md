# 3. More data than memory

Keep the pages that are needed now in memory, and let the others wait on the disk.

The heap works, and it is slow. Every look at a row reads a page from the disk, even if the same page was read a moment ago. The owner opens the list of tonight's orders forty times a day, and forty times the same pages come from the disk.

You could load the whole file into memory at the start. That works until the orders of five years need more memory than the laptop has.

## A shelf next to the desk

Think of an archive with thousands of folders and a small shelf beside your desk. When you need a folder, look at the shelf first. If it is there, you save the walk. If it is not, fetch it and put it on the shelf. When the shelf is full, take one folder back to make room.

The shelf is the *buffer pool*. It has a fixed number of places, called *frames*, and each holds one page. Everything in your database will read and change pages through it.

[Figure: A pool with four frames](https://jeyavardhan-l.github.io/Make-your-own-Database/pool.html#clock) Ask for pages and see which ones have to leave. Change a page too, and watch what happens before it goes.

Three questions come up:

1. **Which page leaves?** The best choice would be the one that is not needed for the longest time. Nobody knows the future, so guess: a page that was not used lately is probably not needed soon.
2. **What if the page was changed?** Then the copy on the disk is out of date. Such a page is called *dirty*. It must be written to the disk before it leaves.
3. **What if somebody is working on it right now?** Then it must stay. While a page is being changed it is *pinned*, and a pinned page cannot leave.

## Guess cheaply

You could note the exact time of every use and throw out the oldest. That costs time at every single access. The trick most databases use is rougher and almost free: each frame gets a mark when it is used.

To find a victim, go round the frames like the hand of a clock. If a frame has a mark, take the mark away and move on. That is its second chance. If it has no mark, nobody used it since the hand last came by. That page leaves.

[Figure: How big should the shelf be?](https://jeyavardhan-l.github.io/Make-your-own-Database/pool.html#hits) Change the size of the pool and see how often a page is already there. Compare a busy evening with a report that reads everything.

## Step 1: frames

```python new pool.py
"""The buffer pool: a fixed number of pages, kept in memory."""
import os
from collections import deque
from contextlib import contextmanager

from errors import DatabaseError
from pages import Page, PageFile


class Frame:
    """One page in memory, and what we know about it."""

    def __init__(self, file, number, page):
        self.file, self.number, self.page = file, number, page
        self.dirty = False         # changed since it was read
        self.pins = 0              # how many are working on it
        self.recent = True         # used since the hand came by


class Pool:
    def __init__(self, folder, size=1024):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.size = folder, size
        self.files = {}            # name -> File
        self.frames = {}           # (name, page number) -> Frame
        self.clock = deque()       # the same keys, in a circle
        self.hits = self.misses = 0

    def fetch(self, file, number):
        """The frame with this page. Reads the page if it is not here."""
        frame = self.frames.get((file.name, number))
        if frame:
            self.hits += 1
            frame.recent = True
            return frame
        self.misses += 1
        return self.put(file, number, file.disk.load(number))

    def put(self, file, number, page):
        self.make_room()
        frame = Frame(file, number, page)
        self.frames[file.name, number] = frame
        self.clock.append((file.name, number))
        return frame
```

A dictionary finds a page by its file and its number. `deque` is a list from which you can take the first item quickly. Used in a circle, it is the clock: the hand is always at the front.

## Step 2: make room

```python inside pool.py Pool
    def make_room(self):
        """Let one page go, if the pool is full."""
        for _ in range(2 * len(self.clock) + 1):
            if len(self.frames) < self.size:
                return
            key = self.clock.popleft()
            frame = self.frames[key]
            if frame.pins or frame.recent:
                frame.recent = False       # a second chance
                self.clock.append(key)
            else:
                self.write_back(frame)
                del self.frames[key]
        raise DatabaseError("53000", "every page in the pool is in use")

    def write_back(self, frame):
        if frame.dirty:
            frame.file.disk.save(frame.number, frame.page)
            frame.dirty = False

    def flush(self):
        """Write every changed page to its file."""
        for frame in list(self.frames.values()):
            self.write_back(frame)
```

Two rounds are always enough. The first round takes away all the marks, and the second one finds a page without a mark. If there is still none, all of them are pinned.

## Step 3: files that go through the pool

A `File` has the same three methods as the `PageFile` from chapter 2. That is why the heap does not have to change.

```python add pool.py
class File:
    """Pages of one file, seen through the pool."""

    def __init__(self, pool, name):
        self.pool, self.name = pool, name
        self.disk = PageFile(os.path.join(pool.folder, name))
        self.count = self.disk.count

    def read(self, n):
        """A page to look at now. Do not change it and do not keep it."""
        return self.pool.fetch(self, n).page

    @contextmanager
    def change(self, n):
        frame = self.pool.fetch(self, n)
        frame.pins += 1
        try:
            yield frame.page
            frame.dirty = True
        finally:
            frame.pins -= 1

    def add(self):
        n, self.count = self.count, self.count + 1
        self.pool.put(self, n, Page()).dirty = True
        return n
```

`finally` runs even if something goes wrong inside the `with` block. Otherwise one error would leave a pin behind, and that page could never leave again.

A new page is not written at once. It is born dirty, and the pool writes it when it has to. So `count` may be ahead of the real size of the file.

```python inside pool.py Pool
    def open(self, name):
        if name not in self.files:
            self.files[name] = File(self, name)
        return self.files[name]

    def close(self):
        """Save everything and let go of the files."""
        self.flush()
        for file in self.files.values():
            file.disk.close()
        self.files.clear()
        self.frames.clear()
        self.clock.clear()
```

## See it work

This stores 20,000 rows in a pool of 50 pages, although the file needs many more. Save it as `try.py` and run it:

```python try
import tempfile

from heap import Heap
from pool import Pool
from values import INTEGER, TEXT, Layout

layout = Layout([INTEGER, TEXT])
with tempfile.TemporaryDirectory() as folder:
    pool = Pool(folder, size=50)
    heap = Heap(pool.open("orders.db"))
    for n in range(20_000):
        heap.insert(layout.encode((n, "some buyer's name")))
    assert heap.file.count > 50
    assert len(pool.frames) == 50

    pool.hits = pool.misses = 0
    for _ in range(100):
        heap.read((3, 0))
    assert (pool.hits, pool.misses) == (99, 1)

    pool.close()                   # and open it again, from the disk
    pool = Pool(folder, size=50)
    heap = Heap(pool.open("orders.db"))
    numbers = [layout.decode(record)[0] for _, record in heap.scan()]
    assert numbers == list(range(20_000))
    pool.close()
```

A hundred looks at the same row cost one trip to the disk.

```
python check.py 3
```

## Common traps

> **Keeping a page for later.** Suppose you hold on to a page from `read`, and the pool lets it go. Somebody else reads it again and changes it, and your copy is out of date without telling you. Take what you need from a page at once, then forget the page.

> **Throwing away a dirty page.** The program goes on without an error, and a change has disappeared. You notice much later, when the page is read again. This is why `write_back` comes before `del`.

> **A pool that never stops looking.** If all frames are pinned, a careless search goes round for ever. Count the steps.

## What if the program is killed now?

Then every dirty page is lost, because it was only in memory. Some pages may already be on the disk and others not, so the file can be half old and half new. That is a serious hole, and it stays open until chapter 10. Until then, stop the server with Ctrl+C.

## How PostgreSQL does it

- **The same clock.** PostgreSQL also goes round with a hand. Its marks are small counters up to 5, so a page that is used often gets several chances.
- **Shared by many processes.** Its pool lies in memory that all processes share, with fine locks around every frame. The setting is called `shared_buffers`.
- **Big reads stay in a corner.** When PostgreSQL reads a very large table from start to end, it uses a small ring of frames for that. Otherwise one report would push out all the pages that everybody else needs. The second figure shows the problem. Your pool has no such protection.
- **Two shelves.** The operating system keeps its own copies of file pages in memory as well. A page that is missing in the pool often comes from there and not from the disk.

## Say it out loud

**In:** What is a dirty page, and why does a buffer pool care?

**Out:** It is a page that was changed in memory and not yet written to the disk. The disk still has the old version. When the pool needs its frame for another page, it can simply drop a clean page, since the disk has the same bytes. A dirty one has to be written first, or the change is lost.

## Test yourself

<details><summary>The pool holds 1000 pages, and a query reads a table of 5000 pages twice. How many hits does the second round get?</summary>

Close to none. By the time the second round starts, the first pages have already been pushed out by the last ones. The pool helps when the same pages are used again soon.
</details>

<details><summary>Why is a page pinned while it is being changed?</summary>

The change may need other pages, and fetching those may force the pool to make room. Without the pin it could throw out the very page you are working on.
</details>

<details><summary>What does the mark on a frame mean?</summary>

That the page was used since the hand last came by. The hand removes the mark. If the page is not used again before the next round, it has to leave.
</details>
