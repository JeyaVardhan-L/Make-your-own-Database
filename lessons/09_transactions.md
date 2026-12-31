# 9. All or nothing

Group changes into transactions, and give every reader a view that does not move.

Selling a ticket takes two changes. The shop counts the free seats of the concert down by one, and it writes the order.

On Friday the owner ran a report at the wrong moment. It read the seats after the first change and the orders before the second. One seat was gone, and nobody had bought it. A minute later the numbers were fine again, and nobody could explain it.

On Saturday the shop's program stopped between the two changes. This time the numbers did not become fine again.

Both accidents have the same cause. For the shop, the two changes are one thing. The database does not know that.

## One promise for several changes

A *transaction* is a group of changes that counts completely or not at all. You begin it, make your changes, and end it with `COMMIT` or with `ROLLBACK`.

```
BEGIN;
UPDATE concerts SET free = free - 1 WHERE id = 1;
INSERT INTO orders VALUES (4711, 1, 'Ana');
COMMIT;
```

Before the `COMMIT`, nobody else sees any of it. After the `COMMIT`, everybody sees all of it. After a `ROLLBACK`, it never happened.

How do you hide a half-finished change from a report? You could make the report wait until the change is finished. But then a long report would also stop all sales, because nothing may change while it reads.

There is a better way: **never overwrite a row**. An update writes a new version of the row and leaves the old one where it is. The report goes on reading the old version, and nobody waits. This is called *multiversion concurrency control*, or MVCC.

