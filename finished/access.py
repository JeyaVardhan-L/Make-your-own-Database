"""Finds out which stretch of an index a condition needs."""
from expressions import Compiler
from index import AFTER
from sql import Call, Column, parts
from values import BIGINT, INTEGER, sort_key
from typing import NamedTuple

MIRROR = {"=": "=", "<": ">", "<=": ">=", ">": "<", ">=": "<=",
          "<>": "<>"}


def split_and(tree):
    """The parts of a condition that all have to be true."""
    if isinstance(tree, Call) and tree.name in ("and", "AND"):
        return [part for arg in tree.args for part in split_and(arg)]
    return [] if tree is None else [tree]


def is_constant(tree):
    return not any(isinstance(part, Column) for part in parts(tree))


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
