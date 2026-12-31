"""Expressions: from a tree to a Python function that takes a row."""
import operator
import re
from typing import NamedTuple

from errors import DatabaseError
from values import (BIGINT, BOOLEAN, DATE, DOUBLE, INTEGER, NUMBERS, TEXT,
                    UNKNOWN, Type, fit, from_text, to_text)
from sql import Column, Slot
import math
from sql import Call, parts
from values import is_vector, vector
from meaning import embed


class Typed(NamedTuple):
    run: object                    # a function from a row to a value
    type: Type


class Visible(NamedTuple):
    """A column that an expression may use."""
    table: str
    name: str
    type: Type
    hidden: bool = False           # not part of SELECT *
    home: object = None            # the Table that it belongs to


def strict(function, *parts):
    """NULL goes in, NULL comes out."""
    def run(row):
        values = [part(row) for part in parts]
        for value in values:
            if value is None:
                return None
        return function(*values)
    return run


def both(a, b):
    def run(row):
        x = a(row)
        if x is False:
            return False
        y = b(row)
        return False if y is False else None if None in (x, y) else True
    return run


def either(a, b):
    def run(row):
        x = a(row)
        if x is True:
            return True
        y = b(row)
        return True if y is True else None if None in (x, y) else False
    return run


def divide(a, b):
    if b == 0:
        raise DatabaseError("22012", "division by zero")
    if isinstance(a, float) or isinstance(b, float):
        return a / b
    whole = abs(a) // abs(b)
    return whole if (a < 0) == (b < 0) else -whole


def like(text, pattern):
    parts = {"%": ".*", "_": "."}
    pattern = "".join(parts.get(c) or re.escape(c) for c in pattern)
    return re.fullmatch(pattern, text, re.DOTALL) is not None


COMPARE = {"=": operator.eq, "<>": operator.ne, "<": operator.lt,
           "<=": operator.le, ">": operator.gt, ">=": operator.ge}
COUNT = {"+": operator.add, "-": operator.sub, "*": operator.mul,
         "/": divide, "%": lambda a, b: a - b * divide(a, b)}
FUNCTIONS = {                      # name: types that go in, type, function
    "lower": ([TEXT], TEXT, str.lower),
    "upper": ([TEXT], TEXT, str.upper),
    "length": ([TEXT], INTEGER, len),
    "like": ([TEXT, TEXT], BOOLEAN, like),
}


