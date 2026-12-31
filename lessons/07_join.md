# 7. Two tables

Store every fact once, and put the pieces together when somebody asks.

Rain Trio has to move to a bigger hall. The hall is written next to every single order, so somebody changes two hundred rows and misses three. On the evening, a few people stand in front of the wrong door.

The mistake was made much earlier. The hall belongs to the concert and not to the order. So concerts get a table of their own, and an order only stores the number of its concert. Now the hall is written down once.

That leaves a new problem. "Who comes to the Harbour Hall tonight?" needs both tables. Rows that belong together have to find each other. This is called a *join*.

```
SELECT o.buyer, c.hall
FROM orders o JOIN concerts c ON o.concert_id = c.id;
```

## Two ways to match

The simplest way is to take every order and compare it with every concert. It is called a *nested loop*, because it is one loop inside another. It works with any condition. With 200 concerts and 20,000 orders it makes four million comparisons.

If the condition is an equality, there is a much better way. Put all concerts into a dictionary, with the number as the key. Then go through the orders once and look each one up. This is a *hash join*.

[Figure: Find the partner](https://jeyavardhan-l.github.io/Make-your-own-Database/join.html#match) Let both methods join the same rows and compare how much work they do.

A hash join has two parts. In the first it reads one side completely and needs memory for it. In the second it passes the other side through, one row at a time. So it is best to put the smaller table into the dictionary.

## Step 1: two new steps

A joined row is simply the values of both rows, one after the other.

```python add nodes.py
class NestedLoop(Node):
    """Compare every row on the left with every row on the right."""

    def __init__(self, source, right, test, outer=False):
        self.source, self.right = source, right
        self.columns = source.columns + right.columns
        self.test, self.outer = test, outer

    def rows(self):
        inner = list(self.right.rows())
        nobody = (None,) * len(self.right.columns)
        for left in self.source.rows():
            alone = True
            for right in inner:
                row = left + right
                if self.test is None or self.test(row) is True:
                    alone = False
                    yield row
            if alone and self.outer:
                yield left + nobody


class HashJoin(Node):
    """Look up the partners in a dictionary. Needs an equality."""

    def __init__(self, source, right, keys, test, outer=False):
        self.source, self.right = source, right
        self.columns = source.columns + right.columns
        self.keys, self.test, self.outer = keys, test, outer

    def rows(self):
        partners = {}
        for right in self.right.rows():
            key = tuple([b(right) for _, b in self.keys])
            if None not in key:            # NULL is equal to nothing
                partners.setdefault(key, []).append(right)
        nobody = (None,) * len(self.right.columns)
        for left in self.source.rows():
            alone = True
            for right in partners.get(
                    tuple([a(left) for a, _ in self.keys]), ()):
                row = left + right
                if self.test is None or self.test(row) is True:
                    alone = False
                    yield row
            if alone and self.outer:
                yield left + nobody
```

What is `outer` for? An ordinary join drops rows without a partner. A concert that nobody has booked would be missing from the report, although that is exactly the one the owner should hear about. A `LEFT JOIN` keeps every row of the left table and fills the right side with NULL if there is no partner.

## Step 2: read the new words

```python replace sql.py From
class From(NamedTuple):
    """A table in a query, and how it is joined to those before it."""
    table: str
    alias: str
    args: tuple = None             # for generate_series(1, 10)
    left: bool = False             # LEFT JOIN
    on: object = None
```

```python replace sql.py Parser.tables
    def tables(self):
        found = [self.source()]
        while True:
            if self.accept(","):
                found.append(self.source())
            elif self.accept("cross"):
                self.expect("join")
                found.append(self.source())
            elif self.next_is("join", "inner", "left"):
                left = self.accept("inner", "left") == "left"
                if left:
                    self.accept("outer")
                self.expect("join")
                source = self.source()
                self.expect("on")
                found.append(source._replace(
                    left=left, on=self.expression()))
            else:
                break
        names = [source.alias for source in found]
        for name in names:
            if names.count(name) > 1:
                raise DatabaseError("42712", f'table name "{name}" '
                                    "specified more than once")
        return found
```

A comma between two tables is the old way to write a join. The condition then stands in `WHERE`. For the planner that makes no difference, as you will see.

With two tables, people also want `SELECT c.*`, and a wrong table name deserves its own message:

```python replace sql.py Parser.value
    def value(self):
        token = self.tokens[self.at]
        if token.kind == "number":
            self.at += 1
            return self.number(token.value)
        if token.kind == "text":
            self.at += 1
            return Constant(token.value, UNKNOWN)
        if self.accept("null"):
            return NULL
        if word := self.accept("true", "false"):
            return Constant(word == "true", BOOLEAN)
        if self.accept("not"):
            return Call("not", (self.expression(3),))
        if self.accept("-"):
            return Call("minus", (self.expression(10),))
        if self.accept("("):
            tree = self.expression()
            self.expect(")")
            return tree
        name = self.name()
        if self.accept("("):
            return Call(name, self.arguments())
        if self.accept("."):
            return Star(name) if self.accept("*") else Column(
                self.name(), name)
        return Column(name)
```

```python replace expressions.py Compiler.compile_column
    def compile_column(self, tree):
        found = [i for i, column in enumerate(self.columns)
                 if column.name == tree.name
                 and tree.table in (None, column.table)]
        if not found:
            if tree.table and tree.table not in [
                    column.table for column in self.columns]:
                raise DatabaseError("42P01", "missing FROM-clause entry for "
                                    f'table "{tree.table}"')
            raise DatabaseError(
                "42703", f'column "{tree.name}" does not exist')
        if len(found) > 1:
            raise DatabaseError(
                "42702", f'column reference "{tree.name}" is ambiguous')
        return Typed(operator.itemgetter(found[0]),
                     self.columns[found[0]].type)
```

```python replace planner.py expand
def expand(items, columns):
    """Replace * by the columns it stands for."""
    found = []
    for item in items:
        if isinstance(item.tree, Star):
            name = item.tree.table
            if name and name not in [column.table for column in columns]:
                raise DatabaseError("42P01", "missing FROM-clause entry for "
                                    f'table "{name}"')
            found += [Item(Column(c.name, c.table), c.name)
                      for c in columns
                      if not c.hidden and name in (None, c.table)]
        else:
            found.append(item)
    if not found:
        raise DatabaseError("42601", "SELECT * needs a table")
    return found
```

## Step 3: filter early

Take this query:

```
SELECT o.buyer FROM orders o, concerts c
WHERE o.concert_id = c.id AND c.hall = 'Harbour Hall' AND o.price > 4000;
```

It has three conditions. One is about both tables. The other two need only one table each, and they can be checked *before* the join. Then fewer rows have to be matched, and an index may help. Moving conditions down like this is one of the most useful things a planner does.

[Figure: Filter first](https://jeyavardhan-l.github.io/Make-your-own-Database/join.html#early) Move the filters below the join and see how many rows still have to meet.

So the planner has to know which tables each condition needs. It turns every column into its position among all columns, and from the position it can tell the table.

```python replace planner.py Planner.read
    def read(self, select):
        """The rows of the tables that satisfy WHERE."""
        if any(is_aggregate(part) for part in parts(select.where)):
            raise DatabaseError("42803", "aggregate functions are not "
                                "allowed in WHERE")
        if not select.tables:
            return self.filter(OneRow(), split_and(select.where))
        sources = [self.columns(source) for source in select.tables]
        self.all_columns = [c for columns in sources for c in columns]
        todo = split_and(select.where)
        for source in select.tables:
            if source.on and not source.left:
                todo += split_and(source.on)       # the same as in WHERE
        late = {source.alias for source in select.tables if source.left}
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

    def columns(self, source):
        if source.args is not None:
            return Series(source).columns
        return self.catalog.table(source.table).columns(source.alias)

    def needs(self, tree):
        """The names of the tables that an expression uses."""
        compiler = Compiler(self.all_columns)
        return {self.all_columns[compiler.slot(part).index].table
                for part in parts(tree) if isinstance(part, Column)}

    def filter(self, node, conditions):
        if not conditions:
            return node
        tree = and_all(conditions)
        node = Filter(node, Compiler(node.columns).condition(tree, "WHERE"))
        node.text = show(tree)
        return node

    def join(self, node, source, conditions, outer):
        """Add one table to the rows found so far."""
        own = [t for t in conditions if self.needs(t) <= {source.alias}]
        right = self.filter(self.scan(source, own), own)
        rest = [t for t in conditions if t not in own]
        if node is None:
            return right
        columns = node.columns + right.columns
        keys, others = [], []
        for tree in rest:
            pair = self.key_pair(tree, node, right)
            if pair:
                keys.append(pair)
            else:
                others.append(tree)
        test = and_all(others) and Compiler(columns).condition(
            and_all(others), "JOIN/ON")
        if keys:
            join = HashJoin(node, right, keys, test, outer)
        else:
            join = NestedLoop(node, right, test, outer)
        join.text = show(and_all(rest)) if rest else ""
        return join

    def key_pair(self, tree, left, right):
        """For a.x = b.y: one function for each side."""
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
        a, b = compiler.alike("=", [compiler.compile(a),
                                    Compiler(right.columns).compile(b)])
        return a.run, b.run
```

Why does a `LEFT JOIN` get special treatment? Its condition only decides who is a partner. It never removes a row of the left table. If the condition were moved into `WHERE`, the concerts without orders would disappear again.

The same holds the other way round. A condition from `WHERE` on the right table of a `LEFT JOIN` has to wait until the join is done, because only then is it clear which rows have no partner. These are the conditions that touch `late`, and the last line of `read` checks them.

A table can now also be a series, so `scan` gets one more case:

```python replace planner.py Planner.scan
    def scan(self, source, conditions):
        """Take the index that fits best, or read the whole table."""
        if source.args is not None:
            return Series(source)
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

```python imports planner.py
from nodes import HashJoin, NestedLoop
```

```python add planner.py
def and_all(conditions):
    """The opposite of split_and."""
    tree = None
    for part in conditions:
        tree = part if tree is None else Call("and", (tree, part))
    return tree
```

`SELECT *` should show the columns in the order in which the tables were written, so `select` uses the complete list:

```python replace planner.py Planner.select
    def select(self, select):
        """Give the top step and the names and types of the result."""
        self.all_columns = []
        node = self.read(select)
        items = expand(select.items, self.all_columns)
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
```

## Step 4: explain it

A join has two steps below it, so a plan is a real tree now.

```python new explain.py
"""EXPLAIN: a plan as text."""
from nodes import Filter, HashJoin, IndexScan, NestedLoop, TableScan


def label(node):
    if isinstance(node, TableScan):
        return f"Table scan on {node.table.name}"
    if isinstance(node, IndexScan):
        return f"Index scan on {node.table.name} using {node.index.name}"
    if isinstance(node, Filter):
        return f"Filter: {node.text}"
    if isinstance(node, (HashJoin, NestedLoop)):
        name = "Hash join" if isinstance(node, HashJoin) else "Nested loop"
        return (f"{name}{' (left)' if node.outer else ''}"
                f"{': ' if node.text else ''}{node.text}")
    return type(node).__name__


def explain(node, depth=0):
    yield "   " * depth + ("-> " if depth else "") + label(node)
    for child in (node.source, node.right):
        if child:
            yield from explain(child, depth + 1)
```

## See it work

```
nightowl=> CREATE TABLE concerts (id integer PRIMARY KEY, band text, hall text);
CREATE TABLE
nightowl=> CREATE TABLE tickets (id integer PRIMARY KEY, concert_id integer, buyer text, price integer);
CREATE TABLE
nightowl=> INSERT INTO concerts VALUES (1, 'Rain Trio', 'Harbour Hall'), (2, 'Low Tide', 'Old Cinema'), (3, 'Brass Night', 'Harbour Hall');
INSERT 0 3
nightowl=> INSERT INTO tickets VALUES (1, 1, 'Ana', 4500), (2, 2, 'Bo', 3200), (3, 1, 'Cy', 4500), (4, 2, 'Ana', 3200);
INSERT 0 4
nightowl=> SELECT t.buyer, c.band FROM tickets t JOIN concerts c ON t.concert_id = c.id WHERE c.hall = 'Harbour Hall' ORDER BY t.id;
 buyer |   band
-------+-----------
 Ana   | Rain Trio
 Cy    | Rain Trio
(2 rows)

nightowl=> SELECT c.band, count(t.id) AS sold FROM concerts c LEFT JOIN tickets t ON t.concert_id = c.id GROUP BY c.band ORDER BY sold DESC, c.band;
    band     | sold
-------------+------
 Low Tide    |    2
 Rain Trio   |    2
 Brass Night |    0
(3 rows)

nightowl=> EXPLAIN SELECT t.buyer, c.band FROM tickets t JOIN concerts c ON t.concert_id = c.id WHERE c.hall = 'Harbour Hall';
                QUERY PLAN
------------------------------------------
 Project
    -> Hash join: t.concert_id = c.id
       -> Table scan on tickets
       -> Filter: c.hall = 'Harbour Hall'
          -> Table scan on concerts
(5 rows)
```

Brass Night has sold nothing, and it is in the list. `count(t.id)` gives 0 there, because it does not count NULL. `count(*)` would count the row itself and say 1.

```
python check.py 7
```

## Common traps

> **A forgotten condition.** `FROM orders, concerts` without a condition pairs every row with every row. With 20,000 orders and 200 concerts, that is four million rows. If a query runs for ever, look for this first.

> **`WHERE` ruins a `LEFT JOIN`.** With `LEFT JOIN ... WHERE t.price > 0`, rows without a partner are gone again, because NULL is not greater than 0. A condition on the right table belongs into `ON`.

> **NULL as a key.** Two missing concert numbers are not a match. In Python `None == None` is true, so a hash join has to leave them out by itself.

## How PostgreSQL does it

- **A third way.** If both sides are sorted already, PostgreSQL can run through them in parallel like the two halves of a zip. That is a *merge join*. You could add it as another step.
- **Hashing with little memory.** If the smaller side does not fit into memory, PostgreSQL splits both sides into parts by their hash value, writes them to temporary files and joins them part by part. Yours needs the memory.
- **More kinds of joins.** `RIGHT JOIN`, `FULL JOIN`, `USING` and subqueries are missing in your database.
- **Moving conditions down.** PostgreSQL does it by the same rules, and it has many more of them.

## Say it out loud

**In:** When would you choose a nested loop, and when a hash join?

**Out:** A hash join is good for equality when many rows have to be matched. It reads each side once, but it needs memory for one of them. A nested loop works with any condition, for example a range. It is also the better choice when one side has very few rows, above all if the other side has an index to look them up.

## Test yourself

<details><summary>Table A has 1,000 rows and table B has 50. How many comparisons does a nested loop make? How many rows does a hash join read?</summary>

The nested loop makes 50,000 comparisons. The hash join reads 1,050 rows: 50 to fill the dictionary and 1,000 to look up.
</details>

<details><summary>Can a condition from <code>ON</code> always be moved to <code>WHERE</code>?</summary>

For an ordinary join, yes. For a `LEFT JOIN`, no. In `ON` it decides which rows are partners, and in `WHERE` it removes rows from the result.
</details>

<details><summary>Why is it better to put the smaller table into the dictionary?</summary>

The dictionary has to stay in memory during the whole join. The other table passes through row by row and needs hardly any memory.
</details>
