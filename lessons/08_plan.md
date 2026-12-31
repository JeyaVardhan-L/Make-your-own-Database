# 8. Choose the best way

Teach the planner to estimate, so that it uses an index only when the index helps.

The index was a success, so somebody added one on the price. The next day the owner's favourite report was slower than before. It asks for all orders above 20 euros, and almost every order is above 20 euros.

What went wrong? The planner saw an index and used it. For every matching row, it went to the index, took the address, fetched the page and read the row there. For three rows that is wonderful. For 18,000 out of 20,000 rows it is a detour, 18,000 times. Reading the table from start to end is faster.

So an index is not always better. It depends on *how many rows match*, and the planner has to know that before it starts.

## Guess, then calculate

A planner works in three stages:

1. Think of several ways to get the answer.
2. Estimate for each how many rows every step will handle, and what that costs.
3. Take the cheapest.

It does not need exact numbers. It only has to rank the ways correctly most of the time.

[Figure: Where the lines cross](https://jeyavardhan-l.github.io/Make-your-own-Database/plan.html#cross) Change how many rows match and see which way is cheaper.

The costs are numbers without a unit. In this guide, reading one row in a table scan costs 1, and everything else is compared with that. I measured the other numbers with the code of this guide on one laptop (Python 3.14, Intel i5-13420H, all pages in memory). Fetching a row through an index took about three times as long as reading it in a scan.

## Step 1: statistics

How many orders are above 20 euros? Counting them would take as long as the query itself. So count once, keep a short summary, and use it for every query from then on. In SQL the command is `ANALYZE`.

For every column, the summary has:

- how many values are missing,
- how many different values there are,
- the most common values and how common they are,
- a *histogram*: the values that cut the sorted column into 50 equal parts.

[Figure: A guess from a histogram](https://jeyavardhan-l.github.io/Make-your-own-Database/plan.html#histogram) Move the limit and see how the database estimates the number of matching rows without looking at them.

```python new stats.py
"""Statistics about tables, and guesses that are based on them."""
from bisect import bisect_left, bisect_right
from collections import Counter

from access import comparisons
from expressions import Compiler
from sql import Call, Column, Constant
from values import TEXT, from_text, to_text

PARTS = 50                         # how finely a histogram cuts


def analyze(table, rows):
    """Yield a summary of each column."""
    for i, field in enumerate(table.fields):
        values = sorted(row[i] for row in rows if row[i] is not None)
        count = Counter(values)
        last = len(values) - 1
        yield {
            "table": table.number, "column": field.name,
            "rows": len(rows), "pages": table.heap.file.count,
            "nulls": len(rows) - len(values), "distinct": len(count),
            "common": [(short(field.type, value), n)
                       for value, n in count.most_common(10) if n > 1],
            "bounds": [short(field.type, values[last * k // PARTS])
                       for k in range(PARTS + 1)] if values else []}


def short(type_, value):
    return to_text(type_, value)[:20]


def load(table, summary):
    """Bring a summary back from the catalog."""
    type_ = table.types[[f.name for f in table.fields].index(
        summary["column"])]
    read = str if type_ == TEXT else lambda text: from_text(type_, text)
    summary["common"] = {read(v): n for v, n in summary["common"]}
    summary["bounds"] = [read(v) for v in summary["bounds"]]
    table.stats[summary["column"]] = summary
```

The summary goes into the catalog, one entry per column, so it is still there after a restart.

```python inside catalog.py Catalog
    def load_stats(self, number, details):
        table = next(table for table in self.tables.values()
                     if table.number == details["table"])
        load(table, dict(details))
        table.stats_numbers.append(number)

    def analyze(self, table, rows):
        """Replace what we know about a table."""
        self.forget_stats(table)
        for summary in analyze(table, rows):
            self.remember("stats", summary)

    def forget_stats(self, table):
        for number in table.stats_numbers:
            self.forget(number)
        table.stats_numbers.clear()
        table.stats.clear()
```

```python replace catalog.py Catalog.drop_table
    def drop_table(self, name):
        table = self.table(name)
        for index in list(table.indexes):
            self.drop_index(index)
        self.forget_stats(table)
        self.forget(table.number)
        del self.tables[name]
        self.pool.drop(f"{table.number}.db")
```

```python imports catalog.py
from stats import analyze, load
```

```python extend table.py Table.__init__
        self.stats = {}            # column name -> summary
        self.stats_numbers = []    # their entries in the catalog
```

```python inside table.py Table
    def size(self):
        """About how many rows, and exactly how many pages."""
        pages = self.heap.file.count
        if self.stats:
            known = next(iter(self.stats.values()))
            return known["rows"] * pages / max(known["pages"], 1), pages
        first = len(self.heap.file.read(0)) if pages else 0
        return first * pages, pages
```

`size` looks at the current number of pages. If the table has doubled since the last `ANALYZE`, the estimate doubles as well.

## Step 2: from statistics to guesses

What share of the rows satisfies a condition? For `concert = 5`, look in the list of common values. If it is not there, assume that the remaining rows are spread evenly over the remaining values. For `price < 3000`, find 3000 in the histogram. If it is at the 12th of 50 cuts, then about 24 percent of the rows are below.

```python add stats.py
class Guess:
    """Estimates which part of the rows satisfies some conditions."""

    def __init__(self, columns, tables):
        self.columns, self.tables = columns, tables   # tables: by alias
        self.compiler = Compiler(columns)

    def summary(self, column):
        seen = self.columns[self.compiler.slot(column).index]
        table = self.tables.get(seen.table)
        return table.stats.get(seen.name) if table else None

    def share(self, conditions):
        simple, result = {}, 1.0
        for tree in conditions:
            found = next(comparisons([tree], self.columns), None)
            if found and found.value is not None and found.op != "<>":
                simple.setdefault(found.column, []).append(found)
            else:
                result *= self.other(tree)
        for column, tests in simple.items():
            result *= self.interval(self.summary(column), tests)
        return result

    def interval(self, known, tests):
        """All comparisons of one column with constants, together."""
        equal = [test.value for test in tests if test.op == "="]
        if not known or not known["bounds"]:
            return 0.005 if equal else 0.33 ** len(tests)
        filled = 1 - known["nulls"] / known["rows"]
        if equal:
            if equal[0] in known["common"]:
                return known["common"][equal[0]] / known["rows"]
            rest = known["distinct"] - len(known["common"])
            seen = sum(known["common"].values()) / known["rows"]
            return max(filled - seen, 0) / max(rest, 1)
        low, high, bounds = 0.0, 1.0, known["bounds"]
        for test in tests:
            find = bisect_left if test.op in ("<", ">=") else bisect_right
            place = find(bounds, test.value) / len(bounds)
            if test.op in ("<", "<="):
                high = min(high, place)
            else:
                low = max(low, place)
        return max(high - low, 0.5 / len(bounds)) * filled

    def other(self, tree):
        """Everything that is not a column compared with a constant."""
        if isinstance(tree, Constant):
            return 1.0 if tree.value else 0.0
        if isinstance(tree, Call):
            if tree.name == "and":
                return self.share(tree.args)
            if tree.name == "or":
                a, b = (self.share([arg]) for arg in tree.args)
                return a + b - a * b
            if tree.name == "not":
                return 1 - self.share(tree.args)
            if tree.name == "is null" and isinstance(tree.args[0], Column):
                known = self.summary(tree.args[0])
                return known["nulls"] / known["rows"] if known and (
                    known["rows"]) else 0.01
            if tree.name == "=":
                return 1 / max(self.distinct(arg) for arg in tree.args)
            if tree.name == "<>":
                return 0.9
        return 0.33

    def distinct(self, tree):
        """How many different values does an expression have?"""
        known = isinstance(tree, Column) and self.summary(tree)
        return max(known["distinct"], 1) if known else 200
```

Conditions on *different* columns are multiplied, as if they had nothing to do with each other. That is often wrong. `band = 'Rain Trio' AND hall = 'Harbour Hall'` may be true for all concerts of that band. Such errors are the most common reason for bad plans, in every database.

For a join on `o.concert_id = c.id` the guess is one divided by the number of different values. With 20,000 orders and 200 concerts, 4,000,000 pairs shrink to 20,000 rows.

`comparisons` has to give a little more information for this:

```python replace access.py comparisons
class Found(NamedTuple):
    """One condition of the form: column, comparison, constant."""
    column: Column
    op: str
    value: object
    tree: object


def comparisons(conditions, columns):
    """Yields a Found for every simple condition."""
    compiler = Compiler(columns)
    for tree in conditions:
        if not isinstance(tree, Call) or tree.name not in MIRROR:
            continue
        (a, b), op = tree.args, tree.name
        if isinstance(b, Column) and is_constant(a):
            a, b, op = b, a, MIRROR[op]
        if isinstance(a, Column) and is_constant(b):
            type_ = compiler.compile(a).type
            typed = compiler.adapt(compiler.compile(b), type_)
            whole = typed.type in (INTEGER, BIGINT)
            if typed.type == type_ or whole and type_ in (INTEGER, BIGINT):
                yield Found(a, op, typed.run(()), tree)
```

```python replace access.py MIRROR
MIRROR = {"=": "=", "<": ">", "<=": ">=", ">": "<", ">=": "<=",
          "<>": "<>"}
```

```python imports access.py
from typing import NamedTuple
```

```python replace access.py stretch
def stretch(index, found):
    """(low, high, the conditions that were used) in the index."""
    prefix, used = b"", []
    for name, type_ in zip(index.names, index.types):
        here = [test for test in found if test.column.name == name
                and test.value is not None and test.op != "<>"]
        equal = [test for test in here if test.op == "="]
        if equal:
            prefix += sort_key(type_, equal[0].value)
            used.append(equal[0].tree)
            continue
        low, high = prefix, prefix + b"\1"     # everything but NULL
        for test in here:
            key = prefix + sort_key(type_, test.value)
            if test.op in (">", ">="):
                low = max(low, key if test.op == ">=" else key + AFTER)
            else:
                high = min(high, key if test.op == "<" else key + AFTER)
        if here:
            return low, high, used + [test.tree for test in here]
        break
    return prefix, prefix + AFTER, used
```

## Step 3: put a price on every step

Each step gets two numbers: how many rows it will probably give, and what everything up to there costs.

```python add planner.py
# What things cost, compared with reading one row in a table scan.
FETCH = 3.0                        # get one row through an index
SEARCH = 20.0                      # find the starting point in an index
PAGE = 10.0                        # read a page that is not in memory
CHECK = 0.1                        # test one row
BUILD, PROBE = 0.5, 0.3            # hash join: store a row, look one up
PAIR = 0.5                         # nested loop: compare two rows


def price(node, guess, cost):
    node.guess, node.cost = guess, cost
    return node
```

Now `scan` compares every possible way instead of taking the first index that fits:

```python replace planner.py Planner.scan
    def scan(self, source, conditions):
        """The cheapest way to read one table and check its conditions."""
        if source.args is not None:
            node = Series(source)
            count = max(node.last - node.first + 1, 0)
            return self.filter(price(node, count, count), conditions)
        table = self.catalog.table(source.table)
        rows, pages = table.size()
        miss = PAGE if pages > self.catalog.pool.size else 0
        best = price(TableScan(table, source.alias), rows,
                     rows + pages * miss)
        found = list(comparisons(conditions, table.columns(source.alias)))
        for index in table.indexes:
            low, high, used = stretch(index, found)
            if used:
                hits = rows * self.guess.share(used)
                cost = SEARCH + hits * (FETCH + miss)
                if cost < best.cost:
                    node = IndexScan(table, source.alias, index, low, high)
                    best = price(node, hits, cost)
        return self.filter(best, conditions,
                           rows * self.guess.share(conditions))
```

A filter lets only some of the rows pass, so it needs a guess as well. `scan` hands it the right one. If an index has already picked the rows with `price < 100`, the filter above it must not count the same condition a second time.

```python replace planner.py Planner.filter
    def filter(self, node, conditions, guess=None):
        if not conditions:
            return node
        tree = and_all(conditions)
        test = Compiler(node.columns).condition(tree, "WHERE")
        if guess is None:
            guess = node.guess * self.guess.share(conditions)
        cost = node.cost + node.guess * CHECK
        node = Filter(node, test)
        node.text = show(tree)
        return price(node, guess, cost)
```

`miss` stands for the disk. If the table is larger than the pool, many rows found through an index need a page that is not in memory. That makes the index even less attractive for large results.

## Step 4: a third kind of join

With an index on the right table, there is another way to join. For each row on the left, look up its partners in the index. If the left side has three rows, this needs three searches and never reads the rest of the right table.

```python add nodes.py
class LookupJoin(Node):
    """For each row on the left, find the partners through an index."""

    def __init__(self, source, scan, index, keys, test, outer=False):
        self.source, self.table = source, scan.table
        self.columns = source.columns + scan.columns
        self.index, self.keys = index, keys
        self.test, self.outer = test, outer

    def rows(self):
        nobody = (None,) * (len(self.columns) - len(self.source.columns))
        types = self.index.types
        for left in self.source.rows():
            alone = True
            values = [key(left) for key in self.keys]
            if None not in values:
                start = b"".join(map(sort_key, types, values))
                for place in self.index.places(start, start + AFTER):
                    row = left + self.table.read(place)
                    if self.test is None or self.test(row) is True:
                        alone = False
                        yield row
            if alone and self.outer:
                yield left + nobody
```

```python imports nodes.py
from index import AFTER
from values import sort_key
```

The planner now has three ways to join two inputs and takes the cheapest:

```python replace planner.py Planner.join
    def join(self, node, source, conditions, outer):
        """Add one table to the rows found so far, in the cheapest way."""
        own = [t for t in conditions if self.needs(t) <= {source.alias}]
        right = self.scan(source, own)
        rest = [t for t in conditions if t not in own]
        if node is None:
            return right
        columns = node.columns + right.columns
        pairs = {tree: pair for tree in rest
                 if (pair := self.key_pair(tree, node, right))}

        def test(trees):
            return trees and Compiler(columns).condition(
                and_all(trees), "JOIN/ON") or None

        rows = node.guess * right.guess * self.guess.share(rest)
        if outer:
            rows = max(rows, node.guess)
        start = node.cost + right.cost
        ways = [price(NestedLoop(node, right, test(rest), outer), rows,
                      start + node.guess * right.guess * PAIR)]
        if pairs:
            ways.append(price(HashJoin(
                node, right, [pair[:2] for pair in pairs.values()],
                test([t for t in rest if t not in pairs]), outer), rows,
                start + right.guess * BUILD + node.guess * PROBE))
        ways += self.lookups(node, source, conditions, pairs, test, outer,
                             rows)
        best = min(ways, key=lambda way: way.cost)
        best.text = show(and_all(rest)) if rest else ""
        return best

    def lookups(self, node, source, conditions, pairs, test, outer, rows):
        """A LookupJoin for each index that starts with the join columns."""
        if source.args is not None:
            return
        table = self.catalog.table(source.table)
        size, pages = table.size()
        miss = PAGE if pages > self.catalog.pool.size else 0
        for index in table.indexes:
            used, keys = [], []
            for name, type_ in zip(index.names, index.types):
                fits = [(tree, a) for tree, (a, b, column, type_b)
                        in pairs.items() if column == name
                        and type_b == type_]
                if not fits:
                    break
                used.append(fits[0][0])
                keys.append(fits[0][1])
            if keys:
                hits = size * self.guess.share(used)
                join = LookupJoin(node, TableScan(table, source.alias),
                                  index, keys, test(
                    [t for t in conditions if t not in used]), outer)
                yield price(join, rows, node.cost + node.guess * (
                    SEARCH + hits * (FETCH + miss)))
```

For this, `key_pair` also has to say which column is on the right side:

```python replace planner.py Planner.key_pair
    def key_pair(self, tree, left, right):
        """For a.x = b.y: a function for each side, and what b.y is."""
        if not isinstance(tree, Call) or tree.name != "=":
            return None
        a, b = tree.args
        names = {column.table for column in right.columns}
        if self.needs(a) and self.needs(a) <= names:
            a, b = b, a
        if not self.needs(b) or not self.needs(b) <= names or (
                not self.needs(a) or self.needs(a) & names):
            return None
        compiler = Compiler(left.columns)
        x, y = compiler.alike("=", [compiler.compile(a),
                                    Compiler(right.columns).compile(b)])
        column = b.name if isinstance(b, Column) else None
        return x.run, y.run, column, x.type
```

## Step 5: the order of the joins

`FROM orders, concerts, halls` does not say where to begin. If only one hall matters, start there: one hall, then its few concerts, then their orders. Starting with the orders would drag 20,000 rows through every step.

With three tables there are six orders, with six tables 720. There is a clever way to avoid trying them all. The cheapest way to join `{orders, concerts, halls}` ends with one of the three. What came before is the cheapest way to join the other two, and that was worked out already. So find the best way for each single table, then for each pair, then for each group of three.

```python inside planner.py Planner
    def best_order(self, sources, todo):
        """The cheapest way to join tables, in any order."""
        todo = [(tree, self.needs(tree)) for tree in todo]
        best = {frozenset(): None}
        for size in range(1, len(sources) + 1):
            for chosen in combinations(sources, size):
                names = frozenset(source.alias for source in chosen)
                ways = []
                for last in chosen:
                    before = names - {last.alias}
                    ready = [tree for tree, needs in todo if needs <= names
                             and (last.alias in needs or
                                  not needs and not before)]
                    ways.append(self.join(best[before], last, ready, False))
                best[names] = min(ways, key=lambda way: way.cost)
        return best[names]
```

```python imports planner.py
from itertools import combinations

from nodes import LookupJoin
from stats import Guess
```

A `LEFT JOIN` cannot be moved around freely, so a query that has one keeps the order in which it was written. The same goes for more than six tables.

```python replace planner.py Planner.read
    def read(self, select):
        """The rows of the tables that satisfy WHERE."""
        if any(is_aggregate(part) for part in parts(select.where)):
            raise DatabaseError("42803", "aggregate functions are not "
                                "allowed in WHERE")
        sources = [self.columns(source) for source in select.tables]
        self.all_columns = [c for columns in sources for c in columns]
        self.guess = Guess(self.all_columns, {
            source.alias: self.catalog.table(source.table)
            for source in select.tables if source.args is None})
        todo = split_and(select.where)
        if not select.tables:
            return self.filter(price(OneRow(), 1, 0), todo)
        for source in select.tables:
            if source.on and not source.left:
                todo += split_and(source.on)       # the same as in WHERE
        late = {source.alias for source in select.tables if source.left}
        if not late and len(sources) <= 6:
            return self.best_order(select.tables, todo)
        node, seen = None, set()
        for source in select.tables:
            seen.add(source.alias)
            if source.left:
                node = self.join(node, source, split_and(source.on), True)
            else:
                ready = [t for t in todo
                         if self.needs(t) <= seen and not self.needs(t) & late]
                todo = [t for t in todo if t not in ready]
                node = self.join(node, source, ready, False)
        return self.filter(node, todo)
```

## Step 6: show the guesses, and check them

`EXPLAIN` should show what the planner thinks. `EXPLAIN ANALYZE` also runs the query and shows what really happened. If the two are far apart, you have found the reason for a slow query.

```python replace nodes.py Node
class Node:
    """One step. `columns` describes its rows, `source` is the step below."""
    columns = ()
    source = None
    right = None                   # joins have two steps below them
    guess = None                   # how many rows the planner expects
    cost = 0
    found = seconds = 0            # what EXPLAIN ANALYZE measured

    def rows(self):
        raise NotImplementedError
```

```python new explain.py
"""EXPLAIN: a plan as text."""
import time

from nodes import (Filter, HashJoin, IndexScan, LookupJoin, NestedLoop,
                   TableScan)

JOINS = {HashJoin: "Hash join", NestedLoop: "Nested loop",
         LookupJoin: "Lookup join"}


def label(node):
    if isinstance(node, TableScan):
        return f"Table scan on {node.table.name}"
    if isinstance(node, IndexScan):
        return f"Index scan on {node.table.name} using {node.index.name}"
    if isinstance(node, Filter):
        return f"Filter: {node.text}"
    if type(node) in JOINS:
        text = JOINS[type(node)] + (" (left)" if node.outer else "")
        if isinstance(node, LookupJoin):
            text += f" on {node.table.name} using {node.index.name}"
        return text + (f": {node.text}" if node.text else "")
    return type(node).__name__


def explain(node, measured=False, depth=0):
    line = "   " * depth + ("-> " if depth else "") + label(node)
    if node.guess is not None:
        line += f"  (guess {node.guess:.0f} rows, cost {node.cost:.0f})"
    if measured:
        line += f"  (found {node.found}, {node.seconds * 1000:.1f} ms)"
    yield line
    for child in (node.source, node.right):
        if child:
            yield from explain(child, measured, depth + 1)


def measure(node):
    """Make a step count its rows and the time until they are there."""
    plain = node.rows

    def rows():
        source = iter(plain())
        while True:
            start = time.perf_counter()
            row = next(source, None)
            node.seconds += time.perf_counter() - start
            if row is None:
                return
            node.found += 1
            yield row

    node.rows = rows
    for child in (node.source, node.right):
        if child:
            measure(child)
```

The time of a step includes the steps below it, since it waits for them.

```python replace sql.py Explain
@dataclass
class Explain:
    query: object
    analyze: bool = False          # run it too


@dataclass
class Analyze:
    table: str = None              # or all of them
```

```python replace sql.py Parser.parse_explain
    def parse_explain(self):
        analyze = bool(self.accept("analyze"))
        return Explain(self.statement(), analyze)

    def parse_analyze(self):
        if self.tokens[self.at].kind in ("word", "name"):
            return Analyze(self.name())
        return Analyze()
```

```python replace database.py Database.run_explain
    def run_explain(self, statement):
        if not isinstance(statement.query, Select):
            raise DatabaseError("0A000", "EXPLAIN only knows SELECT")
        node, _ = self.plan(statement.query)
        if statement.analyze:
            measure(node)
            for _ in node.rows():
                pass
        return Result("EXPLAIN", [("QUERY PLAN", TEXT)],
                      [(line,) for line in explain(node, statement.analyze)])

    def run_analyze(self, statement):
        tables = ([self.catalog.table(statement.table)] if statement.table
                  else list(self.catalog.tables.values()))
        for table in tables:
            self.catalog.analyze(table, list(table.scan()))
        return Result("ANALYZE")
```

```python imports database.py
from explain import measure
```

## See it work

Make a larger shop, with 200 concerts and 20,000 orders.

```
nightowl=> CREATE TABLE concerts (id integer PRIMARY KEY, band text, hall text);
CREATE TABLE
nightowl=> INSERT INTO concerts SELECT n, 'Band ' || n, 'Hall ' || n % 10 FROM generate_series(1, 200) AS n;
INSERT 0 200
nightowl=> CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer, buyer text, price integer);
CREATE TABLE
nightowl=> INSERT INTO orders SELECT n, 1 + n * 7919 % 200, 'Buyer ' || n, n * 7919 % 10000 FROM generate_series(1, 20000) AS n;
INSERT 0 20000
nightowl=> CREATE INDEX ON orders (price);
CREATE INDEX
nightowl=> CREATE INDEX ON orders (concert_id);
CREATE INDEX
nightowl=> ANALYZE;
ANALYZE
nightowl=> EXPLAIN SELECT * FROM orders WHERE price < 100;
                                    QUERY PLAN
-----------------------------------------------------------------------------------
 Project
    -> Filter: price < 100  (guess 392 rows, cost 1236)
       -> Index scan on orders using orders_price_idx  (guess 392 rows, cost 1196)
(3 rows)

nightowl=> EXPLAIN SELECT * FROM orders WHERE price > 2000;
                          QUERY PLAN
---------------------------------------------------------------
 Project
    -> Filter: price > 2000  (guess 15686 rows, cost 22000)
       -> Table scan on orders  (guess 20000 rows, cost 20000)
(3 rows)

nightowl=> EXPLAIN SELECT o.buyer FROM orders o JOIN concerts c ON o.concert_id = c.id WHERE c.id = 17;
                                                QUERY PLAN
----------------------------------------------------------------------------------------------------------
 Project
    -> Lookup join on orders using orders_concert_id_idx: o.concert_id = c.id  (guess 100 rows, cost 343)
       -> Filter: c.id = 17  (guess 1 rows, cost 23)
          -> Index scan on concerts using concerts_pkey  (guess 1 rows, cost 23)
(4 rows)

nightowl=> EXPLAIN SELECT o.buyer FROM orders o JOIN concerts c ON o.concert_id = c.id WHERE o.price > 2000;
                              QUERY PLAN
----------------------------------------------------------------------
 Project
    -> Hash join: o.concert_id = c.id  (guess 15686 rows, cost 27006)
       -> Filter: o.price > 2000  (guess 15686 rows, cost 22000)
          -> Table scan on orders  (guess 20000 rows, cost 20000)
       -> Table scan on concerts  (guess 200 rows, cost 200)
(5 rows)
```

The same query gets a different plan when a number in it changes. Now compare with reality. This is from my laptop, and your times will differ:

```text
nightowl=> EXPLAIN ANALYZE SELECT o.buyer FROM orders o JOIN concerts c ON o.concert_id = c.id WHERE c.hall = 'Hall 3' AND o.price < 500;
                                                  QUERY PLAN
-------------------------------------------------------------------------------------------------------------
 Project  (found 100, 9.0 ms)
    -> Hash join: o.concert_id = c.id  (guess 118 rows, cost 4250)  (found 100, 8.9 ms)
       -> Filter: o.price < 500  (guess 1176 rows, cost 3667)  (found 1000, 6.7 ms)
          -> Index scan on orders using orders_price_idx  (guess 1176 rows, cost 3549)  (found 1000, 5.0 ms)
       -> Filter: c.hall = 'Hall 3'  (guess 20 rows, cost 220)  (found 20, 0.9 ms)
          -> Table scan on concerts  (guess 200 rows, cost 200)  (found 200, 0.5 ms)
(6 rows)
```

The guesses are not exact, and they are close enough to choose well.

```
python check.py 8
```

## Common traps

> **Statistics that are out of date.** After a large import, the summary still describes the old table. If a plan looks absurd, run `ANALYZE` first. PostgreSQL does it by itself after a while, and in chapter 12 so will yours.

> **A function around the column.** `WHERE lower(buyer) = 'ana'` cannot use an index on `buyer`. The index is sorted by `buyer`, and nobody knows where the lower-case version would be.

> **Trusting the cost.** A cost of 5,000 is not a time. It only makes sense in comparison with the cost of another plan for the same query.

## How PostgreSQL does it

- **A sample.** PostgreSQL's `ANALYZE` looks at 30,000 random rows and not at all of them, however large the table is. Yours reads everything.
- **Other prices.** By default, PostgreSQL assumes that a random page costs four times as much as the next one in a row. This fitted spinning disks. On fast disks people lower the number, which is called `random_page_cost`.
- **Something in between.** For a medium number of rows, PostgreSQL collects the addresses first, sorts them by page and then reads each page once. This is a *bitmap scan*. Yours can only choose between the two extremes.
- **Many tables.** The method from step 5 is in PostgreSQL too, and it looks at more shapes of join trees than yours. From 12 tables on, PostgreSQL switches to a method that tries random orders, because the exact one takes too long.

## Say it out loud

**In:** A query is slow although there is an index on the column. What could be the reason?

**Out:** The planner may have decided against the index on purpose, because a large part of the rows matches and reading the table is cheaper. Or its guess is wrong, because the statistics are old or because two conditions depend on each other. `EXPLAIN ANALYZE` shows the guessed and the real number of rows side by side. Another reason is that the condition uses a function of the column, so the index does not fit.

## Test yourself

<details><summary>A column has 1,000 rows and 4 different values, equally common. How many rows does the planner expect for <code>x = 3</code>?</summary>

250. All four values are in the list of common values, each with a quarter of the rows.
</details>

<details><summary>Why is a histogram with parts of equal <em>count</em> better than one with parts of equal <em>width</em>?</summary>

If most prices lie between 20 and 60, equal widths would put nearly all rows into one or two parts. With equal counts, every part is equally precise in terms of rows.
</details>

<details><summary>The planner guesses 10 rows, and there are 100,000. What can go wrong?</summary>

It may pick a nested loop or an index, which are ideal for 10 rows and terrible for 100,000. Guessing too low is usually worse than guessing too high.
</details>
