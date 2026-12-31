# 10. Someone pulls the plug

Write every change down before you make it, so that no crash can take back what you promised.

The shop's server stands under a desk. On Sunday somebody vacuums around it and pulls out the plug. When the server is back, eleven orders are missing. Eleven people have paid and have a confirmation in their mailbox.

You can repeat this accident. Start your server, make an order, and stop the server with force instead of Ctrl+C. The order is gone. All changes were in the buffer pool, which is memory, and a page reaches its file only when the pool needs the room or when the server stops politely.

## Why not simply save the pages?

You could write every changed page to its file at each `COMMIT`. This has two problems.

It is slow. One order changes a page of the table, a page of each index and the page with the transaction's status. They are in different files, and the disk has to finish all of them before you may answer.

And it is not safe. If the power fails between the second page and the third, the table has the order and the index does not. Now the database gives different answers depending on which way it looks.

## Write it down first

Imagine a cashier with a notebook. Before touching anything, the cashier writes one line: "order 4711: seat 12, table page 3, index page 9". The shelves can be tidied up later. After an accident, someone goes through the notebook from the last ticked line and does everything again.

This notebook is the *log*. The method is called *write-ahead logging*. It has two rules:

1. **Before a page goes to its file, the log with its change must be on the disk.**
2. **Before a `COMMIT` is answered, the log up to this point must be on the disk.**

The log is a single file, and it only grows at the end. So a commit waits for one short write instead of many scattered ones.

