# 6. Find one row fast

Build a B+tree, the kind of index behind almost every database, and stop reading the whole table.

A visitor stands at the door with order number 4711. The person at the desk types it in and waits. The database reads the first order, then the second, then the third. It has no idea where 4711 is, so it looks at all of them.

In a book you would use the index at the back. It is sorted, so you find a word quickly, and it tells you the page. A database index is the same idea: a second, sorted structure that leads from a value to the places of the rows.

## Why not just a sorted list?

A sorted list in a file has the problem from chapter 2. A new entry in the middle would push everything after it along.

So cut the sorted list into pages again. Each page holds a sorted piece, and there is some free space in it. These pages are called *leaves*. To find the right leaf, keep a small list of the first entry of every leaf. If that list gets too long for one page, cut it into pages as well, and put another list on top.

[Figure: A tree that grows at the root](https://jeyavardhan-l.github.io/Make-your-own-Database/btree.html#grow) Add numbers and watch pages split. Then search for one and count the pages you need.

This is a *B+tree*. All entries are in the leaves at the bottom, and all leaves are equally far from the top. The levels above only show the way. When a page is full, it splits in two, and the level above gets one more entry. When the top page splits, the tree grows by one level.

In your database, a page of 8 KB holds a few hundred entries for a number. Two levels are enough for tens of thousands of rows, and three for millions. So finding any row takes a handful of pages.

## Step 1: bytes that sort correctly

An index can be on a number, a text, or on several columns together. It would be tiresome to handle each case in the tree. Here is a trick that makes the tree simple: turn every value into bytes in such a way that the bytes sort like the values. Then the tree only has to compare bytes.

```python add values.py
def sort_key(type_, value):
    """Bytes that sort in the same order as the values."""
    if value is None:
        return b"\1"               # after everything else
    if type_ == DATE:
        value = value.toordinal()
    if type_ == DOUBLE:
        bits, = struct.unpack("!Q", struct.pack("!d", value + 0.0))
        bits ^= (1 << 64) - 1 if value < 0 else 1 << 63
        return b"\0" + struct.pack("!Q", bits)
    if type_ == TEXT:
        return b"\0" + value.encode().replace(b"\0", b"\0\xff") + b"\0\0"
    return b"\0" + struct.pack("!Q", value + (1 << 63))
```

For whole numbers, adding 2 to the power of 63 makes the smallest negative number zero, so everything is in order. Fractions need their bits flipped, because negative ones are stored with the largest first.

Every text ends with two zero bytes. Without an end mark, `('ab', 'c')` and `('a', 'bc')` would become the same bytes in an index on two columns.

```python try
import random
from values import DOUBLE, INTEGER, TEXT, sort_key

rng = random.Random(6)
for type_, values in [
        (INTEGER, [rng.randrange(-10**9, 10**9) for _ in range(500)]),
        (DOUBLE, [rng.uniform(-5, 5) * 10 ** rng.randrange(20)
                  for _ in range(500)]),
        (TEXT, ["".join(rng.choices("ab\0é", k=rng.randrange(6)))
                for _ in range(500)])]:
    assert (sorted(values)
            == sorted(values, key=lambda value: sort_key(type_, value)))
```

## Step 2: sorted pages

The slots from chapter 2 make a sorted page easy. The records can lie anywhere in the page. Only the slots have to be in order, and they are small.

```python inside pages.py Page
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
```

Slot numbers change here. That is fine in an index, because nobody outside remembers them.

## Step 3: search

```python new btree.py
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
```

An inner page contains pairs: a page number, and the smallest entry that can be found there. The very first entry of a level is empty, so that nothing is smaller than it.

`bisect` looks for a position by halving: compare with the entry in the middle, then continue in one half. In a page with 300 entries that takes about nine comparisons.

When a scan reaches the end of a leaf, it follows `next` to its right neighbour. That is what the field in the page header was waiting for. A range such as "all orders from May" becomes one search and then a walk along the leaves.

## Step 4: insert and split

On the way down to the right leaf, split every page that might get too full. Then there is always room for one more entry in the level above, and you never have to go back up.

```python inside btree.py BTree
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
```

Order numbers only go up, so new entries always arrive at the far right. If that page split in half every time, all pages would stay half empty for ever. So the last leaf keeps nine tenths and gives away only one.

> **Trap.** Splitting has to change three pages: the full one, the new one and the one above. If only two of them are saved, part of the index is lost. At the moment a crash in between could do that. Chapter 10 makes such changes all or nothing.

```python try
import random
import tempfile
from btree import BTree
from pool import Pool

with tempfile.TemporaryDirectory() as folder:
    pool = Pool(folder, size=20)
    tree = BTree(pool.open("index.db"))
    entries = [b"%08d" % n for n in range(30_000)]
    for entry in random.Random(6).sample(entries, len(entries)):
        tree.insert(entry)
    assert list(tree.scan()) == entries
    assert list(tree.scan(b"00000100", b"00000103")) == entries[100:103]
    pool.close()
```

## Step 5: an index for a table

An index entry is the sorted key of the row followed by its place. The place at the end also makes every entry unique, even if a hundred orders have the same price.

```python new index.py
"""An index: leads from values to the places of rows."""
import struct

from btree import BTree
from errors import DatabaseError
from values import sort_key

PLACE = struct.Struct("!IH")       # a page and a slot
AFTER = b"\xff" * 7                # sorts after every place


class Index:
    def __init__(self, number, name, table, names, unique, file):
        self.number, self.name, self.table = number, name, table
        self.names, self.unique = names, unique
        all_names = [field.name for field in table.fields]
        self.positions = [all_names.index(name) for name in names]
        self.types = [table.types[i] for i in self.positions]
        self.tree = BTree(file)

    def key(self, row):
        return b"".join([sort_key(type_, row[i])
                         for type_, i in zip(self.types, self.positions)])

    def check(self, row):
        """Refuse a value that must be unique and is there already."""
        if self.unique and None not in [row[i] for i in self.positions]:
            key = self.key(row)
            for _ in self.places(key, key + AFTER):
                raise DatabaseError("23505", "duplicate key value violates "
                                    f'unique constraint "{self.name}"')

    def insert(self, row, place):
        self.tree.insert(self.key(row) + PLACE.pack(*place))

    def places(self, low, high):
        for entry in self.tree.scan(low, high):
            yield PLACE.unpack(entry[-PLACE.size:])

    def build(self):
        """Fill a new index with the rows that exist already."""
        for row in sorted(self.table.scan(), key=self.key):
            self.check(row)
            self.insert(row, row[-1])
```

Sorting the rows before `build` stores them is worth it: every new entry goes to the far right, and the pages end up nearly full.

A unique index makes sure that no value appears twice. NULL is an exception, because two unknown values are not known to be equal.

The table keeps its indexes up to date:

```python replace table.py Table.insert
    def insert(self, row):
        self.check(row)
        for index in self.indexes:
            index.check(row)
        place = self.heap.insert(self.layout.encode(row))
        for index in self.indexes:
            index.insert(row, place)
        return place

    def read(self, place):
        """One row by its address, or None."""
        record = self.heap.read(place)
        if record is not None:
            return self.layout.decode(record) + (place,)
```

```python extend table.py Table.__init__
        self.indexes = []
```

And the catalog remembers them:

```python inside catalog.py Catalog
    def load_index(self, number, details):
        table = next(table for table in self.tables.values()
                     if table.number == details["table"])
        index = Index(number, details["name"], table, details["columns"],
                      details["unique"], self.pool.open(f"{number}.db"))
        table.indexes.append(index)

    def index(self, name):
        for table in self.tables.values():
            for index in table.indexes:
                if index.name == name:
                    return index

    def free(self, name):
        """Refuse a name that is taken."""
        if name in self.tables or self.index(name):
            raise DatabaseError("42P07", f'relation "{name}" already exists')

    def new_index(self, name, table, columns, unique=False):
        """An empty index. Nobody else knows it before `add_index`."""
        table = self.table(table)
        for column in columns:
            if column not in [field.name for field in table.fields]:
                raise DatabaseError(
                    "42703", f'column "{column}" does not exist')
        name = name or "_".join([table.name, *columns, "idx"])
        self.free(name)
        number, self.next = self.next, self.next + 1
        return Index(number, name, table, columns, unique,
                     self.pool.open(f"{number}.db"))

    def add_index(self, index):
        self.remember("index", {
            "name": index.name, "table": index.table.number,
            "columns": index.names, "unique": index.unique}, index.number)

    def drop_index(self, index):
        self.forget(index.number)
        index.table.indexes.remove(index)
        self.pool.drop(f"{index.number}.db")
```

```python imports catalog.py
from index import Index
```

A new index is filled first and added to the catalog afterwards. So nobody can ever find one that is half full. It needs its number early, because the number is also the name of its file:

```python replace catalog.py Catalog.remember
    def remember(self, kind, details, number=None):
        """Write an entry, with a number that nobody had before."""
        if number is None:
            number, self.next = self.next, self.next + 1
        entry = ENTRY.encode((number, kind, json.dumps(details)))
        self.places[number] = self.heap.insert(entry)
        getattr(self, "load_" + kind)(number, details)
        return number
```

```python replace catalog.py Catalog.drop_table
    def drop_table(self, name):
        table = self.table(name)
        for index in list(table.indexes):
            self.drop_index(index)
        self.forget(table.number)
        del self.tables[name]
        self.pool.drop(f"{table.number}.db")
```

## Step 6: say it in SQL

People write `CREATE INDEX`, and they write `PRIMARY KEY` or `UNIQUE` next to a column. A primary key is a unique index whose columns may not be NULL.

```python replace sql.py CreateTable
@dataclass
class CreateTable:
    name: str
    fields: list
    keys: list                     # pairs: PRIMARY or UNIQUE, column names


@dataclass
class CreateIndex:
    name: str
    table: str
    columns: list
    unique: bool = False


@dataclass
class DropIndex:
    name: str


@dataclass
class Explain:
    query: object
```

```python replace sql.py Parser.parse_create
    def parse_create(self):
        if self.accept("unique"):
            self.expect("index")
            return self.create_index(unique=True)
        kind = self.accept("table", "index") or self.wrong()
        return getattr(self, "create_" + kind)()

    def create_index(self, unique=False):
        name = None if self.next_is("on") else self.name()
        self.expect("on")
        table = self.name()
        self.expect("(")
        columns = self.list_of(self.name)
        self.expect(")")
        return CreateIndex(name, table, columns, unique)

    def parse_explain(self):
        return Explain(self.statement())
```

```python replace sql.py Parser.create_table
    def create_table(self):
        name, keys = self.name(), []
        self.expect("(")
        fields = self.list_of(lambda: self.field(keys))
        self.expect(")")
        return CreateTable(name, [f for f in fields if f], keys)
```

```python replace sql.py Parser.field
    def field(self, keys):
        """A column, or a PRIMARY KEY (a, b) for several columns."""
        if kind := self.accept("primary", "unique"):
            if kind == "primary":
                self.expect("key")
            self.expect("(")
            keys.append((kind, self.list_of(self.name)))
            self.expect(")")
            return None
        name, type_, required = self.name(), self.type(), False
        while word := self.accept("not", "primary", "unique"):
            if word == "not":
                self.expect("null")
                required = True
                continue
            if word == "primary":
                self.expect("key")
            keys.append((word, [name]))
        return Field(name, type_, required)
```

```python replace sql.py Parser.parse_drop
    def parse_drop(self):
        if self.accept("index"):
            return DropIndex(self.name())
        self.expect("table")
        return DropTable(self.name())
```

`primary` and `unique` now have a meaning inside `CREATE TABLE`, so they cannot be column names there any more. PostgreSQL reserves them too:

```python replace sql.py RESERVED
RESERVED = set("""select from where group having order limit offset on join
    inner left and or not in is like between as asc desc distinct values set
    null true false for using cross primary unique""".split())
```

```python replace database.py Database.run_createtable
    def run_createtable(self, statement):
        fields = statement.fields
        for kind, columns in statement.keys:
            for name in columns:
                if name not in [field.name for field in fields]:
                    raise DatabaseError("42703", f'column "{name}" named in '
                                        "key does not exist")
            if kind == "primary":
                fields = [field._replace(required=field.required
                                         or field.name in columns)
                          for field in fields]
        table = statement.name
        keys = {f"{table}_pkey" if kind == "primary"
                else "_".join([table, *columns, "key"]): columns
                for kind, columns in statement.keys}
        for name in keys:
            self.catalog.free(name)
        self.make_table(table, fields, keys)
        return Result("CREATE TABLE")

    def make_table(self, table, fields, keys):
        self.catalog.create_table(table, fields)
        for name, columns in keys.items():
            self.catalog.add_index(self.catalog.new_index(
                name, table, columns, unique=True))

    def run_createindex(self, statement):
        index = self.catalog.new_index(statement.name, statement.table,
                                       statement.columns, statement.unique)
        try:
            index.build()
        except DatabaseError:          # two rows with the same value
            self.pool.drop(f"{index.number}.db")
            raise
        self.catalog.add_index(index)
        return Result("CREATE INDEX")

    def run_dropindex(self, statement):
        index = self.catalog.index(statement.name)
        if not index:
            raise DatabaseError(
                "42704", f'index "{statement.name}" does not exist')
        self.catalog.drop_index(index)
        return Result("DROP INDEX")
```

## Step 7: use the index

An index that no query uses is a waste. The planner has to notice that `WHERE id = 4711` fits an index on `id`.

First cut the condition at every `AND`. Then look for parts of the form "column, comparison, constant". For an index on `(concert, day)`, the condition `concert = 'Rain Trio' AND day > '2027-05-01'` narrows the search to one stretch of the leaves: everything that starts with Rain Trio and a day after the first of May. A condition on `day` alone does not help, just as a phone book does not help you find a first name.

```python new access.py
"""Finds out which stretch of an index a condition needs."""
from expressions import Compiler
from index import AFTER
from sql import Call, Column, parts
from values import BIGINT, INTEGER, sort_key

MIRROR = {"=": "=", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


def split_and(tree):
    """The parts of a condition that all have to be true."""
    if isinstance(tree, Call) and tree.name == "and":
        return split_and(tree.args[0]) + split_and(tree.args[1])
    return [] if tree is None else [tree]


def is_constant(tree):
    return not any(isinstance(part, Column) for part in parts(tree))


def comparisons(conditions, columns):
    """Yields (column name, operator, type and value) for simple parts."""
    compiler = Compiler(columns)
    for tree in conditions:
        if not isinstance(tree, Call) or tree.name not in MIRROR:
            continue
        (a, b), name = tree.args, tree.name
        if isinstance(b, Column) and is_constant(a):
            a, b, name = b, a, MIRROR[name]
        if isinstance(a, Column) and is_constant(b):
            type_ = compiler.compile(a).type
            typed = compiler.adapt(compiler.compile(b), type_)
            whole = typed.type in (INTEGER, BIGINT)
            if typed.type == type_ or whole and type_ in (INTEGER, BIGINT):
                yield a.name, name, typed.run(())


def stretch(index, found):
    """(low, high, how many columns were used) in the index."""
    prefix, used = b"", 0
    for name, type_ in zip(index.names, index.types):
        here = [(op, value) for column, op, value in found
                if column == name and value is not None]
        equal = [value for op, value in here if op == "="]
        if equal:
            prefix += sort_key(type_, equal[0])
            used += 1
            continue
        low, high = prefix, prefix + b"\1"     # everything but NULL
        for op, value in here:
            key = prefix + sort_key(type_, value)
            if op in (">", ">="):
                low = max(low, key if op == ">=" else key + AFTER)
            else:
                high = min(high, key if op == "<" else key + AFTER)
        if here:
            return low, high, used + 0.5
        break
    return prefix, prefix + AFTER, used
```

The new step reads the places from the index and gets each row from the table:

```python add nodes.py
class IndexScan(Node):
    def __init__(self, table, alias, index, low, high):
        self.table, self.columns = table, table.columns(alias)
        self.index, self.low, self.high = index, low, high

    def rows(self):
        for place in self.index.places(self.low, self.high):
            yield self.table.read(place)
```

```python replace planner.py Planner.read
    def read(self, select):
        """The rows of the tables that satisfy WHERE."""
        if not select.tables:
            node = OneRow()
        elif select.tables[0].args is not None:
            node = Series(select.tables[0])
        else:
            source, = select.tables
            node = self.scan(source, split_and(select.where))
        if select.where:
            if any(is_aggregate(part) for part in parts(select.where)):
                raise DatabaseError("42803", "aggregate functions are not "
                                    "allowed in WHERE")
            test = Compiler(node.columns).condition(select.where, "WHERE")
            node = Filter(node, test)
            node.text = show(select.where)
        return node

    def scan(self, source, conditions):
        """Take the index that fits best, or read the whole table."""
        table = self.catalog.table(source.table)
        found = list(comparisons(conditions, table.columns(source.alias)))
        best = None
        for index in table.indexes:
            low, high, used = stretch(index, found)
            if used and (best is None or used > best[0]):
                best = used, index, low, high
        if best:
            return IndexScan(table, source.alias, *best[1:])
        return TableScan(table, source.alias)
```

The `Filter` stays on top and checks the whole condition again. The index only makes sure that few rows arrive there. So a condition like `id = 4711 AND NOT paid` works without any extra code.

## Step 8: a big table, and a look at the plan

With five orders you will not notice any difference. PostgreSQL has a handy function to make up many rows, `generate_series(1, 1000)`. It behaves like a table with the numbers from 1 to 1000. Together with `INSERT ... SELECT` it fills a table in one line.

```python replace sql.py From
class From(NamedTuple):
    """A table in a query, and the name it goes by there."""
    table: str
    alias: str
    args: tuple = None             # for generate_series(1, 10)
```

```python replace sql.py Insert
@dataclass
class Insert:
    table: str
    names: list
    rows: list = ()
    query: object = None           # INSERT INTO ... SELECT ...
```

```python replace sql.py Parser.source
    def source(self):
        name = self.name()
        args = self.arguments() if self.accept("(") else None
        token = self.tokens[self.at]
        if self.accept("as") or token.kind == "name" or (
                token.kind == "word" and token.value not in RESERVED):
            return From(name, self.name(), args)
        return From(name, name, args)
```

```python replace sql.py Parser.parse_insert
    def parse_insert(self):
        self.expect("into")
        table, names = self.name(), None
        if self.accept("("):
            names = self.list_of(self.name)
            self.expect(")")
        if self.accept("select"):
            return Insert(table, names, query=self.parse_select())
        self.expect("values")
        return Insert(table, names, self.list_of(self.row))
```

```python add nodes.py
class Series(Node):
    """generate_series(1, 5) is a table with one column."""

    def __init__(self, source):
        if source.table != "generate_series" or len(source.args) != 2:
            raise DatabaseError("42883", "the only function here is "
                                "generate_series(first, last)")
        compiler = Compiler()
        first, last = (compiler.adapt(compiler.compile(arg), INTEGER)
                       for arg in source.args)
        self.first, self.last = first.run(()), last.run(())
        self.columns = [Visible(source.alias, source.alias, INTEGER)]

    def rows(self):
        return ((n,) for n in range(self.first, self.last + 1))
```

```python imports nodes.py

from errors import DatabaseError
from expressions import Compiler, Visible
from values import INTEGER
```

```python replace database.py Database.run_insert
    def run_insert(self, statement):
        table = self.catalog.table(statement.table)
        names = [field.name for field in table.fields]
        chosen = statement.names or names
        for name in chosen:
            if name not in names:
                raise DatabaseError("42703", f'column "{name}" of relation '
                                    f'"{table.name}" does not exist')
        if statement.query:
            rows = self.rows_from(statement.query, table, chosen)
        else:
            rows = [self.new_row(table, chosen, row)
                    for row in statement.rows]
        for row in rows:
            table.insert(row)
        return Result(f"INSERT 0 {len(rows)}")

    def rows_from(self, query, table, chosen):
        """The rows of a query, brought into the shape of a table."""
        node, header = self.plan(query)
        slots = [Slot(i, type_, name)
                 for i, (name, type_) in enumerate(header)]
        if len(slots) > len(chosen):
            raise DatabaseError(
                "42601", "INSERT has more expressions than target columns")
        given = dict(zip(chosen, slots))
        runs = [assign(Compiler(), field, given.get(field.name, NULL)).run
                for field in table.fields]
        return [tuple([run(row) for run in runs]) for row in node.rows()]
```

```python inside database.py Database
    def run_explain(self, statement):
        if not isinstance(statement.query, Select):
            raise DatabaseError("0A000", "EXPLAIN only knows SELECT")
        node, _ = self.plan(statement.query)
        return Result("EXPLAIN", [("QUERY PLAN", TEXT)],
                      [(line,) for line in explain(node)])
```

```python imports database.py
from explain import explain
from sql import NULL, Select, Slot
```

`EXPLAIN` shows which steps the planner chose, without running them. Every database has it, and it is the first thing to look at when a query is slow.

```python new explain.py
"""EXPLAIN: a plan as text."""
from nodes import Filter, IndexScan, TableScan


def label(node):
    if isinstance(node, TableScan):
        return f"Table scan on {node.table.name}"
    if isinstance(node, IndexScan):
        return f"Index scan on {node.table.name} using {node.index.name}"
    if isinstance(node, Filter):
        return f"Filter: {node.text}"
    return type(node).__name__


def explain(node, depth=0):
    yield "   " * depth + ("-> " if depth else "") + label(node)
    if node.source:
        yield from explain(node.source, depth + 1)
```

```python add sql.py
def show(tree):
    """A tree as text, for people."""
    if isinstance(tree, Constant):
        value = tree.value
        return "NULL" if value is None else (
            f"'{value}'" if isinstance(value, str) else str(value).lower())
    if isinstance(tree, Column):
        return f"{tree.table}.{tree.name}" if tree.table else tree.name
    if isinstance(tree, Cast):
        return f"{show(tree.value)}::{tree.type.name}"
    if isinstance(tree, Call):
        parts = [show(arg) for arg in tree.args]
        if tree.name == "is null":
            return f"{parts[0]} IS NULL"
        if tree.name not in STRENGTH or len(parts) < 2:
            return f"{tree.name}({', '.join(parts)})"
        if tree.name in ("and", "or"):
            return f"({f' {tree.name.upper()} '.join(parts)})"
        return f" {tree.name} ".join(parts)
    return getattr(tree, "name", "*")
```

The planner needs a few more names at the top:

```python imports planner.py
from access import comparisons, split_and, stretch
from nodes import IndexScan, Series
from sql import show
```

## See it work

Start with an empty `data` folder. The data files look the same as before, so nothing breaks if you keep it, but the old `orders` table has other columns.

```
nightowl=> CREATE TABLE orders (id integer, concert text, buyer text, price integer);
CREATE TABLE
nightowl=> INSERT INTO orders SELECT n, 'Concert ' || n % 40, 'Buyer ' || n, 2000 + n % 50 * 100 FROM generate_series(1, 20000) AS n;
INSERT 0 20000
nightowl=> EXPLAIN SELECT * FROM orders WHERE id = 4711;
          QUERY PLAN
-------------------------------
 Project
    -> Filter: id = 4711
       -> Table scan on orders
(3 rows)

nightowl=> CREATE UNIQUE INDEX orders_id ON orders (id);
CREATE INDEX
nightowl=> EXPLAIN SELECT * FROM orders WHERE id = 4711;
                  QUERY PLAN
-----------------------------------------------
 Project
    -> Filter: id = 4711
       -> Index scan on orders using orders_id
(3 rows)

nightowl=> SELECT * FROM orders WHERE id = 4711;
  id  |  concert   |   buyer    | price
------+------------+------------+-------
 4711 | Concert 31 | Buyer 4711 |  3100
(1 row)

nightowl=> INSERT INTO orders VALUES (4711, 'Concert 1', 'Copy', 100);
ERROR:  duplicate key value violates unique constraint "orders_id"
```

Type `\timing` in `psql` to see how long each query takes, and compare the time with and without the index.

```
python check.py 6
```

## Common traps

> **An index entry without a row.** The index leads to a place. If the row there is gone or is another one now, you read nonsense. The order matters: store the row first, then the entry.

> **Bytes that sort wrongly.** Negative numbers are the classic mistake. In two's complement, -1 is a row of ones and would sort after everything else.

> **A split at the wrong moment.** If a page is split only after the entry did not fit, the level above may be full as well, and you have to climb up. Splitting on the way down avoids that.

## How PostgreSQL does it

- **Many visitors at once.** PostgreSQL's B-tree lets several processes search and insert at the same time. Every page has a link to its right neighbour, on inner levels too, so a search can continue there if the page was split a moment ago. Your engine has one lock around everything.
- **Shorter separators.** In inner pages, PostgreSQL keeps only as many columns as are needed to tell two pages apart. More entries fit, and the tree stays flat.
- **Many equal values.** If a thousand rows have the same value, PostgreSQL stores it once with a list of places. Yours stores it a thousand times.
- **Answers from the index alone.** If the index contains all the columns a query needs, PostgreSQL may skip the table. Yours always reads the row.

## Say it out loud

**In:** Why do databases use B+trees and not binary trees?

**Out:** The slow part is getting a page. A binary tree has two children per node, so a million entries need about twenty levels, and each may lie in another page. A B+tree fills a whole page with entries and has hundreds of children per node. Three levels are enough for millions, and the leaves are linked, so ranges are cheap too.

## Test yourself

<details><summary>You have an index on <code>(concert, day)</code>. Does it help with <code>WHERE day = '2027-05-14'</code>?</summary>

No. The entries are sorted by concert first, so the rows of one day are spread over the whole index.
</details>

<details><summary>Why are all leaves equally far from the root?</summary>

The tree never grows at the bottom. A page splits into two on the same level, and a new level appears only at the top, above everything.
</details>

<details><summary>What does each index cost when you insert a row?</summary>

One more search down a tree and one more changed page, sometimes a split. A table with five indexes does that five times for every new row.
</details>