[Figure: The shop and the report](https://jeyavardhan-l.github.io/Make-your-own-Database/transactions.html#views) Sell a seat on the left and read on the right. Watch which version the report gets.

## Step 1: a number for every transaction

Every transaction that changes something gets a number, counting up from 1. A small file remembers how each of them ended. It has one byte per transaction: 1 for committed, and 0 for everything else.

```python new transactions.py
"""Transactions: changes that count together or not at all."""
from errors import DatabaseError
from pages import SIZE, START

ROOM = SIZE - START                # transactions per page of the file


class Transactions:
    """Who is still at work, and who has committed."""

    def __init__(self, pool):
        self.file = pool.open("transactions.db")
        self.next = max(self.file.count * ROOM, 1)
        self.running = {}          # number -> Transaction

    def new_number(self, transaction):
        number, self.next = self.next, self.next + 1
        if number // ROOM == self.file.count:
            self.file.add()
        self.running[number] = transaction
        return number

    def committed(self, number):
        page, at = divmod(number, ROOM)
        return self.file.read(page).data[START + at] == 1

    def commit(self, transaction):
        if transaction.number:
            n, at = divmod(transaction.number, ROOM)
            with self.file.change(n) as page:
                page.data[START + at] = 1
        self.end(transaction)

    def end(self, transaction):
        """Without a commit before it, this is a rollback."""
        self.running.pop(transaction.number, None)

    def counts(self, number, me):
        """Does this transaction's work count? Mine does."""
        if number == 0:
            return False           # nobody
        if number == me.number:
            return True
        if number in self.running:
            raise DatabaseError("55P03", "another transaction is changing "
                                "this row")
        return self.committed(number)
```

Look at how small `commit` is. A transaction may have changed a million rows, and committing it sets a single byte. From this moment on, all its changes count. A rollback is even less work. The byte is 0 already, so there is nothing to do.

This also takes care of a program that stops halfway. Its byte stays 0 forever.

After a restart, the numbers go on with the first one on a new page of the file. Some numbers are lost that way. Nobody will miss them.

## Step 2: a snapshot

Every version of a row will carry two numbers: who made it, and who removed it. Which versions may a report see? Those that existed at the moment when it began. So at this moment it takes a *snapshot*, which is a note of the next free number and of all transactions that are still running.

A transaction counts for the snapshot if it had committed by then. That means:

- its number is lower than the next free number in the note,
- it was not running at the time,
- and it has committed.

A version is visible if its maker counts and its remover does not.

[Figure: Visible or not?](https://jeyavardhan-l.github.io/Make-your-own-Database/transactions.html#visible) Decide how the two transactions ended, and see what follows for the version.

```python add transactions.py
class Snapshot:
    """What had been committed at one moment."""

    def __init__(self, transaction):
        self.transaction = transaction
        self.manager = transaction.manager
        self.next = self.manager.next
        self.running = frozenset(self.manager.running)
        self.known = {0: False}    # the answers so far

    def sees(self, number):
        """Does the work of this transaction count here?"""
        if number not in self.known:
            self.known[number] = number == self.transaction.number or (
                number < self.next and number not in self.running
                and self.manager.committed(number))
        return self.known[number]

    def shows(self, made_by, removed_by):
        """Is a version with these two numbers visible?"""
        return self.sees(made_by) and not self.sees(removed_by)
```

A transaction always sees its own changes, although it has not committed yet. That is the first test in `sees`.

Now the transaction itself:

```python add transactions.py
class Transaction:
    """What one client does between BEGIN and COMMIT."""

    def __init__(self, manager):
        self.manager = manager
        self.number = 0            # until the first change
        self.block = False         # started with BEGIN
        self.failed = False
        self.level = "read committed"
        self.snapshot = None

    def look(self):
        """Before every statement: take a snapshot, if it is time."""
        if self.snapshot is None or self.level == "read committed":
            self.snapshot = Snapshot(self)

    def mark(self):
        """The number to write next to a change."""
        if not self.number:
            self.number = self.manager.new_number(self)
        return self.number
```

`look` contains a decision that every database leaves to you. How long is a snapshot good for?

- **READ COMMITTED** takes a new one for every statement. Two reports in the same transaction may get different answers, if somebody commits in between. This is the default.
- **REPEATABLE READ** keeps the first one until the end. All statements of the transaction see the same moment.

These are called *isolation levels*. Chapter 11 adds a third one.

## Step 3: versions in the table

In front of each row there are now 22 more bytes: who made this version, who removed it, and where the next version is. Chapter 11 will follow this last pointer.

```python new table.py
"""A table: a heap whose records are versions of rows."""
import struct

from errors import DatabaseError
from expressions import Visible
from heap import Heap
from values import Layout, Type

TID = Type("tid", 27, 6)           # the type of a row's address
XID = Type("xid8", 5069, 8)        # the type of a transaction's number
VERSION = struct.Struct("!QQIH")   # made by, removed by, the next version
NOWHERE = (0, 65535)               # there is no such slot


class Table:
    def __init__(self, number, name, fields, file):
        self.number, self.name, self.fields = number, name, fields
        self.types = [field.type for field in fields]
        self.layout = Layout(self.types)
        self.heap = Heap(file)
        self.indexes = []
        self.stats = {}            # column name -> summary
        self.stats_numbers = []    # their entries in the catalog

    def columns(self, alias=None):
        """What a row of this table looks like to an expression."""
        alias = alias or self.name
        return [Visible(alias, field.name, field.type)
                for field in self.fields] + [
                Visible(alias, "ctid", TID, hidden=True),
                Visible(alias, "xmin", XID, hidden=True),
                Visible(alias, "xmax", XID, hidden=True)]

    def row(self, place, record):
        made_by, removed_by, *_ = VERSION.unpack_from(record)
        return self.layout.decode(record[VERSION.size:]) + (
            place, made_by, removed_by)

    def read(self, place, snapshot):
        """One row by its address, or None if it is not visible."""
        record = self.heap.read(place)
        if record and snapshot.shows(*VERSION.unpack_from(record)[:2]):
            return self.row(place, record)

    def scan(self, snapshot):
        """Every visible row."""
        for place, record in self.heap.scan():
            if snapshot.shows(*VERSION.unpack_from(record)[:2]):
                yield self.row(place, record)

    def versions(self):
        """Everything that is stored, visible or not."""
        return itertools.starmap(self.row, self.heap.scan())

    def check(self, row):
        for field, value in zip(self.fields, row):
            if value is None and field.required:
                raise DatabaseError(
                    "23502", f'null value in column "{field.name}" of relation'
                    f' "{self.name}" violates not-null constraint')

    def insert(self, row, transaction):
        self.check(row)
        for index in self.indexes:
            index.check(row, transaction)
        header = VERSION.pack(transaction.mark(), 0, *NOWHERE)
        place = self.heap.insert(header + self.layout.encode(row))
        for index in self.indexes:
            index.insert(row, place)
        return place

    def delete(self, place, transaction, newer=NOWHERE):
        """Write down who removed a version. It stays where it is."""
        made_by, removed_by, *_ = VERSION.unpack_from(self.heap.read(place))
        if removed_by != transaction.number and (
                transaction.manager.counts(removed_by, transaction)):
            raise DatabaseError("40001", "could not serialize access due to "
                                "concurrent update")
        self.heap.overwrite(place, VERSION.pack(
            made_by, transaction.mark(), *newer))

    def update(self, place, row, transaction):
        """Remove the old version, add a new one, and connect them."""
        self.delete(place, transaction)
        newer = self.insert(row, transaction)
        self.delete(place, transaction, newer)

    def alive(self, place, transaction):
        """Is this the current version, for somebody who wants to write?"""
        made_by, removed_by, *_ = VERSION.unpack_from(self.heap.read(place))
        counts = transaction.manager.counts
        return counts(made_by, transaction) and not (
            counts(removed_by, transaction))

    def size(self):
        """About how many rows, and exactly how many pages."""
        pages = self.heap.file.count
        if self.stats:
            known = next(iter(self.stats.values()))
            return known["rows"] * pages / max(known["pages"], 1), pages
        first = len(self.heap.file.read(0)) if pages else 0
        return first * pages, pages
```

```python imports table.py
import itertools
```

```python inside heap.py Heap
    def overwrite(self, place, start):
        """Replace the first bytes of a record."""
        n, slot = place
        with self.file.change(n) as page:
            at, _ = page.slot(slot)
            page.data[at:at + len(start)] = start
```

The error in `delete` can only happen with REPEATABLE READ. The transaction looks at an old version, and in the meantime somebody else has committed a newer one. Changing the old one would undo that person's work without a word. So your database refuses, and the program has to start its transaction again.

What if the other transaction is still running? Then `counts` raises an error too. This is crude, since waiting a moment would be kinder. That is the subject of chapter 11.

## Step 4: indexes and versions

An index knows nothing about versions. It has one entry for each version, and whoever finds an entry has to look into the table to see if that version is visible.

The check for unique values needs care. When an order changes from "Ana" to "Anna", there are two versions with the number 4711 for a while. That is fine, since only one of them is alive.

```python replace index.py Index.check
    def check(self, row, transaction):
        """Refuse a value that must be unique and is there already."""
        if self.unique and None not in [row[i] for i in self.positions]:
            key = self.key(row)
            for place in self.places(key, key + AFTER):
                if self.table.alive(place, transaction):
                    raise DatabaseError("23505", "duplicate key value "
                                        "violates unique constraint "
                                        f'"{self.name}"')
```

```python replace index.py Index.build
    def build(self, transaction):
        """Fill a new index with every version that exists already."""
        for row in sorted(self.table.versions(), key=self.key):
            place = row[len(self.table.fields)]
            if self.unique and self.table.alive(place, transaction):
                self.check(row, transaction)
            self.insert(row, place)
```

## Step 5: the runner reads through a snapshot

Three steps of the runner touch tables, and all three now need to know for which transaction they work.

```python replace nodes.py TableScan
class TableScan(Node):
    def __init__(self, table, alias):
        self.table, self.columns = table, table.columns(alias)

    def rows(self):
        return self.table.scan(self.transaction.snapshot)
```

```python replace nodes.py IndexScan.rows
    def rows(self):
        for place in self.index.places(self.low, self.high):
            row = self.table.read(place, self.transaction.snapshot)
            if row:
                yield row
```

```python replace nodes.py LookupJoin.rows
    def rows(self):
        nobody = (None,) * (len(self.columns) - len(self.source.columns))
        types = self.index.types
        for left in self.source.rows():
            alone = True
            values = [key(left) for key in self.keys]
            if None not in values:
                start = b"".join(map(sort_key, types, values))
                for place in self.index.places(start, start + AFTER):
                    right = self.table.read(place, self.transaction.snapshot)
                    if right and (self.test is None or
                                  self.test(left + right) is True):
                        alone = False
                        yield left + right
            if alone and self.outer:
                yield left + nobody
```

```python add nodes.py
def attach(node, transaction):
    """Tell every step for whom it works."""
    node.transaction = transaction
    for child in (node.source, node.right):
        if child:
            attach(child, transaction)
```

## Step 6: UPDATE and DELETE

Both begin like a `SELECT`: find the rows that satisfy a condition. The planner does that already, indexes included.

```python inside planner.py Planner
    def targets(self, source, where):
        """The complete rows that UPDATE or DELETE is about."""
        return self.read(Select([], [source], where))
```

```python imports planner.py
from sql import Select
```

```python add sql.py
@dataclass
class Update:
    source: From
    changes: list                  # pairs of a column name and a tree
    where: object = None


@dataclass
class Delete:
    source: From
    where: object = None


@dataclass
class Begin:
    level: str = None


class Commit:
    pass


class Rollback:
    pass
```

```python inside sql.py Parser
    def parse_update(self):
        source = self.source()
        self.expect("set")
        changes = self.list_of(self.assignment)
        where = self.expression() if self.accept("where") else None
        return Update(source, changes, where)

    def assignment(self):
        name = self.name()
        self.expect("=")
        return name, self.expression()

    def parse_delete(self):
        self.expect("from")
        source = self.source()
        where = self.expression() if self.accept("where") else None
        return Delete(source, where)

    def parse_begin(self):
        self.accept("transaction", "work")
        if not self.accept("isolation"):
            return Begin()
        self.expect("level")
        first = self.accept("read", "repeatable") or self.wrong()
        second = "committed" if first == "read" else "read"
        self.expect(second)
        return Begin(f"{first} {second}")

    def parse_commit(self):
        self.accept("transaction", "work")
        return Commit()

    def parse_rollback(self):
        self.accept("transaction", "work")
        return Rollback()

    parse_end, parse_abort = parse_commit, parse_rollback
```

For an update, every column of the new version is an expression over the old one. Columns that are not mentioned keep their value.

```python inside database.py Database
    def run_update(self, statement):
        table = self.catalog.table(statement.source.table)
        names = [name for name, _ in statement.changes]
        must_have(table, names)
        if len(set(names)) < len(names):
            raise DatabaseError("42601", "multiple assignments to same column")
        node = self.targets(statement)
        compiler, new = Compiler(node.columns), dict(statement.changes)
        runs = [assign(compiler, field,
                       new.get(field.name, Column(field.name))).run
                for field in table.fields]
        rows = list(node.rows())       # find all of them before any change
        for row in rows:
            table.update(row[len(table.fields)],
                         tuple([run(row) for run in runs]), self.transaction)
        return Result(f"UPDATE {len(rows)}")

    def run_delete(self, statement):
        table = self.catalog.table(statement.source.table)
        rows = list(self.targets(statement).rows())
        for row in rows:
            table.delete(row[len(table.fields)], self.transaction)
        return Result(f"DELETE {len(rows)}")

    def targets(self, statement):
        node = Planner(self.catalog).targets(statement.source,
                                             statement.where)
        attach(node, self.transaction)
        return node
```

> **Trap.** Why collect all rows before the first change? Think of `UPDATE orders SET price = price + 100 WHERE price < 5000` with an index on the price. The scan goes through the index from low to high. Each update adds an entry further up, where the scan will find it again, until every ticket costs 50 euros. The people who first ran into this in the 1970s named it the *Halloween problem*, after the day.

An insert needs the transaction as well:

```python replace database.py Database.run_insert
    def run_insert(self, statement):
        table = self.catalog.table(statement.table)
        chosen = statement.names or [field.name for field in table.fields]
        must_have(table, chosen)
        if statement.query:
            rows = self.rows_from(statement.query, table, chosen)
        else:
            rows = [self.new_row(table, chosen, row)
                    for row in statement.rows]
        for row in rows:
            table.insert(row, self.transaction)
        return Result(f"INSERT 0 {len(rows)}")
```

```python add database.py
def must_have(table, names):
    known = [field.name for field in table.fields]
    for name in names:
        if name not in known:
            raise DatabaseError("42703", f'column "{name}" of relation '
                                f'"{table.name}" does not exist')
```

## Step 7: a session for every client

Until now, all clients shared one `Database` object. But a transaction belongs to one client. So every connection gets its own copy of the object. The copies share the pool, the catalog and the lock, and each has a transaction of its own.

```python replace database.py Database.__init__
    def __init__(self, folder, pages=1024):
        self.pool = Pool(folder, pages)
        check_format(folder)
        self.catalog = Catalog(self.pool)
        self.transactions = Transactions(self.pool)
        self.lock = threading.RLock()
        self.transaction = None    # until there is something to do

    def session(self):
        """The same database for one client, with its own transaction."""
        return copy(self)
```

```python imports database.py
from copy import copy

from nodes import attach
from transactions import Transaction, Transactions
```

If a client sends a statement without `BEGIN`, the statement is a transaction by itself. If it sends several statements in one message, they are one transaction together. So `run` commits after the last one, unless there was a `BEGIN`.

```python replace database.py Database.run
    def run(self, sql):
        """Give one result for every statement in `sql`."""
        try:
            statements = Parser(sql).statements()
            for i, statement in enumerate(statements, 1):
                with self.lock:
                    result = self.execute(statement)
                    if i == len(statements):
                        self.finish()
                yield result
        except Exception:
            with self.lock:
                self.give_up()
            raise

    def finish(self):
        """Commit, unless the client wants to do that itself."""
        if self.transaction and not self.transaction.block:
            self.run_commit()

    def give_up(self):
        """After an error, nothing of the transaction may count."""
        if self.transaction and self.transaction.block:
            self.transactions.end(self.transaction)
            self.transaction.failed = True
        else:
            self.run_rollback()
```

After an error inside `BEGIN`, the client may not know which of its statements worked. So all further statements are refused until the client ends the transaction.

```python replace database.py Database.execute
    def execute(self, statement):
        kind = type(statement).__name__.lower()
        run = getattr(self, "run_" + kind)
        ending = kind in ("commit", "rollback")
        if self.transaction and self.transaction.failed and not ending:
            raise DatabaseError("25P02", "current transaction is aborted, "
                                "commands ignored until end of transaction "
                                "block")
        if ending or kind == "begin":
            return run(statement)
        if kind in ALONE:
            self.stand_alone(ALONE[kind])
        if not self.transaction:
            self.transaction = Transaction(self.transactions)
        self.transaction.look()
        return run(statement)

    def stand_alone(self, name):
        """Changes to the catalog do not mix with transactions."""
        if self.transaction and self.transaction.block:
            raise DatabaseError("25001", f"{name} cannot run inside a "
                                "transaction block")
        self.finish()
        if self.transactions.running:
            raise DatabaseError("55006", "other transactions are changing "
                                "data")

    def run_begin(self, statement):
        self.transaction = self.transaction or Transaction(self.transactions)
        self.transaction.block = True
        self.transaction.level = statement.level or self.transaction.level
        return Result("BEGIN")

    def run_commit(self, statement=None):
        if self.transaction and self.transaction.failed:
            return self.run_rollback()
        if self.transaction:
            done, self.transaction = self.transaction, None
            self.transactions.commit(done)
        return Result("COMMIT")

    def run_rollback(self, statement=None):
        if self.transaction:
            self.transactions.end(self.transaction)
            self.transaction = None
        return Result("ROLLBACK")

    def leave(self):
        """The client has gone. What it did not commit does not count."""
        with self.lock:
            self.run_rollback()

    def state(self):
        """What the client's prompt shows: idle, in a transaction, error."""
        if not self.transaction:
            return b"I"
        return b"E" if self.transaction.failed else b"T"
```

```python add database.py
ALONE = {"createtable": "CREATE TABLE", "createindex": "CREATE INDEX",
         "droptable": "DROP TABLE", "dropindex": "DROP INDEX"}
```

The catalog has no versions. That keeps it simple, but it means that `CREATE TABLE` cannot be rolled back. So it is not allowed between `BEGIN` and `COMMIT`.

The remaining places that read tables:

```python replace database.py Database.plan
    def plan(self, select):
        """The top step, and the names and types of the result."""
        node, header = Planner(self.catalog).select(select)
        attach(node, self.transaction)
        return node, header
```

```python replace database.py Database.run_createindex
    def run_createindex(self, statement):
        index = self.catalog.new_index(statement.name, statement.table,
                                       statement.columns, statement.unique)
        try:
            index.build(self.transaction)
        except DatabaseError:          # two rows with the same value
            self.pool.drop(f"{index.number}.db")
            raise
        self.catalog.add_index(index)
        return Result("CREATE INDEX")
```

```python replace database.py Database.run_analyze
    def run_analyze(self, statement):
        tables = ([self.catalog.table(statement.table)] if statement.table
                  else list(self.catalog.tables.values()))
        for table in tables:
            rows = list(table.scan(self.transaction.snapshot))
            self.catalog.analyze(table, rows)
        return Result("ANALYZE")
```

The rows on disk look different now, so data from earlier chapters is of no use:

```python replace database.py FORMAT
FORMAT = 9                         # changes when old data files are no use
```

## Step 8: tell the client

psql shows in its prompt whether you are in a transaction. It gets this from the message "ready", which so far always said `I` for idle. `T` means that a transaction is open, and `E` that it has failed.

```python replace wire.py ready
def ready(state=b"I"):
    return message(b"Z", state)    # I for idle
```

```python replace server.py Connection.__init__
    def __init__(self, sock, database):
        self.sock = sock
        self.stream = sock.makefile("rb")
        self.database = database.session()
        self.waiting = bytearray()     # bytes not sent yet
```

```python replace server.py Connection.run
    def run(self):
        with self.sock, self.stream:
            try:
                self.talk()
            except (Disconnected, OSError):
                pass                   # the client has gone
            finally:
                self.database.leave()
```

```python replace server.py Connection.answer_queries
    def answer_queries(self):
        while True:
            self.send(wire.ready(self.database.state()))
            self.flush()
            kind, body = wire.read_message(self.stream)
            if kind == b"X":           # goodbye
                return
            if kind == b"Q":
                self.query(body)
            elif kind in b"PBDECH":
                self.refuse()
            elif kind != b"S":
                raise DatabaseError("08P01", "unknown message type")
```

## See it work

Delete the folder `data`, start the server, and open two windows with psql. In psql both prompts say `nightowl`. Here they say who is typing.

```
shop=> CREATE TABLE concerts (id integer PRIMARY KEY, band text, free integer);
CREATE TABLE
shop=> CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer, buyer text);
CREATE TABLE
shop=> INSERT INTO concerts VALUES (1, 'Rain Trio', 200);
INSERT 0 1
shop=> BEGIN;
BEGIN
shop=*> UPDATE concerts SET free = free - 1 WHERE id = 1;
UPDATE 1
shop=*> SELECT free FROM concerts;
 free
------
  199
(1 row)

report=> SELECT free FROM concerts;
 free
------
  200
(1 row)

shop=*> INSERT INTO orders VALUES (4711, 1, 'Ana');
INSERT 0 1
shop=*> COMMIT;
COMMIT
report=> SELECT free, (200 - free) AS sold FROM concerts;
 free | sold
------+------
  199 |    1
(1 row)
```

The shop sees 199 before it commits, and the report still sees 200. After the commit, both agree.

`ctid`, `xmin` and `xmax` show what is stored next to a row: its place, who made it, and who removed it.

```
shop=> SELECT ctid, xmin, xmax, * FROM concerts;
 ctid  | xmin | xmax | id |   band    | free
-------+------+------+----+-----------+------
 (0,1) |    2 |    0 |  1 | Rain Trio |  199
(1 row)

shop=> BEGIN;
BEGIN
shop=*> UPDATE concerts SET free = 0;
UPDATE 1
shop=*> SELECT ctid, xmin, xmax, * FROM concerts;
 ctid  | xmin | xmax | id |   band    | free
-------+------+------+----+-----------+------
 (0,2) |    3 |    0 |  1 | Rain Trio |    0
(1 row)

report=> SELECT ctid, xmin, xmax, * FROM concerts;
 ctid  | xmin | xmax | id |   band    | free
-------+------+------+----+-----------+------
 (0,1) |    2 |    3 |  1 | Rain Trio |  199
(1 row)

shop=*> ROLLBACK;
ROLLBACK
shop=> SELECT ctid, xmin, xmax, * FROM concerts;
 ctid  | xmin | xmax | id |   band    | free
-------+------+------+----+-----------+------
 (0,1) |    2 |    3 |  1 | Rain Trio |  199
(1 row)
```

While the shop's transaction was open, the report saw the old version, with the number of its remover already on it. That transaction had not committed, so it did not count. The last answer still shows that number. The transaction was rolled back, so it never will count.

```
python check.py 9
```

## Common traps

> **A forgotten transaction.** A program begins a transaction, reads something and then waits for a person to click. Its snapshot stays alive all this time, and the old versions that it may still need cannot be cleaned up. Keep transactions short.

> **Reading, thinking, writing.** A program reads `free`, finds 200, and sends `SET free = 199`. Another program does the same at that time. Two tickets are sold, and one seat was counted. `SET free = free - 1` lets the database do the calculation with the current value.

> **Expecting the default to be stricter.** Under READ COMMITTED, two queries in one transaction can see different moments. For a report with several queries, use `BEGIN ISOLATION LEVEL REPEATABLE READ`.

## How PostgreSQL does it

- **The same idea.** PostgreSQL also writes new versions into the table and keeps who made and who removed them in the header of each row. MySQL and Oracle change the row in place and keep the old content in a separate area.
- **Smaller numbers.** Its transaction numbers in the rows have 32 bits and run out after about four billion. Old rows have to be marked as "older than everything" in time. Yours have 64 bits, which takes 8 more bytes per row and saves you from this problem.
- **Fewer index entries.** If no indexed column changes and the new version fits on the same page, PostgreSQL does not touch the indexes. This is called a *heap-only tuple*. Yours always adds an entry to every index.
- **Tables in transactions.** In PostgreSQL the catalog is made of ordinary tables with versions, so even `CREATE TABLE` can be rolled back.
- **Part of the work.** With `SAVEPOINT` you can undo only the last few statements of a transaction. Yours does not have this.

## Say it out loud

**In:** Why can a long report run while others change the same rows, without anyone waiting?

**Out:** Changes do not overwrite a row. They add a new version, and each version says which transaction made it and which one removed it. When the report starts, it takes a snapshot, a note of which transactions had committed at that time. It reads only the versions that were valid then. Later changes create versions that it ignores. The price is that old versions pile up and must be cleaned away some time.

## Test yourself

<details><summary>A transaction updated 50,000 rows and is rolled back. How much has to be undone?</summary>

Nothing. The new versions are still in the table, but their maker never committed, so nobody sees them. They only take up space until they are cleaned away.
</details>

<details><summary>A version was made by 12 and removed by 15. Your snapshot says: next number 16, running 15. Transaction 12 has committed. Do you see the version?</summary>

Yes. 12 counts. 15 was still running when you took the snapshot, so its removal does not count for you, even if it commits a moment later.
</details>

<details><summary>Why does a transaction that only reads need no number?</summary>

The number is written next to changes, so that others can judge them. Without changes, there is nothing to judge.
</details>