[Figure: Pull the plug](https://jeyavardhan-l.github.io/Make-your-own-Database/log.html#plug) Go through a sale step by step, and pull the plug wherever you like.

## Step 1: really on the disk

When a program writes to a file, the operating system says "done" long before it is. It keeps the data in its own memory and writes it out some time later. `os.fsync` waits until the disk says that it has the data.

This takes time. On my laptop it is about a millisecond, which is an eternity compared with writing to memory. A database that is much faster than its disk per commit is probably cutting a corner here.

```python new log.py
"""The log: every change is written here before it reaches its file."""
import os
import struct
import traceback
import zlib

from pages import SIZE

HEAD = struct.Struct("!II")        # length of a record, and its checksum


def force(file):
    """Come back when the disk has everything."""
    file.flush()
    os.fsync(file.fileno())


def force_folder(folder):
    """The same for the names of new files. Windows has no such call."""
    if os.name == "posix":
        handle = os.open(folder, os.O_RDONLY)
        os.fsync(handle)
        os.close(handle)


class Log:
    """Positions count all bytes that were ever written to the log."""

    def __init__(self, folder):
        self.folder, self.file = folder, None
        names = sorted(name for name in os.listdir(folder)
                       if name.endswith(".log"))
        self.start = int(names[-1][:-4]) if names else 1
        self.end = self.flushed = self.start

    def path(self):
        return os.path.join(self.folder, f"{self.start:020}.log")

    def append(self, body):
        self.file.write(HEAD.pack(len(body), zlib.crc32(body)) + body)
        self.end += HEAD.size + len(body)

    def flush(self):
        if self.flushed < self.end:
            try:
                force(self.file)
            except OSError:            # nobody knows what is on the disk
                traceback.print_exc()
                os._exit(1)
            self.flushed = self.end

    def records(self):
        """What the file says, up to its end or the first damage."""
        if not os.path.exists(self.path()):
            return
        with open(self.path(), "rb") as file:
            while len(head := file.read(HEAD.size)) == HEAD.size:
                size, checksum = HEAD.unpack(head)
                body = file.read(size)
                if not size or len(body) < size or (
                        zlib.crc32(body) != checksum):
                    return
                self.end += HEAD.size + size
                self.flushed = self.end
                yield body

    def restart(self):
        """Go on in a new file. The old one is not needed any more."""
        if self.file:
            self.file.close()
        self.start = self.end
        self.file = open(self.path(), "wb")
        force(self.file)
        force_folder(self.folder)
        for name in os.listdir(self.folder):
            path = os.path.join(self.folder, name)
            if name.endswith(".log") and path != self.path():
                os.remove(path)
```

The last record may be damaged, because the power failed while it was being written. That is why every record has a *checksum*, a number calculated from all its bytes. If it does not fit, the record was never finished, and nobody was told that its transaction had committed. So the reader stops there and ignores the rest.

## Step 2: what goes into a record

A record describes changed pages. For each page, it holds the parts that are different now. The page is cut into 128 blocks of 64 bytes, and only the blocks that changed are written.

```python add log.py
BLOCK = 64                         # compare pages in pieces of this size
PART = struct.Struct("!BIB")       # length of the name, page, blocks


def describe(name, n, before, after):
    """The difference between two versions of a page, as bytes."""
    after = bytes(after)
    blocks = [bytes([at // BLOCK]) + after[at:at + BLOCK]
              for at in range(0, SIZE, BLOCK)
              if after[at:at + BLOCK] != before[at:at + BLOCK]]
    return b"".join([PART.pack(len(name), n, len(blocks)), name.encode(),
                     *blocks])


def changes(body):
    """The opposite: file, page, position and new bytes of each block."""
    at = 0
    while at < len(body):
        size, n, count = PART.unpack_from(body, at)
        start = at + PART.size + size
        name = body[at + PART.size:start].decode()
        at = start + count * (BLOCK + 1)
        for i in range(start, at, BLOCK + 1):
            yield name, n, body[i] * BLOCK, body[i + 1:i + 1 + BLOCK]
```

There is one more thing that can go wrong. Your pages have 8 KB, but a disk writes in smaller pieces. If the power fails in the middle, the file has a page that is partly new and partly old. Such a *torn page* never existed in memory.

[Figure: Half a page](https://jeyavardhan-l.github.io/Make-your-own-Database/log.html#torn) See what a power cut can leave on the disk, and how the log repairs it.

The log repairs this too, because of rule 1. Every block that could be new on the disk is also in the log, with all its bytes. So it does not matter which blocks arrived. After the repetition, all of them are new.

## Step 3: the pool keeps the rules

A single change of the database often touches several pages. When a B+tree page splits, three pages change. If only two of them reached the log, the tree would be broken after a crash. So the pool collects all pages that belong together and writes them as one record. A record counts completely or not at all, thanks to its checksum.

We call this a *step*. Between two steps, everything in memory fits together. So the pool may write a record there, but it does not have to. It waits until enough pages have changed or somebody commits.

```python replace pool.py Pool.__init__
    def __init__(self, folder, size=1024):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.size = folder, size
        self.files = {}            # name -> File
        self.frames = {}           # (name, page number) -> Frame
        self.clock = deque()       # the same keys, in a circle
        self.hits = self.misses = 0
        self.changed = {}          # not in the log yet: frame, old bytes
        self.depth = 0             # how many steps we are inside of
        self.log = Log(folder)
        self.recover()
```

```python inside pool.py Pool
    @contextmanager
    def step(self):
        """These changes reach the log together or not at all."""
        self.depth += 1
        try:
            yield
        except DatabaseError:      # found before anything was changed
            raise
        except BaseException:      # half a step: memory is wrong now
            traceback.print_exc()
            os._exit(1)            # and the log is right
        finally:
            self.depth -= 1
            if self.depth == 0 and len(self.changed) > self.size // 4:
                self.write_record()

    def write_record(self):
        """Put everything that changed since the last record into one."""
        if not self.changed:
            return
        parts = []
        for (name, n), (frame, before) in self.changed.items():
            frame.page.version = self.log.end
            frame.pins -= 1
            parts.append(describe(name, n, before, frame.page.data))
        self.changed.clear()
        self.log.append(b"".join(parts))
        if self.log.end - self.log.start > max(2 * self.size, 64) * SIZE:
            self.checkpoint()

    def save(self):
        """After this, nothing that was changed so far can get lost."""
        self.write_record()
        self.log.flush()
```

```python imports pool.py
import traceback

from log import Log, changes, describe
from pages import SIZE
```

What if something unexpected happens in the middle of a step, such as a mistake in our own code? Then the pages in memory do not fit together any more, and nobody knows how to repair them. The safest thing is to stop at once. The log contains only complete steps, so a restart puts everything right. PostgreSQL does the same and calls it a *panic*.

A changed page is pinned until it is in the log. That is half of rule 1. The other half is that the log must be on the disk before the page is. Every page has kept 8 bytes free for this since chapter 2: `version` is the position of the page's latest record in the log.

```python replace pool.py Pool.write_back
    def write_back(self, frame):
        if frame.dirty:
            if frame.page.version >= self.log.flushed:
                self.log.flush()       # rule 1: the log goes first
            frame.file.disk.save(frame.number, frame.page)
            frame.dirty = False
```

```python replace pool.py File.change
    @contextmanager
    def change(self, n):
        pool, frame = self.pool, self.pool.fetch(self, n)
        if (self.name, n) not in pool.changed:
            pool.changed[self.name, n] = frame, bytes(frame.page.data)
            frame.pins += 1
        frame.dirty = True
        with pool.step():
            yield frame.page
```

```python replace pool.py File.add
    def add(self):
        n, self.count = self.count, self.count + 1
        self.pool.put(self, n, Page())
        with self.change(n):
            pass                   # so that the log knows about it
        return n
```

Every change is a step, and steps can be nested. Only the end of the outermost one counts. Look at `split` in `btree.py`: it opens three pages in a single `with`, so all three reach the log together. You do not have to change anything there.

And inserting a row? It changes the table and every index. If the power fails in between, the row is in the table and not in the index. But then its transaction has not committed, so nobody will ever see this row. The versions from chapter 9 save us work here.

## Step 4: commit

This is rule 2, and it takes one new line. The status byte of the transaction is a change of a page like any other. When the log with this change is on the disk, the transaction has committed. Not a moment earlier.

```python replace transactions.py Transactions.commit
    def commit(self, transaction):
        if transaction.number:
            n, at = divmod(transaction.number, ROOM)
            with self.file.change(n) as page:
                page.data[START + at] = 1
        self.file.pool.save()      # rule 2: only now is it a promise
        self.end(transaction)
```

If the transaction only read something, there is usually nothing to save, and `save` returns at once.

## Step 5: start again after a crash

When the server starts, it reads the log and does everything again, from the first record to the last. It does not ask whether a change had already reached its file. Doing it twice does no harm, because each record says what the bytes are *afterwards*.

```python inside pool.py Pool
    def recover(self):
        """Do everything again that the log says."""
        count = 0
        for count, body in enumerate(self.log.records(), 1):
            for name, n, at, data in changes(body):
                file = self.open(name)
                file.count = max(file.count, n + 1)
                frame = self.fetch(file, n)
                frame.page.data[at:at + len(data)] = data
                frame.dirty = True
        if count:
            print(f"Repeated {count} records from the log", flush=True)
        self.checkpoint()

    def checkpoint(self):
        """Bring all files up to date. Then the log can begin anew."""
        self.flush()
        for file in self.files.values():
            file.disk.sync()
        self.log.restart()
```

```python replace pool.py Pool.flush
    def flush(self):
        """Write every changed page to its file."""
        self.write_record()
        for frame in list(self.frames.values()):
            self.write_back(frame)
```

```python inside pages.py PageFile
    def sync(self):
        """Come back when the disk has everything."""
        os.fsync(self.disk.fileno())
```

What about changes of transactions that had not committed? They are repeated as well, and then they lie in the tables as versions whose maker never committed. Nobody sees them. There is no "undo".

`checkpoint` is the tidy-up. Without it, the log would grow forever, and a restart would have to repeat the whole history of the shop. A *checkpoint* writes all changed pages to their files, waits for the disk, and starts a new log. `write_record` does it when the log is twice as large as the pool.

The order of the steps in `restart` matters. The new log file is created first and the old one deleted afterwards. If the power fails in between, there are two, and the newest counts.

## Step 6: files that come and go

A dropped table loses its file. But the log has to say so first. Otherwise a crash could bring back the table without its file.

```python replace pool.py Pool.drop
    def drop(self, name):
        """Forget a file and delete it."""
        self.save()
        for key in [key for key in self.frames if key[0] == name]:
            del self.frames[key]
        self.clock = deque(key for key in self.clock if key[0] != name)
        self.files.pop(name).disk.close()
        os.remove(os.path.join(self.folder, name))
```

```python replace pool.py Pool.close
    def close(self):
        """Save everything and let go of the files."""
        self.checkpoint()
        for file in self.files.values():
            file.disk.close()
        self.log.file.close()
        self.files.clear()
        self.frames.clear()
        self.clock.clear()
```

A table and its indexes should appear and disappear together:

```python replace database.py Database.make_table
    def make_table(self, table, fields, keys):
        with self.pool.step():
            self.catalog.create_table(table, fields)
            for name, columns in keys.items():
                self.catalog.add_index(self.catalog.new_index(
                    name, table, columns, unique=True))
```

```python replace catalog.py Catalog.drop_table
    def drop_table(self, name):
        table = self.table(name)
        with self.pool.step():
            self.forget_stats(table)
            for part in [table, *table.indexes]:
                self.forget(part.number)
        del self.tables[name]
        for part in [table, *table.indexes]:
            self.pool.drop(f"{part.number}.db")
```

```python inside catalog.py Catalog
    def clean_up(self):
        """Delete files whose table or index is not in the catalog."""
        for name in os.listdir(self.pool.folder):
            number, dot, ending = name.partition(".")
            if ending == "db" and number.isdigit() and (
                    int(number) not in self.places):
                self.pool.open(name)
                self.pool.drop(name)
```

```python imports catalog.py
import os
```

`clean_up` is for a crash in the middle of `CREATE INDEX` or `DROP TABLE`. Then there can be a file that the catalog does not know.

```python replace database.py Database.__init__
    def __init__(self, folder, pages=1024):
        self.pool = Pool(folder, pages)
        check_format(folder)
        self.catalog = Catalog(self.pool)
        self.catalog.clean_up()
        self.transactions = Transactions(self.pool)
        self.lock = threading.RLock()
        self.transaction = None    # until there is something to do
```

```python replace database.py Database.close
    def close(self):
        self.lock.acquire()        # for good: nobody may work after this
        self.pool.close()
```

## See it work

The guide has a small program that pulls the plug for you. It starts your server and sells tickets as fast as it can. After a random time it kills the server, starts it again, and counts.

```
python crash.py
```

```text
Round 1: killed after 1.29 s. 363 orders confirmed, 363 in the table, 363 seats sold. Good.
Round 2: killed after 1.28 s. 619 orders confirmed, 619 in the table, 619 seats sold. Good.
Round 3: killed after 0.95 s. 782 orders confirmed, 782 in the table, 782 seats sold. Good.
```

This is one run on my laptop, and your numbers will differ.

Every line of a killed server is a real `kill`, without a warning. "Confirmed" are the orders whose `COMMIT` was answered. Sometimes there is one more order in the table than was confirmed. The commit had reached the disk, and the answer had not reached the client.

Now try it without rule 2. Take the line with `save()` out of `Transactions.commit`, run `crash.py` again, and watch orders disappear. Then put the line back.

```
python check.py 10
```

A killed program is not a power cut. When only the program dies, the operating system survives and still writes everything it was given, even without `fsync`. So the tests of this chapter also *simulate* a power cut. They watch every write of your database, and at a random moment they build a folder as the disk might have it: everything before the last `fsync`, and only some pieces of what came later. Your database has to start from this folder. I have not pulled the plug of a real computer.

## Common traps

> **Believing the word "written".** `file.write` hands the data to Python, and `file.flush` hands it to the operating system. Only `os.fsync` waits for the disk. A test that kills the program does not notice the difference.

> **Trying again after a failed fsync.** If `fsync` reports an error, the operating system may have thrown the data away. A second call can succeed although the data is gone. PostgreSQL learned this in 2018, and since then it stops the server in this case. So does yours, in `Log.flush`. The restart finds out what is really there.

> **The Mac exception.** On macOS, `fsync` does not make the disk empty its own memory. It needs a special call, `F_FULLFSYNC`. If you run this on a Mac, a power cut can still cost you the last moments.

## How PostgreSQL does it

- **Smaller records.** PostgreSQL logs "insert this row into this page". You compare pages and log the blocks that differ. That is simpler and works for every kind of page, and it costs more time and space.
- **Whole pages.** "Insert this row" cannot repair a torn page, because it needs an intact page to work on. So PostgreSQL logs the whole page when it changes for the first time after a checkpoint.
- **Many commits, one wait.** While one transaction waits for the disk, others go on working, and those that commit in the meantime share the next `fsync`. This is called *group commit*. In your database, everybody waits for everybody.
- **A gentle checkpoint.** PostgreSQL spreads the writing of pages over minutes. Yours does it all at once, and everybody waits for that time.
- **More uses.** Because the log contains every change, it can be sent to a second server, which then has the same data. It can also bring a backup to any point in time. Yours throws the old log away.

## Say it out loud

**In:** Why is it faster to write a log and then the data than to write only the data?

**Out:** A commit has to wait until its changes are safe on the disk. The changed pages are scattered over several files, and each of them is 8 KB, even if only a few bytes are new. The log is one file, written from front to back, and holds only what changed. So the commit waits for one small write. The pages follow later, and if ten transactions changed the same page, it is written only once.

## Test yourself

<details><summary>The server crashes. The log has the change of a page, and its file does not. What happens?</summary>

At the start, the change is repeated from the log. This is the normal case.
</details>

<details><summary>Can it be the other way round, so that the file has a change and the log does not?</summary>

No. Rule 1 prevents it. Before a page is written to its file, the log is flushed. Otherwise the change of a transaction could be in one page and missing in another, and nobody would know.
</details>

<details><summary>A transaction inserted 1,000 rows and did not commit. Some of its pages are already in their files. Must the restart remove the rows?</summary>

No. Their maker never committed, so no snapshot shows them. They take up space until they are cleaned away in chapter 12.
</details>
