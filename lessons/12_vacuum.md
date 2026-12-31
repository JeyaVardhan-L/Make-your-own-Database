# 12. Old versions pile up

Find the versions that nobody can see any more, take them away, and use their space again.

The shop has four concerts. Their table fits on one page, and it should stay that way, because nobody adds a concert. But the file grows with every ticket. After ten thousand tickets it is hundreds of times larger than on the first day, and the start page of the shop has become slow.

The cause is chapter 9. An `UPDATE` never overwrites a row. It writes a new version and leaves the old one where it is, in case somebody still needs it. So far, nobody ever takes the old ones away.

## Which versions can go?

A version is garbage if **nobody can see it, now or later**. There are two ways to get there:

- The transaction that made it was rolled back.
- The transaction that removed it has committed, and *every* snapshot that is still in use knows this.

The second rule has a catch. If a report began an hour ago and is still open, it works with a snapshot that is an hour old. All versions that have been replaced since then must stay, because this report may ask for them.

So one forgotten report can keep the garbage of the entire shop alive.

[Figure: Room again](https://jeyavardhan-l.github.io/Make-your-own-Database/vacuum.html#garbage) Sell seats, open a report, and see what the vacuum can take away.

## Step 1: the horizon

You could compare each version with every snapshot. There is a shorter way. Find one number, the *horizon*, so that everything below it is settled for everybody: each transaction with a smaller number has ended, and every snapshot in use knows how.

For one snapshot, this is the smallest number that was still running when it was taken. If nobody was running, it is the next number that was free. The horizon is the smallest of these over all snapshots.

```python new vacuum.py
"""Vacuum: takes away the versions that nobody can see any more."""
from pages import SIZE
from table import VERSION

BATCH = 32                         # pages to clean before others get a turn


def horizon(manager):
    """All transactions below this number are settled for everybody."""
    oldest = [min(t.snapshot.running, default=t.snapshot.next)
              for t in manager.active]
    return min([manager.next, *manager.running, *oldest])


def is_garbage(manager, limit, made_by, removed_by):
    if made_by >= limit:
        return False
    return not manager.committed(made_by) or (
        0 < removed_by < limit and manager.committed(removed_by))
```

## Step 2: clean in the right order

A version has an entry in every index. If you emptied the slot in the table first, there would be a moment when an index entry points to an empty slot. Worse, a new row could move into the slot. Then the index entry for order 17 would lead to order 5012.

So the order is fixed: **first the index entries, then the slots.** This also has to hold after a crash. The log of chapter 10 takes care of it, because it repeats all changes in the order in which they were made. The worst that can happen is a version without index entries. Nobody can see it, and the next vacuum takes it away.

[Figure: Index first](https://jeyavardhan-l.github.io/Make-your-own-Database/vacuum.html#order) Clean in the right and in the wrong order, and see where the index leads.

```python add vacuum.py
def clean(table, manager):
    """Clean a table, some pages at a time. Others can work whenever
    this yields."""
    limit, heap = horizon(manager), table.heap
    before, waiting = table.changes, 0
    heap.spare = []
    for first in range(0, heap.file.count, BATCH):
        pages = range(first, min(first + BATCH, heap.file.count))
        slots, rows = {}, []
        for n in pages:
            for slot, record in enumerate(heap.file.read(n).records()):
                if record is None:
                    continue
                made_by, removed_by, *_ = VERSION.unpack_from(record)
                if is_garbage(manager, limit, made_by, removed_by):
                    slots.setdefault(n, []).append(slot)
                    rows.append(table.row((n, slot), record))
                elif removed_by >= limit:
                    waiting += 1       # garbage soon, but not yet
        for index in table.indexes:
            index.remove(rows)
        for n in pages:
            if n in slots:
                heap.clear(n, slots[n])
            if heap.file.read(n).room() > SIZE // 8:
                heap.spare.append(n)
        yield
    table.changes += waiting - before
    table.limit = limit
```

This works on 32 pages at a time. Within such a batch, nobody else gets a turn, so nobody can see an index and a table that do not fit together. Between two batches, everybody else can work.

The index finds the leaves that hold these entries and writes them again without them:

```python inside index.py Index
    def remove(self, rows):
        """Take out the entries of these versions."""
        at = len(self.table.fields)
        self.tree.remove({self.key(row) + PLACE.pack(*row[at])
                          for row in rows})
```

```python inside btree.py BTree
    def remove(self, entries):
        """Take entries out. A page can become empty, but it stays."""
        for n in {self.leaf(entry) for entry in entries}:
            with self.file.change(n) as page:
                page.refill([entry for entry in page.records()
                             if entry not in entries])
```

## Step 3: use the space again

A slot that is empty is of no use as long as new rows only go to the last page. So the heap needs a list of pages that have room. New rows go there first, and only if the list is empty does the file grow.

```python replace heap.py Heap.__init__
    def __init__(self, file):
        self.file = file
        self.spare = []            # pages where a vacuum has made room
```

```python replace heap.py Heap.insert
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
```

The list is only in memory. After a restart it is empty, and the next vacuum makes a new one.

The file itself does not get smaller. The vacuum makes room *inside* the file. For a shop this is right, because the space will be needed again soon.

## Step 4: the command

```python add sql.py
@dataclass
class Vacuum:
    table: str = None              # or all of them
    analyze: bool = False
```

```python inside sql.py Parser
    def parse_vacuum(self):
        analyze = bool(self.accept("analyze"))
        return Vacuum(self.parse_analyze().table, analyze)
```

```python inside database.py Database
    def run_vacuum(self, statement):
        tables = ([self.catalog.table(statement.table)] if statement.table
                  else list(self.catalog.tables.values()))
        for table in tables:
            for _ in clean(table, self.transactions):
                self.transactions.pause()
                if self.catalog.tables.get(table.name) is not table:
                    break          # somebody has dropped it
        if statement.analyze:
            self.run_analyze(statement)
        return Result("VACUUM")
```

A `VACUUM` inside a transaction makes no sense, because the transaction itself would hold the horizon back. So it joins the commands of chapter 9 that must stand alone. But it does not have to wait until nobody is writing:

```python replace database.py ALONE
ALONE = {"createtable": "CREATE TABLE", "createindex": "CREATE INDEX",
         "droptable": "DROP TABLE", "dropindex": "DROP INDEX",
         "vacuum": "VACUUM"}
```

```python replace database.py Database.stand_alone
    def stand_alone(self, name):
        """These commands do not mix with transactions."""
        if self.transaction and self.transaction.block:
            raise DatabaseError("25001", f"{name} cannot run inside a "
                                "transaction block")
        self.finish()
        if name != "VACUUM":
            self.transactions.wait_for_all()
```

Between two batches, the vacuum takes a short break:

```python inside transactions.py Transactions
    def pause(self):
        """Let others work for a moment."""
        self.ended.wait(0.001)
```

`wait` gives the lock away and takes it again after a thousandth of a second. We already use it in chapter 11 to wait for other transactions.

## Step 5: do it without being asked

Nobody will remember to type `VACUUM`. The database has to notice by itself when a table needs it. So each table counts how many versions were added or removed:

```python replace table.py Table.__init__
    def __init__(self, number, name, fields, file):
        self.number, self.name, self.fields = number, name, fields
        self.types = [field.type for field in fields]
        self.layout = Layout(self.types)
        self.heap = Heap(file)
        self.indexes = []
        self.stats = {}            # column name -> summary
        self.stats_numbers = []    # their entries in the catalog
        self.changes = 0           # since the last vacuum
        self.limit = 0             # the horizon of the last vacuum
```

```python replace transactions.py Transactions.end
    def end(self, transaction):
        """Without a commit before it, this is a rollback."""
        for table, _ in transaction.writes:
            table.changes += 1
        transaction.writes = []
        self.running.pop(transaction.number, None)
        self.active.discard(transaction)
        for key in transaction.locks:
            self.locks.pop(key, None)
        transaction.locks.clear()
        self.forget()
        self.ended.notify_all()
```

A table is worth cleaning if a fifth of it has changed. There is one exception: if the horizon has not moved since the last time, the same old report is still open, and another try would find nothing new.

```python add vacuum.py
def worth_it(table, manager):
    rows, _ = table.size()
    return table.changes > 50 + rows / 5 and (
        horizon(manager) > table.limit)
```

The cleaner is a client like any other. It has its own session and sends SQL:

```python inside database.py Database
    def keep_clean(self, nap):
        """Look after the tables, again and again."""
        session = self.session()
        while True:
            time.sleep(nap)
            with self.lock:
                names = [table.name for table in self.catalog.tables.values()
                         if worth_it(table, self.transactions)]
            for name in names:
                name = name.replace('"', '""')
                try:
                    list(session.run(f'VACUUM ANALYZE "{name}"'))
                except DatabaseError:
                    pass           # it was dropped in the meantime
```

```python imports database.py
import time
from vacuum import clean, worth_it
```

It also runs `ANALYZE`, because a table that has changed a lot needs new statistics, too. The program starts it in a thread:

```python new main.py
"""Starts the database: python main.py --port 5433 --dir data"""
import argparse
import signal
import threading

from database import Database
from server import serve


def add_options(parser):
    parser.add_argument("--port", type=int, default=5433)
    parser.add_argument("--dir", default="data",
                        help="the folder that holds the data")
    parser.add_argument("--pages", type=int, default=1024,
                        help="pages of 8 KB to keep in memory")
    parser.add_argument("--nap", type=float, default=10,
                        help="seconds between two rounds of cleaning")


def stop(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_options(parser)
    options = parser.parse_args()
    for name in ("SIGTERM", "SIGBREAK"):       # other ways to say stop
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    database = Database(options.dir, options.pages)
    threading.Thread(target=database.keep_clean, args=[options.nap],
                     daemon=True).start()
    try:
        serve(database, options.port)
    except KeyboardInterrupt:
        pass
    finally:
        database.close()
```

## See it work

Start the server with `python workspace/main.py --nap 3600`, so that the cleaner does not get in your way. The hidden column `ctid` from chapter 9 shows on which page a row is. Look at the last order while you change all orders twice:

```
shop=> CREATE TABLE orders (id integer PRIMARY KEY, paid boolean);
CREATE TABLE
shop=> INSERT INTO orders SELECT n, false FROM generate_series(1, 10000) AS n;
INSERT 0 10000
shop=> SELECT ctid FROM orders WHERE id = 10000;
   ctid
----------
 (47,176)
(1 row)

shop=> UPDATE orders SET paid = true;
UPDATE 10000
shop=> SELECT ctid FROM orders WHERE id = 10000;
   ctid
----------
 (95,144)
(1 row)

shop=> VACUUM;
VACUUM
shop=> UPDATE orders SET paid = false;
UPDATE 10000
shop=> SELECT ctid FROM orders WHERE id = 10000;
   ctid
----------
 (47,176)
(1 row)
```

The first `UPDATE` doubled the file. Then the vacuum emptied the first half, and the second `UPDATE` moved in there. From now on, the file stays at this size.

Now somebody opens a report and goes to lunch:

```
report=> BEGIN ISOLATION LEVEL REPEATABLE READ;
BEGIN
report=*> SELECT count(*) FROM orders WHERE paid;
 count
-------
     0
(1 row)

shop=> UPDATE orders SET paid = true;
UPDATE 10000
shop=> VACUUM;
VACUUM
shop=> UPDATE orders SET paid = false;
UPDATE 10000
shop=> SELECT ctid FROM orders WHERE id = 10000;
   ctid
----------
 (95,144)
(1 row)

report=*> SELECT count(*) FROM orders WHERE paid;
 count
-------
     0
(1 row)

report=*> COMMIT;
COMMIT
```

This time the vacuum could not take away the versions that the report sees. The next `UPDATE` found no room, and the file grew.

```
python check.py 12
```

## Common traps

> **"I have deleted a million rows, and the disk is still full."** The space is free for new rows of the same table, but the file keeps its size. In PostgreSQL, `VACUUM FULL` writes a new, smaller file. Nobody can use the table while it runs.

> **Turning the cleaner off because it costs time.** The work does not go away. It only waits, and meanwhile every query reads through more garbage.

> **Looking for the cause in the wrong place.** If a table grows although the vacuum runs, look for the oldest open transaction. It may never have touched this table.

## How PostgreSQL does it

- **The same order.** PostgreSQL also collects garbage from the table, removes the index entries, and empties the slots last. It reads through each index once for a large batch, while yours searches for each entry.
- **Skipping pages.** A small file next to each table, the *visibility map*, notes which pages have no garbage at all. The vacuum skips them. Yours reads the whole table every time.
- **A map of free space.** PostgreSQL knows roughly how much room every page has, keeps this on disk, and looks for a page that fits. Yours has a simple list, and forgets it at a restart.
- **Smaller files.** If the last pages of a file are empty, PostgreSQL cuts them off. It also uses empty index pages again. Yours does neither. If you always delete the oldest orders and add new ones, your index keeps the empty pages of the old ones.
- **Old transaction numbers.** With 32-bit numbers, a vacuum must also mark very old rows as "visible for everybody", before the numbers start again from the beginning. If this does not happen for too long, PostgreSQL stops accepting new transactions. Your 64-bit numbers do not run out.
- **Statistics from a sample.** `ANALYZE` in PostgreSQL reads a random sample of rows. Yours reads all of them, and all other clients wait during this time. For the small tables of this guide it is fast enough.
- **Short snapshots.** At READ COMMITTED, PostgreSQL lets go of the snapshot after each statement. Yours keeps it until the next one.

## Say it out loud

**In:** A table has a thousand rows, and its file has 40 GB. How can this happen, and what do you do?

**Out:** The rows were updated or deleted many times, and the old versions could not be removed. Usually a transaction has been open for a long time, so the horizon does not move, or the cleaning was off or too slow. First I look for the oldest open transaction and end it. Then a vacuum can make the space usable again. To get the space back on the disk, the table must be written anew, which locks it. So I plan this for a quiet time.

## Test yourself

<details><summary>A transaction was rolled back a second ago. A report that began before it is still open. May the vacuum remove the versions that the transaction made?</summary>

By the first rule yes, because nobody will ever see them. But our horizon is more careful. The report's snapshot is older than the transaction, so its number is not below the horizon, and the versions stay until the report ends.
</details>

<details><summary>What would go wrong if the vacuum emptied the slot first and the server crashed before it removed the index entry?</summary>

The entry would still point to the slot. A new row could move in, and a search for the old value would lead to a row that has nothing to do with it.
</details>

<details><summary>Why does the cleaner not simply run after every UPDATE?</summary>

It reads the whole table. For a single changed row this would be far too much work. If a fifth of the table has changed, the price is shared by many changes.
</details>
