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