class Compiler:
    def __init__(self, columns=()):
        self.columns = columns     # a list of Visible, one per value of a row

    def compile(self, tree):
        if isinstance(tree, Call) and tree.name in DISTANCES:
            typed = self.distance(tree)
        elif isinstance(tree, Call) and tree.name == "<@>":
            typed = self.match(tree)
        elif isinstance(tree, Call) and tree.name == "AND":
            typed = Typed(in_order([self.condition(part, "WHERE")
                                    for part in tree.args]), BOOLEAN)
        else:
            kind = type(tree).__name__.lower()
            typed = getattr(self, "compile_" + kind)(tree)
        if isinstance(tree, Call) and not any(
                isinstance(part, (Column, Slot)) for part in parts(tree)):
            return Typed(once(typed.run), typed.type)
        return typed

    def match(self, tree):
        """The points of a row for some words."""
        index, slots, text = self.word_index(tree)
        if text is None:
            return Typed(lambda row: None, DOUBLE)
        judge = once(lambda row: index.judge(text))
        return Typed(lambda row: judge(row)(*[row[i] for i in slots]),
                     DOUBLE)

    def word_index(self, tree):
        """For (columns) <@> text: the index, the columns' positions,
        and the text."""
        left, right = tree.args
        names = left.args if getattr(left, "name", "") == "row" else (left,)
        slots = [part if isinstance(part, Slot) else self.slot(part)
                 for part in names]
        text = self.adapt(self.compile(right), TEXT)
        if None in slots or text.type != TEXT:
            self.no_such("<@>", [self.compile(names[0]), text])
        if any(isinstance(part, (Column, Slot)) for part in parts(right)):
            raise DatabaseError("0A000", "the words after <@> cannot come "
                                "from a column")
        found = [self.columns[slot.index] for slot in slots]
        wanted = [column.name for column in found]
        for index in found[0].home.indexes if found[0].home else ():
            if index.method == "bm25" and index.fields == wanted:
                return index, [slot.index for slot in slots], text.run(())
        raise DatabaseError("55000", "<@> needs a bm25 index on "
                            f"({', '.join(wanted)})")

    def distance(self, tree):
        sides = [self.compile(arg) for arg in tree.args]
        known = [side.type for side in sides if is_vector(side.type)]
        if known:
            sides = [self.adapt(side, known[0]) for side in sides]
        types = [side.type for side in sides]
        if not all(is_vector(type_) for type_ in types):
            self.no_such(tree.name, sides)
        if types[0] != types[1]:
            sizes = [str(type_.size // 4) for type_ in types]
            raise DatabaseError("22000", "different vector dimensions "
                                + " and ".join(sizes))
        return Typed(strict(DISTANCES[tree.name],
                            *(side.run for side in sides)), DOUBLE)

    def condition(self, tree, where):
        """An expression that has to be true or false."""
        typed = self.adapt(self.compile(tree), BOOLEAN)
        if typed.type != BOOLEAN:
            raise DatabaseError("42804", f"argument of {where} must be type "
                                f"boolean, not type {typed.type.name}")
        return typed.run

    def adapt(self, typed, type_):
        """Quoted text takes the type that is needed. Numbers may grow."""
        if typed.type == UNKNOWN:
            text = typed.run(())
            value = None if text is None else from_text(type_, text)
            return Typed(lambda row: value, type_)
        if typed.type in NUMBERS and type_ in NUMBERS:
            if NUMBERS.index(typed.type) < NUMBERS.index(type_):
                return self.convert(typed, type_)
        return typed

    def convert(self, typed, type_):
        """Turn a value into another type, or say that it is impossible."""
        old = typed.type
        if old == type_:
            return typed
        if old == UNKNOWN:
            return self.adapt(typed, type_)
        if type_ == TEXT and old == BOOLEAN:
            change = lambda value: "true" if value else "false"
        elif type_ == TEXT:
            change = lambda value: to_text(old, value)
        elif old == TEXT:
            change = lambda value: from_text(type_, value)
        elif old in NUMBERS and type_ == DOUBLE:
            change = float
        elif old in NUMBERS and type_ in NUMBERS:
            change = lambda value: fit(type_, round(value))
        else:
            raise DatabaseError(
                "42846", f"cannot cast type {old.name} to {type_.name}")
        return Typed(strict(change, typed.run), type_)

    def compile_constant(self, tree):
        value = tree.value
        return Typed(lambda row: value, tree.type)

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

    def compile_cast(self, tree):
        return self.convert(self.compile(tree.value), tree.type)

    def compile_star(self, tree):
        raise DatabaseError("42601", "* is not possible here")

    def compile_call(self, tree):
        name = tree.name
        if name in ("and", "or", "not"):
            parts = [self.condition(arg, name.upper()) for arg in tree.args]
            join = {"and": both, "or": either}.get(name)
            run = join(*parts) if join else strict(operator.not_, *parts)
            return Typed(run, BOOLEAN)
        parts = [self.compile(arg) for arg in tree.args]
        if name == "is null":
            run = parts[0].run
            return Typed(lambda row: run(row) is None, BOOLEAN)
        if name in COMPARE:
            a, b = self.alike(name, parts)
            return Typed(strict(COMPARE[name], a.run, b.run), BOOLEAN)
        if name == "coalesce" and parts:
            parts = self.alike(name, parts)
            runs = [part.run for part in parts]
            return Typed(lambda row: next(
                (v for run in runs if (v := run(row)) is not None), None),
                parts[0].type)
        if name in ("+", "-") and parts[0].type == DATE:
            return self.days(name, parts)
        if name in COUNT or name in ("minus", "abs"):
            return self.count(name, parts)
        if name == "||":
            parts = [self.convert(part, TEXT) for part in parts]
            run = strict(operator.add, *(part.run for part in parts))
            return Typed(run, TEXT)
        if name in FUNCTIONS:
            wanted, result, function = FUNCTIONS[name]
            if len(wanted) == len(parts):
                parts = [self.adapt(*pair) for pair in zip(parts, wanted)]
                if [part.type for part in parts] == wanted:
                    return Typed(strict(function, *(p.run for p in parts)),
                                 result)
        self.no_such(name, parts)

    def no_such(self, name, parts):
        types = [part.type.name for part in parts]
        if name.isidentifier() and name != "like":
            raise DatabaseError("42883", "function "
                                f"{name}({', '.join(types)}) does not exist")
        raise DatabaseError("42883", "operator does not exist: "
                            + f" {name} ".join(types))

    def alike(self, name, parts):
        """Bring all parts to one type, or complain."""
        known = [part.type for part in parts if part.type != UNKNOWN]
        type_ = known[0] if known else TEXT
        if all(t in NUMBERS for t in known) and known:
            type_ = max(known, key=NUMBERS.index)
        parts = [self.adapt(part, type_) for part in parts]
        if any(part.type != type_ for part in parts):
            self.no_such(name, parts)
        return parts

    def count(self, name, parts):
        """Arithmetic. The result has the larger type of the two."""
        parts = self.alike(name, parts)
        type_ = parts[0].type
        if type_ not in NUMBERS:
            self.no_such(name, parts)
        function = {"minus": operator.neg, "abs": abs}.get(name)
        function = function or COUNT[name]
        return Typed(strict(lambda *values: fit(type_, function(*values)),
                            *(part.run for part in parts)), type_)

    def days(self, name, parts):
        """A date plus or minus days, or the days between two dates."""
        day, other = parts[0], parts[1]
        if other.type == UNKNOWN:
            other = self.adapt(other, DATE if name == "-" else INTEGER)
        if other.type == DATE and name == "-":
            return Typed(strict(lambda a, b: (a - b).days,
                                day.run, other.run), INTEGER)
        if other.type != INTEGER:
            self.no_such(name, [day, other])
        sign = 1 if name == "+" else -1

        def move(a, n):
            try:
                return a.fromordinal(a.toordinal() + sign * n)
            except (ValueError, OverflowError):
                raise DatabaseError("22008", "date out of range") from None

        return Typed(strict(move, day.run, other.run), DATE)

    def compile_slot(self, tree):
        return Typed(operator.itemgetter(tree.index), tree.type)

    def slot(self, tree):
        """For `change`: turn each column into its position in the row."""
        if isinstance(tree, Column):
            index = self.compile_column(tree).run(range(len(self.columns)))
            return Slot(index, self.columns[index].type, tree.name)


def cosine(a, b):
    size = math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))
    return 1 - math.sumprod(a, b) / size if size else math.nan


DISTANCES = {"<->": math.dist, "<=>": cosine,
             "<#>": lambda a, b: -math.sumprod(a, b)}


def once(run):
    """Remember the value of an expression that never changes."""
    found = []

    def get(row):
        if not found:
            found.append(run(row))
        return found[0]
    return get


FUNCTIONS["embed"] = [TEXT], vector(64), embed


def in_order(tests):
    """True if all are true. Stops at the first one that is not."""
    def run(row):
        for test in tests:
            if test(row) is not True:
                return False
        return True
    return run
