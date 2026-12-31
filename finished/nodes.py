"""The runner: small steps that pull rows from one another."""
import heapq

from errors import DatabaseError
from expressions import Compiler, Visible
from values import INTEGER
from index import AFTER
from values import sort_key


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


class OneRow(Node):
    """For a SELECT without a table."""

    def rows(self):
        yield ()


class TableScan(Node):
    def __init__(self, table, alias):
        self.table, self.columns = table, table.columns(alias)

    def rows(self):
        return self.table.scan(self.transaction.snapshot)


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


class IndexScan(Node):
    def __init__(self, table, alias, index, low, high):
        self.table, self.columns = table, table.columns(alias)
        self.index, self.low, self.high = index, low, high

    def rows(self):
        for place in self.index.places(self.low, self.high):
            row = self.table.read(place, self.transaction.snapshot)
            if row:
                yield row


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
                    right = self.table.read(place, self.transaction.snapshot)
                    if right and (self.test is None or
                                  self.test(left + right) is True):
                        alone = False
                        yield left + right
            if alone and self.outer:
                yield left + nobody


def attach(node, transaction):
    """Tell every step for whom it works."""
    if transaction.level == "serializable":
        transaction.reads += questions(node)
    steps = [node]
    for step in steps:
        step.transaction = transaction
        below = [child for child in (step.source, step.right) if child]
        if transaction.deadline and not below:
            watch(step)
        steps += below


def watch(node):
    """Look at the clock before each row."""
    plain = node.rows

    def rows():
        for row in plain():
            node.transaction.check_time()
            yield row
    node.rows = rows


class LockRows(Node):
    """Nobody else may change these rows until we are done."""

    def __init__(self, source, table, test):
        self.source, self.columns = source, source.columns
        self.table, self.test = table, test

    def rows(self):
        me = self.transaction
        for row in self.table.claimed(list(self.source.rows()),
                                      self.test, me):
            key = self.table.number, row[len(self.table.fields)]
            if me.manager.locks.get(key) is not me:
                me.mark()
                me.manager.locks[key] = me
                me.locks.append(key)
            yield row


def questions(node, condition=None):
    """What a plan asks: pairs of a table and a condition, or None."""
    if isinstance(node, (TableScan, IndexScan)):
        yield node.table, condition
    if isinstance(node, LookupJoin):
        yield node.table, None     # a whole table, to be safe
    condition = node.condition if isinstance(node, Filter) else None
    for child in (node.source, node.right):
        if child:
            yield from questions(child, condition)


class GraphScan(IndexScan):
    """The rows in the order of their distance from a point."""

    def __init__(self, table, alias, index, point, width, test):
        self.table, self.columns = table, table.columns(alias)
        self.index, self.point, self.width = index, point, width
        self.test = test

    def rows(self):
        graph, found = self.index.graph, {}

        def fits(id):
            self.transaction.check_time()
            rows = [self.table.read(place, self.transaction.snapshot)
                    for place in graph.places(id)]
            found[id] = [row for row in rows
                         if row and self.test(row) is True]
            return bool(found[id])

        for _, id in graph.nearest(self.point, self.width, fits):
            yield from found[id]


class WordScan(IndexScan):
    """The rows in the order of their points for some words."""

    def __init__(self, table, alias, index, text, rest=True):
        self.table, self.columns = table, table.columns(alias)
        self.index, self.text, self.rest = index, text, rest

    def rows(self):
        snapshot, seen = self.transaction.snapshot, set()
        for _, place in self.index.search(self.text):
            seen.add(place)
            row = self.table.read(place, snapshot)
            if row:
                yield row
        if self.rest:              # then those without any of the words
            for row in self.table.scan(snapshot):
                if row[len(self.table.fields)] not in seen:
                    yield row


CLOSE = 60                         # makes the first places more similar


class Fusion(Node):
    """Merges two rankings of rows from the same table."""

    def __init__(self, source, right, at):
        self.source, self.right = source, right
        self.columns, self.at = source.columns, at     # where the ctid is

    def rows(self):
        total, rows = {}, {}
        for ranking in (self.source, self.right):
            for place, row in enumerate(ranking.rows(), 1):
                key = row[self.at]
                total[key] = total.get(key, 0) + 1 / (CLOSE + place)
                rows[key] = row
        for key in sorted(total, key=total.get, reverse=True):
            yield rows[key]
