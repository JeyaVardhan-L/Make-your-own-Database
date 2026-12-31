# 5. Run a query

Build small steps that hand rows to each other, and answer the owner's first real question.

"How much did we sell per concert, best one first?" the owner asks. Your database can filter rows and calculate with them, one row at a time. This question needs more. Rows have to be collected in groups, added up and sorted.

You could write one large function for all of that. It would have to deal with every combination: with groups or without, sorted or not, with a limit or without. There is a better way.

## Steps that pull

Build each ability as a separate step. One step reads a table. One lets only certain rows pass. One groups, one sorts, one stops after ten rows. A query is a chain of such steps, and each step gets its rows from the one below.

Who moves the rows along? The step at the top asks the one below for a row. That one asks the next, down to the table. So rows are *pulled*, one at a time, and only when somebody wants them.

[Figure: Rows on request](https://jeyavardhan-l.github.io/Make-your-own-Database/run.html#pull) Ask for one row after another. Watch how many rows the bottom step has to read, and what happens when the limit is reached.

This has two advantages. No step needs all rows in memory if it can work on them one by one. And when the top step has enough, everything below stops as well.

Python has the right tool for this built in: a generator. `yield` hands over one row and waits until somebody asks for the next.

## Step 1: the simple steps

```python new nodes.py
"""The runner: small steps that pull rows from one another."""
import heapq


class Node:
    """One step. `columns` describes its rows, `source` is the step below."""
    columns = ()
    source = None
    right = None                   # joins have two steps below them

    def rows(self):
        raise NotImplementedError


class OneRow(Node):
    """For a SELECT without a table."""

    def rows(self):
        yield ()


class TableScan(Node):
    def __init__(self, table, alias):
        self.table, self.columns = table, table.columns(alias)

    def rows(self):
        return self.table.scan()


class Filter(Node):
    def __init__(self, source, condition):
        self.source, self.columns = source, source.columns
        self.condition = condition

    def rows(self):
        for row in self.source.rows():
            if self.condition(row) is True:
                yield row


class Project(Node):
    """Calculates the values that were asked for."""

    def __init__(self, source, outputs, columns):
        self.source, self.outputs, self.columns = source, outputs, columns

    def rows(self):
        for row in self.source.rows():
            yield tuple([output(row) for output in self.outputs])


class Limit(Node):
    def __init__(self, source, count, skip):
        self.source, self.columns = source, source.columns
        self.count, self.skip = count, skip

    def rows(self):
        if self.count == 0:
            return
        for n, row in enumerate(self.source.rows(), 1):
            if n > self.skip:
                yield row
            if self.count is not None and n == self.skip + self.count:
                return


class Distinct(Node):
    def __init__(self, source):
        self.source, self.columns = source, source.columns

    def rows(self):
        seen = set()
        for row in self.source.rows():
            if row not in seen:
                seen.add(row)
                yield row
```

`Limit` stops right after its last row. It does not ask for one more just to find out that it is finished.

## Step 2: sort

Sorting is different. The smallest row might come last, so this step has to pull everything before it can hand over anything.

```python add nodes.py
class Sort(Node):
    """`keys` holds a function and a direction for each part of the order."""

    def __init__(self, source, keys, limit=None):
        self.source, self.columns = source, source.columns
        self.keys, self.limit = keys, limit

    def rows(self):
        down = self.keys[0][1]
        if self.limit is not None and all(d == down for _, d in self.keys):
            best = heapq.nlargest if down else heapq.nsmallest
            return iter(best(self.limit, self.source.rows(), self.all_keys))
        rows = list(self.source.rows())
        for run, down in reversed(self.keys):
            rows.sort(key=lambda row: null_last(run(row)), reverse=down)
        return iter(rows)

    def all_keys(self, row):
        return [null_last(run(row)) for run, _ in self.keys]


def null_last(value):
    """NULL cannot be compared. Treat it as larger than everything."""
    return (value is None, value)
```

Sorting by two things works from back to front: first by the less important one, then by the more important one. Python's `sort` keeps rows with equal keys in their old order, so the first round is not lost.

If only the ten best rows are wanted, there is no need to sort everything. `heapq` keeps the best ten seen so far and forgets the rest.

## Step 3: groups

[Figure: Sales per concert](https://jeyavardhan-l.github.io/Make-your-own-Database/run.html#groups) Send in one order after another. Every group keeps only a few numbers, however many orders it gets.

You do not have to keep the orders of a group to add them up. A running total is enough. Every function has a small state, a step that takes in one more value, and a finish.

```python add nodes.py
AGGREGATES = {                     # name: what to do with one more value
    "count": lambda state, value: (state or 0) + 1,
    "sum": lambda state, value: value if state is None else state + value,
    "min": lambda state, value: value if state is None else min(state, value),
    "max": lambda state, value: value if state is None else max(state, value),
    "avg": lambda state, value: (value, 1) if state is None
    else (state[0] + value, state[1] + 1),
}


def finish(name, state):
    if name == "count":
        return state or 0
    if name == "avg" and state:
        return state[0] / state[1]
    return state


class Aggregate(Node):
    """`groups` are functions, `calls` pairs of a name and a function."""

    def __init__(self, source, groups, calls, columns):
        self.source, self.groups = source, groups
        self.calls, self.columns = calls, columns

    def rows(self):
        found = {}                 # the values of a group -> its states
        if not self.groups:
            found[()] = [None] * len(self.calls)    # one group, even if empty
        for row in self.source.rows():
            key = tuple([group(row) for group in self.groups])
            states = found.get(key)
            if states is None:
                states = found[key] = [None] * len(self.calls)
            for i, (name, value) in enumerate(self.calls):
                value = value(row)
                if value is not None:
                    states[i] = AGGREGATES[name](states[i], value)
        for key, states in found.items():
            yield key + tuple([finish(name, state) for (name, _), state
                               in zip(self.calls, states)])
```

NULL values are skipped. The average of 10, 20 and NULL is 15, because the missing one is not a zero.

A question without groups, such as `SELECT count(*) FROM orders`, always gets one row, even when the table is empty.

## Step 4: more SQL

The parser has to learn the new words. Replace `Select` and the method that reads it:

```python replace sql.py Select
class From(NamedTuple):
    """A table in a query, and the name it goes by there."""
    table: str
    alias: str


class Order(NamedTuple):
    tree: object
    down: bool                     # DESC


@dataclass
class Select:
    items: list
    tables: list
    where: object = None
    groups: list = ()
    having: object = None
    order: list = ()
    limit: int = None
    skip: int = 0                  # OFFSET
    distinct: bool = False
```

```python replace sql.py Parser.parse_select
    def parse_select(self):
        distinct = bool(self.accept("distinct"))
        select = Select(self.list_of(self.item), [], distinct=distinct)
        if self.accept("from"):
            select.tables = self.tables()
        if self.accept("where"):
            select.where = self.expression()
        if self.accept("group"):
            self.expect("by")
            select.groups = self.list_of(self.expression)
        if self.accept("having"):
            select.having = self.expression()
        if self.accept("order"):
            self.expect("by")
            select.order = self.list_of(self.order)
        if self.accept("limit"):
            select.limit = self.whole_number()
        if self.accept("offset"):
            select.skip = self.whole_number()
        return select

    def tables(self):
        return [self.source()]

    def source(self):
        name = self.name()
        token = self.tokens[self.at]
        if self.accept("as") or token.kind == "name" or (
                token.kind == "word" and token.value not in RESERVED):
            return From(name, self.name())
        return From(name, name)

    def order(self):
        tree = self.expression()
        return Order(tree, self.accept("asc", "desc") == "desc")

    def whole_number(self):
        token = self.tokens[self.at]
        if token.kind != "number" or not token.value.isdigit():
            self.wrong()
        self.at += 1
        return int(token.value)
```

After grouping, a row looks different. It no longer has a buyer or a price. It has the values of the group and the results. An expression that comes later has to point into this new row. For that, trees get one more kind of node, and a helper that makes a changed copy of a tree:

```python add sql.py
@dataclass(frozen=True)
class Slot:
    """Value number `index` of a row, whatever it is called."""
    index: int
    type: Type
    name: str


def change(tree, step):
    """A copy of a tree. `step` gives a new part, or None to go on."""
    new = step(tree)
    if new is not None:
        return new
    if isinstance(tree, Call):
        return Call(tree.name, tuple(change(arg, step) for arg in tree.args))
    if isinstance(tree, Cast):
        return Cast(change(tree.value, step), tree.type)
    return tree


def parts(tree):
    """Every node of a tree."""
    yield tree
    for part in (tree.args if isinstance(tree, Call)
                 else [tree.value] if isinstance(tree, Cast) else ()):
        yield from parts(part)
```

```python inside expressions.py Compiler
    def compile_slot(self, tree):
        return Typed(operator.itemgetter(tree.index), tree.type)

    def slot(self, tree):
        """For `change`: turn each column into its position in the row."""
        if isinstance(tree, Column):
            index = self.compile_column(tree).run(range(len(self.columns)))
            return Slot(index, self.columns[index].type, tree.name)
```

```python imports expressions.py
from sql import Column, Slot
```

The line with `range` is a small trick. It gives the compiled column a "row" that contains 0, 1, 2 and so on, so the value that comes out is the position.

## Step 5: the planner

Something has to turn the tree of a query into a chain of steps. That is the job of the *planner*. For now it always follows the same recipe. From the next chapter on it will have choices to make.

The order of the steps is the order in which SQL works, and it is not the order in which you write a query:

1. `FROM` reads the rows.
2. `WHERE` filters them.
3. `GROUP BY` groups them, and `HAVING` filters the groups.
4. `SELECT` calculates the values.
5. `DISTINCT`, `ORDER BY` and `LIMIT` finish the result.

This explains a common surprise. `WHERE` cannot use `sum(price)`, because the groups do not exist yet when `WHERE` runs.

```python new planner.py
"""The planner: from the tree of a query to steps that find the answer."""
from errors import DatabaseError
from expressions import Compiler, Typed, Visible
from nodes import (AGGREGATES, Aggregate, Distinct, Filter, Limit, OneRow,
                   Project, Sort, TableScan)
from sql import (Call, Column, Constant, Item, Slot, Star, change, parts,
                 title)
from values import (BIGINT, DOUBLE, INTEGER, NUMBERS, TEXT, UNKNOWN)


class Planner:
    def __init__(self, catalog):
        self.catalog = catalog

    def select(self, select):
        """Give the top step and the names and types of the result."""
        node = self.read(select)
        items = expand(select.items, node.columns)
        order = [entry._replace(tree=self.meant(entry.tree, items))
                 for entry in select.order]
        calls = [part for tree in [item.tree for item in items]
                 + [entry.tree for entry in order] + [select.having]
                 for part in parts(tree) if is_aggregate(part)]
        if select.groups or select.having or calls:
            node, replace = self.group(select, node, items, calls)
            items = [Item(replace(item.tree), item.name) for item in items]
            order = [entry._replace(tree=replace(entry.tree))
                     for entry in order]
        return self.finish(select, node, items, order)

    def read(self, select):
        """The rows of the tables that satisfy WHERE."""
        if not select.tables:
            node = OneRow()
        else:
            source, = select.tables
            node = TableScan(self.catalog.table(source.table), source.alias)
        if select.where:
            if any(is_aggregate(part) for part in parts(select.where)):
                raise DatabaseError("42803", "aggregate functions are not "
                                    "allowed in WHERE")
            test = Compiler(node.columns).condition(select.where, "WHERE")
            node = Filter(node, test)
        return node

    def finish(self, select, node, items, order):
        compiler = Compiler(node.columns)
        outputs = [compiler.compile(item.tree) for item in items]
        columns = [Visible(None, item.name,
                           TEXT if output.type == UNKNOWN else output.type)
                   for item, output in zip(items, outputs)]
        project = Project(node, [output.run for output in outputs], columns)
        most = (None if select.limit is None else select.limit + select.skip)
        if select.distinct:
            node = Distinct(project)
            if order:
                keys = [self.same_item(entry, items, columns)
                        for entry in order]
                node = Sort(node, keys, most)
        else:
            if order:
                project.source = Sort(node, [
                    (compiler.compile(entry.tree).run, entry.down)
                    for entry in order], most)
            node = project
        if select.limit is not None or select.skip:
            node = Limit(node, select.limit, select.skip)
        return node, [(column.name, column.type) for column in columns]

    def same_item(self, entry, items, columns):
        """With DISTINCT, only the values that are shown can sort."""
        for i, item in enumerate(items):
            if item.tree == entry.tree:
                return lambda row: row[i], entry.down
        raise DatabaseError("42P10", "for SELECT DISTINCT, ORDER BY "
                            "expressions must appear in select list")
```

Sorting happens before the values are calculated, so that `SELECT buyer FROM orders ORDER BY price` works although the result has no price. Only `DISTINCT` needs it the other way round.

> **Trap.** `return lambda row: row[i], entry.down` works here, because the function returns at once and `i` stays as it is. Create several such functions inside one running loop, and all of them see the last `i`.

People also write `ORDER BY 2` for the second column, or use a name they gave in the query:

```python inside planner.py Planner
    def meant(self, tree, items, own_names=True):
        """ORDER BY 2 and ORDER BY total point to something selected."""
        if isinstance(tree, Constant) and tree.type == INTEGER:
            if not 1 <= tree.value <= len(items):
                raise DatabaseError("42P10", f"position {tree.value} is not "
                                    "in select list")
            return items[tree.value - 1].tree
        if own_names and isinstance(tree, Column) and tree.table is None:
            for item in items:
                if item.name == tree.name:
                    return item.tree
        return tree

    def group(self, select, node, items, calls):
        """Add the grouping step. Also give a function that makes a tree
        point to the new rows."""
        compiler = Compiler(node.columns)
        known = [column.name for column in node.columns]
        groups = [change(self.meant(tree, items, not (
                      isinstance(tree, Column) and tree.name in known)),
                         compiler.slot) for tree in select.groups]
        calls = [change(call, compiler.slot) for call in calls]
        calls = list(dict.fromkeys(calls))         # each one only once
        keys = [compiler.compile(tree) for tree in groups]
        values = [compile_aggregate(compiler, call) for call in calls]
        columns = [Visible(None, title(tree), typed.type)
                   for tree, typed in zip(groups + calls, keys + values)]
        new = {tree: Slot(i, column.type, column.name)
               for i, (tree, column) in enumerate(zip(groups + calls,
                                                      columns))}

        def step(part):
            if part in new:
                return new[part]
            if isinstance(part, Slot):
                raise DatabaseError(
                    "42803", f'column "{part.name}" must appear in the GROUP '
                    "BY clause or be used in an aggregate function")

        def replace(tree):
            return change(change(tree, compiler.slot), step)

        node = Aggregate(node, [key.run for key in keys], [
            (call.name, value.run) for call, value in zip(calls, values)],
            columns)
        if select.having:
            test = Compiler(columns).condition(
                replace(select.having), "HAVING")
            node = Filter(node, test)
        return node, replace
```

`replace` is the heart of it. In `sum(price) / 100`, it finds `sum(price)` in the list of things that the grouping step has calculated and puts a slot there. If it meets a column that is neither grouped nor inside a function, the question has no clear answer. Which buyer should be shown for a group with fifty buyers?

```python add planner.py
def is_aggregate(tree):
    return isinstance(tree, Call) and tree.name in AGGREGATES


def compile_aggregate(compiler, call):
    """What the function reads from each row, and the type of its result."""
    if call.args == (Star(),) and call.name == "count":
        return Typed(lambda row: 1, BIGINT)
    if len(call.args) != 1 or isinstance(call.args[0], Star):
        compiler.no_such(call.name, [])
    typed = compiler.compile(call.args[0])
    if call.name == "count":
        return Typed(typed.run, BIGINT)
    if call.name in ("sum", "avg"):
        if typed.type not in NUMBERS:
            compiler.no_such(call.name, [typed])
        if call.name == "avg" or typed.type == DOUBLE:
            return Typed(typed.run, DOUBLE)
        return Typed(typed.run, BIGINT)
    return typed


def expand(items, columns):
    """Replace * by the columns it stands for."""
    found = []
    for item in items:
        if isinstance(item.tree, Star):
            found += [Item(Column(c.name, c.table), c.name)
                      for c in columns if not c.hidden]
        else:
            found.append(item)
    if not found:
        raise DatabaseError("42601", "SELECT * needs a table")
    return found
```

## Step 6: use it

`run_select` gets much shorter. `expand` and `header` in `database.py` are not needed any more, and you can delete them.

```python replace database.py Database.run_select
    def plan(self, select):
        """The top step, and the names and types of the result."""
        return Planner(self.catalog).select(select)

    def run_select(self, select):
        node, header = self.plan(select)
        rows = list(node.rows())
        return Result(f"SELECT {len(rows)}", header, rows)
```

```python imports database.py
from planner import Planner
```

## See it work

If you still have the `orders` table from the last chapter, remove it first with `DROP TABLE orders;`.

```
nightowl=> CREATE TABLE orders (id integer, concert text, buyer text, seats integer, price integer);
CREATE TABLE
nightowl=> INSERT INTO orders VALUES (1, 'Rain Trio', 'Ana', 2, 4500), (2, 'Low Tide', 'Bo', 1, 3200), (3, 'Rain Trio', 'Cy', 4, 4500), (4, 'Brass Night', 'Dee', 2, 2800), (5, 'Low Tide', 'Ana', 3, 3200);
INSERT 0 5
nightowl=> SELECT concert, sum(seats) AS seats, sum(seats * price) / 100 AS euros
nightowl-> FROM orders GROUP BY concert ORDER BY euros DESC;
   concert   | seats | euros
-------------+-------+-------
 Rain Trio   |     6 |   270
 Low Tide    |     4 |   128
 Brass Night |     2 |    56
(3 rows)

nightowl=> SELECT concert, count(*) FROM orders GROUP BY concert HAVING count(*) > 1 ORDER BY concert;
  concert  | count
-----------+-------
 Low Tide  |     2
 Rain Trio |     2
(2 rows)

nightowl=> SELECT buyer, concert FROM orders ORDER BY price DESC, buyer LIMIT 2;
 buyer |  concert
-------+-----------
 Ana   | Rain Trio
 Cy    | Rain Trio
(2 rows)

nightowl=> SELECT concert, buyer FROM orders GROUP BY concert;
ERROR:  column "buyer" must appear in the GROUP BY clause or be used in an aggregate function
```

The owner has an answer, and nobody had to write Python for it.

```
python check.py 5
```

## Common traps

> **Sorting NULL.** Python refuses to compare `None` with a number. The pair `(value is None, value)` solves that, since `False` comes before `True`, and two missing values are equal at the first part already.

> **An empty table.** `sum` of no rows is NULL and `count` of no rows is 0. If your sum starts at 0, it gives a wrong answer that looks right.

> **Adding a filter after the limit.** If the steps are chained in the wrong order, `WHERE` with `LIMIT 10` finds the first ten rows and then throws some of them away.

## How PostgreSQL does it

- **The same pull model.** Every step in PostgreSQL's executor has a function that returns the next row. Newer analytic databases pass a whole batch of values at once, which suits modern processors better.
- **More than memory.** When a sort or a grouping needs too much memory, PostgreSQL writes parts to temporary files and merges them later. The setting is called `work_mem`. Yours keeps everything in memory.
- **Sorting text.** PostgreSQL can sort text by the rules of a language. Yours sorts by character codes, so `Zoë` comes before `ana`. PostgreSQL calls that the `C` collation.
- **Exact averages.** `avg` of whole numbers is an exact `numeric` in PostgreSQL. Yours is a `double precision`.

## Say it out loud

**In:** What does it mean that a query runs in a pull model, and why is that useful?

**Out:** The plan is a tree of steps, and each step asks the one below for its next row. Rows flow one at a time and only on request. Most steps need hardly any memory, and a `LIMIT` ends the work early, because nobody asks for more. Sorting and grouping are the exceptions. They have to read all of their input first.

## Test yourself

<details><summary>Which steps can hand over their first row before they have seen all of their input?</summary>

Filter, project, limit, distinct and the table scan. Sort and aggregate cannot. The last row they read might change the first one they give.
</details>

<details><summary>Why may <code>ORDER BY</code> use a name from the <code>SELECT</code> list, while <code>WHERE</code> may not?</summary>

`WHERE` runs first, when the selected values are not calculated yet. `ORDER BY` runs near the end.
</details>

<details><summary>What does <code>SELECT count(price) FROM orders</code> count?</summary>

The orders whose price is not NULL. `count(*)` counts all rows.
</details>
