"""The planner: from the tree of a query to steps that find the answer."""
from errors import DatabaseError
from expressions import Compiler, Typed, Visible
from nodes import (AGGREGATES, Aggregate, Distinct, Filter, Limit, OneRow,
                   Project, Sort, TableScan)
from sql import (Call, Column, Constant, Item, Slot, Star, change, parts,
                 title)
from values import (BIGINT, DOUBLE, INTEGER, NUMBERS, TEXT, UNKNOWN)
from access import comparisons, split_and, stretch
from nodes import IndexScan, Series
from sql import show
from nodes import HashJoin, NestedLoop
from itertools import combinations

from nodes import LookupJoin
from stats import Guess
from sql import Select
from nodes import LockRows
from sql import TRUE
from nodes import GraphScan
import dataclasses
from nodes import Fusion, WordScan


class Planner:
    def __init__(self, catalog, settings=None, rule=None):
        self.catalog, self.settings = catalog, settings
        self.rule = rule or (lambda table, alias: None)

    def guard(self, select):
        """The same query, about the rows that the user may see."""
        tables, rules = [], []
        for source in select.tables:
            rule = None if source.args is not None else self.rule(
                self.catalog.table(source.table), source.alias)
            if rule and source.left:
                source = source._replace(on=and_all([rule, source.on]))
            elif rule:
                rules.append(rule)
            tables.append(source)
        if select.where:
            rules.append(select.where)
        return dataclasses.replace(select, tables=tables,
                                   where=and_all(rules))

    def select(self, select):
        """Give the top step and the names and types of the result."""
        self.all_columns = []
        select = self.guard(select)
        node = self.read(select)
        items = expand(select.items, self.all_columns)
        order = [entry._replace(tree=self.meant(entry.tree, items))
                 for entry in select.order]
        calls = [part for tree in [item.tree for item in items]
                 + [entry.tree for entry in order] + [select.having]
                 for part in parts(tree) if is_aggregate(part)]
        grouped = bool(select.groups or select.having or calls)
        if select.lock:
            node = self.locked(select, node, grouped)
        if grouped:
            node, replace = self.group(select, node, items, calls)
            items = [Item(replace(item.tree), item.name) for item in items]
            order = [entry._replace(tree=replace(entry.tree))
                     for entry in order]
        else:
            node, order = self.ranked(select, node, order)
        return self.finish(select, node, items, order)

    def locked(self, select, node, grouped):
        if grouped or select.distinct or len(select.tables) != 1 or (
                select.tables[0].args is not None):
            raise DatabaseError("0A000", "FOR UPDATE only works for the "
                                "rows of a single table")
        test = Compiler(node.columns).condition(
            select.where or TRUE, "WHERE")
        return LockRows(node, self.catalog.table(select.tables[0].table),
                        test)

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

    def columns(self, source):
        if source.args is not None:
            return Series(source).columns
        return self.catalog.table(source.table).columns(source.alias)

    def needs(self, tree):
        """The names of the tables that an expression uses."""
        compiler = Compiler(self.all_columns)
        return {self.all_columns[compiler.slot(part).index].table
                for part in parts(tree) if isinstance(part, Column)}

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

    def targets(self, source, where):
        """The rows that UPDATE or DELETE is about, and the condition."""
        select = self.guard(Select([], [source], where))
        return self.read(select), select.where

    def ranked(self, select, node, order):
        """ORDER BY … LIMIT: does an index have the rows in this order?"""
        source = select.tables[0] if len(select.tables) == 1 else None
        name = getattr(order[0].tree, "name", "") if order else ""
        if (source is None or source.args is not None or select.lock
                or select.distinct or select.limit is None
                or len(order) != 1 or order[0].down):
            if name == "rrf":
                raise DatabaseError("0A000", "rrf only works in SELECT … "
                                    "ORDER BY rrf(…) LIMIT …")
            return node, order
        way = {"<@>": self.by_words, "rrf": self.by_both}.get(
            name, self.by_graph)
        better = way(select, source, node, order[0].tree)
        return (better, []) if better else (node, order)

    def by_graph(self, select, source, node, tree):
        """A walk through a graph, if this is cheaper than sorting."""
        table = self.catalog.table(source.table)
        conditions = split_and(select.where)
        rows, _ = table.size()
        share = max(self.guess.share(conditions), 1 / max(rows, 1))
        need = select.limit + select.skip
        width = max(self.settings["hnsw.ef_search"], need)
        cost = SEARCH + min(width / share, rows) * HOP + need * FETCH
        if cost >= node.cost + node.guess * DISTANCE:
            return None
        for index in table.indexes:
            point = index.method == "hnsw" and index.goal(tree)
            if point:
                columns = table.columns(source.alias)
                test = Compiler(columns).condition(
                    and_all(conditions) or TRUE, "WHERE")
                node = price(GraphScan(table, source.alias, index, point,
                                       width, test), need, cost)
                return self.filter(node, conditions, need)

    def by_words(self, select, source, node, tree, rest=True):
        """The rows with the most points for some words."""
        compiler = Compiler(self.all_columns)
        index, _, text = compiler.word_index(tree)
        if text is None:
            return None
        table = self.catalog.table(source.table)
        conditions = split_and(select.where)
        rows, _ = table.size()
        share = max(self.guess.share(conditions), 1 / max(rows, 1))
        need = min((select.limit + select.skip) / share, rows)
        scan = WordScan(table, source.alias, index, text, rest)
        return self.filter(price(scan, need, SEARCH + need * FETCH),
                           conditions)

    def by_both(self, select, source, node, tree):
        """The best rows of two rankings, merged by their places."""
        if len(tree.args) != 2:
            raise DatabaseError("42883", "rrf needs two rankings")
        depth = max(DEPTH, select.limit + select.skip)
        part = dataclasses.replace(select, limit=depth, skip=0)
        ways = []
        for ranking in tree.args:
            if getattr(ranking, "name", "") == "<@>":
                way = self.by_words(part, source, None, ranking, rest=False)
                if not way:
                    raise DatabaseError("22004", "the words are NULL")
            else:
                node = self.read(select)
                way = self.by_graph(part, source, node, ranking) or price(
                    Sort(node, [(Compiler(node.columns).compile(ranking).run,
                                 False)], depth), node.guess, node.cost)
            ways.append(price(Limit(way, depth, 0), depth, way.cost))
        at = len(self.catalog.table(source.table).fields)
        return price(Fusion(*ways, at), depth, ways[0].cost + ways[1].cost)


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


def and_all(conditions):
    """The opposite of split_and. The order stays as it is."""
    if len(conditions) < 2:
        return conditions[0] if conditions else None
    return Call("AND", tuple(conditions))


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


DISTANCE = 1.0                     # calculate one distance and sort
HOP = 6.0                          # make a walk wider by one


DEPTH = 40                         # how many rows of a ranking are merged
