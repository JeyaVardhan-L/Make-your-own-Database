"""Statistics about tables, and guesses that are based on them."""
from bisect import bisect_left, bisect_right
from collections import Counter

from access import comparisons
from expressions import Compiler
from sql import Call, Column, Constant
from values import TEXT, from_text, to_text
from values import is_vector

PARTS = 50                         # how finely a histogram cuts


def analyze(table, rows):
    """Yield a summary of each column."""
    for i, field in enumerate(table.fields):
        if is_vector(field.type):
            continue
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
