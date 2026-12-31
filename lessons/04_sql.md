# 4. Understand SQL

Turn a line of text into a tree that a program can follow, and create your first table through psql.

Nightowl can store rows now, and only Python can reach them. When the owner asks "which orders are not paid yet?", somebody writes a small script. Tomorrow there is a new question and a new script.

SQL solves this. People describe what they want in a language that is close to English, and the database works out the steps. For that, your server has to understand sentences like this one:

```
SELECT buyer, price / 100 FROM orders WHERE paid = false;
```

## From letters to meaning

This happens in two stages.

First, cut the text into *tokens*. A token is a word, a number, a piece of quoted text or a symbol. Spaces and comments disappear. It is the same thing you do when you see words in a line of letters.

Then find out which tokens belong together. In `1 + 2 * 3`, the `2` belongs to the `3`, because multiplying comes first. The result is a *tree*: the plus is at the top, and the multiplication hangs below it. The program that builds the tree is called a *parser*.

[Figure: Text, tokens, tree](https://jeyavardhan-l.github.io/Make-your-own-Database/sql.html#parse) Pick an example or type your own. Compare the tree with and without brackets.

A tree is easy to work with. To calculate a node, calculate its children first.

## Step 1: more about types

Values arrive as text and leave as text, so each type needs to go both ways.

```python add values.py
UNKNOWN = Type("unknown", 705, -2)   # 'quoted' text whose type is open

TYPES = {type_.name: type_ for type_ in
         (INTEGER, BIGINT, DOUBLE, BOOLEAN, DATE, TEXT)}
TYPES |= {"int": INTEGER, "float": DOUBLE, "bool": BOOLEAN,
          "varchar": TEXT}
NUMBERS = [INTEGER, BIGINT, DOUBLE]  # each one fits into the next
BOOLEANS = {"t": True, "true": True, "f": False, "false": False}


def fit(type_, value):
    """Refuse whole numbers that need more bytes than the type has."""
    if type_ in (INTEGER, BIGINT) and value is not None:
        limit = 1 << 8 * type_.size - 1
        if not -limit <= value < limit:
            raise DatabaseError("22003", f"{type_.name} out of range")
    return value


def from_text(type_, text):
    try:
        if type_ in (INTEGER, BIGINT):
            return fit(type_, int(text))
        if type_ == DOUBLE:
            return float(text)
        if type_ == BOOLEAN:
            return BOOLEANS[text.strip().lower()]
        if type_ == DATE:
            return date.fromisoformat(text.strip())
        return text
    except (ValueError, KeyError):
        raise DatabaseError(
            "22P02", f'invalid input for type {type_.name}: "{text}"'
        ) from None


def to_text(type_, value):
    if type_ == BOOLEAN:
        return "t" if value else "f"
    if type_ == DOUBLE:
        text = repr(value).removesuffix(".0")
        return {"inf": "Infinity", "-inf": "-Infinity",
                "nan": "NaN"}.get(text, text)
    if type_.name == "tid":            # the place of a row
        return "({},{})".format(*value)
    return str(value)
```

```python imports values.py
from errors import DatabaseError
```

What is the type of `'2027-05-14'`? It could be a text or a date. That depends on what it is compared with. So a quoted value starts as `UNKNOWN` and gets its type from its neighbour. PostgreSQL does the same, down to the number 705.

The server has to use `to_text` when it sends rows:

```python replace server.py Connection.send_result
    def send_result(self, result):
        if result.columns:
            self.send(wire.row_description(result.columns))
            types = [type_ for _, type_ in result.columns]
            for row in result.rows:
                self.send(wire.data_row(
                    [None if value is None else to_text(type_, value)
                     for type_, value in zip(types, row)]))
        self.send(wire.complete(result.tag))
```

```python imports server.py
from values import to_text
```

## Step 2: tokens

One regular expression with a named group for every kind of token does the cutting.

```python new sql.py
"""SQL: from text to tokens, and from tokens to a tree."""
import re
from dataclasses import dataclass
from typing import NamedTuple

from errors import DatabaseError
from values import BIGINT, BOOLEAN, DOUBLE, INTEGER, TYPES, UNKNOWN, Type

TOKEN = re.compile(r"""
    (?P<space>  \s+ | --[^\n]* )
  | (?P<number> \d+ (?: \.\d+ )? (?: e[+-]?\d+ )? )
  | (?P<text>   ' (?: [^'] | '' )* ' )
  | (?P<name>   " [^"]+ " )
  | (?P<word>   [^\W\d]\w* )
  | (?P<symbol> <=> | <-> | <\#> | <= | >= | <> | != | :: | \|\|
              | [-+*/%(),.;=<>] )
""", re.VERBOSE | re.IGNORECASE)


class Token(NamedTuple):
    kind: str
    value: str


def tokens(sql):
    found, at = [], 0
    while at < len(sql):
        match = TOKEN.match(sql, at)
        if not match:
            raise DatabaseError(
                "42601", f'syntax error at or near "{sql[at:at + 20]}"')
        kind, value, at = match.lastgroup, match[0], match.end()
        if kind == "word":
            value = value.lower()      # SQL does not care about capitals
        elif kind == "text":
            value = value[1:-1].replace("''", "'")
        elif kind == "name":
            value = value[1:-1]
        if kind != "space":
            found.append(Token(kind, "<>" if value == "!=" else value))
    return found + [Token("end", "")]
```

Inside quotes, two quotes in a row stand for one: `'Don''t'`. The order of the symbols matters. `<=` has to come before `<`, or the shorter one always wins. Some of them, such as `<->`, wait for chapter 13.

> **Trap.** Never build SQL by gluing user input into a string. If somebody's name is `x'; DROP TABLE orders; --`, your server will see three statements. In the text from `psql` you cannot tell who wrote which part. That is why programs send values separately from the query.

## Step 3: what the tree is made of

```python add sql.py
@dataclass(frozen=True)
class Constant:
    value: object
    type: Type


@dataclass(frozen=True)
class Column:
    name: str
    table: str = None


@dataclass(frozen=True)
class Call:
    """A function or an operator, such as lower(x) or x + 1."""
    name: str
    args: tuple


@dataclass(frozen=True)
class Cast:
    value: object
    type: Type


@dataclass(frozen=True)
class Star:
    """The * in SELECT * and in count(*)."""
    table: str = None


class Item(NamedTuple):
    """One thing to select, and what to call it."""
    tree: object
    name: str


@dataclass
class Select:
    items: list
    table: str = None
    where: object = None


class Field(NamedTuple):
    """A column of a table."""
    name: str
    type: Type
    required: bool = False         # NOT NULL


@dataclass
class CreateTable:
    name: str
    fields: list


@dataclass
class DropTable:
    name: str


@dataclass
class Insert:
    table: str
    names: list
    rows: list
```

`frozen` means that a node cannot be changed later. In return, Python lets you compare two trees with `==`, which chapter 5 needs.

Operators and functions share one class. `1 + 2` is `Call("+", (1, 2))`, and `lower(x)` is `Call("lower", (x,))`.

## Step 4: the parser

The parser walks through the tokens from left to right and never goes back. Four small helpers do most of the work.

```python add sql.py
RESERVED = set("""select from where group having order limit offset on join
    inner left and or not in is like between as asc desc distinct values set
    null true false for using cross""".split())


class Parser:
    def __init__(self, sql):
        self.tokens = tokens(sql)
        self.at = 0

    def next_is(self, *words):
        token = self.tokens[self.at]
        return token.kind in ("word", "symbol") and token.value in words

    def accept(self, *words):
        """Step over the next token if it is one of these words."""
        if self.next_is(*words):
            self.at += 1
            return self.tokens[self.at - 1].value

    def expect(self, *words):
        for word in words:
            if not self.accept(word):
                self.wrong()

    def wrong(self):
        token = self.tokens[self.at]
        where = (f'at or near "{token.value}"' if token.kind != "end"
                 else "at end of input")
        raise DatabaseError("42601", f"syntax error {where}")

    def name(self):
        token = self.tokens[self.at]
        if token.kind != "name" and (
                token.kind != "word" or token.value in RESERVED):
            self.wrong()
        self.at += 1
        return token.value

    def list_of(self, part):
        """One or more parts, with commas between them."""
        found = [part()]
        while self.accept(","):
            found.append(part())
        return found

    def statements(self):
        found = []
        while True:
            while self.accept(";"):
                pass
            if self.tokens[self.at].kind == "end":
                return found
            found.append(self.statement())
            if self.tokens[self.at].kind != "end":
                self.expect(";")

    def statement(self):
        token = self.tokens[self.at]
        parse = getattr(self, "parse_" + token.value, None)
        if token.kind != "word" or not parse:
            self.wrong()
        self.at += 1
        return parse()
```

`statement` looks at the first word and calls the method with that name. A new kind of statement needs one new method `parse_...` and nothing else.

## Step 5: expressions

Now the interesting part. How does the parser know that `2 * 3` belongs together in `1 + 2 * 3`?

Give every operator a strength. The method `expression(level)` reads a value and then keeps going as long as the next operator is stronger than `level`. After the `+` in `1 + 2 * 3`, it calls itself with the strength of plus. That inner call reads `2`, sees a stronger `*`, and takes it along. In `1 * 2 + 3` the inner call sees a weaker `+` and stops, so the outer one continues.

```python add sql.py
STRENGTH = {"or": 1, "and": 2, "is": 4,
            "=": 5, "<>": 5, "<": 5, "<=": 5, ">": 5, ">=": 5,
            "in": 6, "like": 6, "between": 6, "not": 6,
            "||": 7, "<->": 7, "<=>": 7, "<#>": 7,
            "+": 8, "-": 8, "*": 9, "/": 9, "%": 9, "::": 11}
NULL = Constant(None, UNKNOWN)
```

```python inside sql.py Parser
    def expression(self, level=0):
        left = self.value()
        while True:
            token = self.tokens[self.at]
            strength = (STRENGTH.get(token.value, 0)
                        if token.kind in ("word", "symbol") else 0)
            if strength <= level:
                return left
            self.at += 1
            left = self.combine(left, token.value, strength)

    def combine(self, left, word, strength):
        """An operator comes after a value. Read the rest of it."""
        if word == "not":              # x NOT IN (...), x NOT LIKE ...
            word = self.accept("in", "like", "between") or self.wrong()
            return Call("not", (self.combine(left, word, strength),))
        if word == "::":
            return Cast(left, self.type())
        if word == "is":
            no = self.accept("not")
            self.expect("null")
            tree = Call("is null", (left,))
            return Call("not", (tree,)) if no else tree
        if word == "in":
            self.expect("(")
            choices = self.list_of(self.expression)
            self.expect(")")
            tree = Call("=", (left, choices[0]))
            for choice in choices[1:]:
                tree = Call("or", (tree, Call("=", (left, choice))))
            return tree
        if word == "between":
            low = self.expression(strength)
            self.expect("and")
            high = self.expression(strength)
            return Call("and", (Call(">=", (left, low)),
                                Call("<=", (left, high))))
        return Call(word, (left, self.expression(strength)))
```

`IN` and `BETWEEN` do not get nodes of their own. They are rewritten into parts that the rest of the database knows already.

What is left are the values themselves: numbers, texts, columns, brackets and function calls.

```python inside sql.py Parser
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
            return Column(self.name(), name)
        return Column(name)

    def number(self, text):
        if not text.isdigit():
            return Constant(float(text), DOUBLE)
        value = int(text)
        if value >= 1 << 63:
            raise DatabaseError("22003", "bigint out of range")
        return Constant(value, INTEGER if value < 1 << 31 else BIGINT)

    def arguments(self):
        if self.accept(")"):
            return ()
        if self.accept("*"):
            found = [Star()]
        else:
            found = self.list_of(self.expression)
        self.expect(")")
        return tuple(found)

    def type(self):
        name = self.name()
        if name == "double":
            self.expect("precision")
            name = "double precision"
        if name not in TYPES:
            raise DatabaseError("42704", f'type "{name}" does not exist')
        return TYPES[name]
```

## Step 6: four statements

```python inside sql.py Parser
    def parse_select(self):
        select = Select(self.list_of(self.item))
        if self.accept("from"):
            select.table = self.name()
        if self.accept("where"):
            select.where = self.expression()
        return select

    def item(self):
        if self.accept("*"):
            return Item(Star(), "*")
        tree = self.expression()
        if self.accept("as") or self.tokens[self.at].kind == "name" or (
                self.tokens[self.at].kind == "word" and
                self.tokens[self.at].value not in RESERVED):
            return Item(tree, self.name())
        return Item(tree, title(tree))

    def parse_create(self):
        kind = self.accept("table") or self.wrong()
        return getattr(self, "create_" + kind)()

    def create_table(self):
        name = self.name()
        self.expect("(")
        fields = self.list_of(self.field)
        self.expect(")")
        return CreateTable(name, fields)

    def field(self):
        name, type_ = self.name(), self.type()
        required = bool(self.accept("not"))
        if required:
            self.expect("null")
        return Field(name, type_, required)

    def parse_drop(self):
        self.expect("table")
        return DropTable(self.name())

    def parse_insert(self):
        self.expect("into")
        table, names = self.name(), None
        if self.accept("("):
            names = self.list_of(self.name)
            self.expect(")")
        self.expect("values")
        return Insert(table, names, self.list_of(self.row))

    def row(self):
        self.expect("(")
        values = self.list_of(self.expression)
        self.expect(")")
        return values
```

```python add sql.py
SHORT = {"integer": "int4", "bigint": "int8", "boolean": "bool",
         "double precision": "float8"}


def title(tree):
    """The name of a result column that nobody named. Like PostgreSQL's."""
    if isinstance(tree, Column):
        return tree.name
    if isinstance(tree, Call) and tree.name.isidentifier() and (
            tree.name not in ("and", "or", "not", "minus", "like")):
        return tree.name
    if isinstance(tree, Cast):
        inner = tree.value
        while isinstance(inner, Cast):
            inner = inner.value
        if title(inner) != "?column?":
            return title(inner)
        return SHORT.get(tree.type.name, tree.type.name)
    return "?column?"
```

Try it. This prints the tree of an expression:

```python try
from sql import Call, Column, Parser

def tree(text):
    where = Parser("SELECT 1 WHERE " + text).statements()[0].where
    def show(node):
        if isinstance(node, Call):
            return f"({' '.join([node.name, *map(show, node.args)])})"
        return node.name if isinstance(node, Column) else str(node.value)
    return show(where)

assert tree("1 + 2 * 3") == "(+ 1 (* 2 3))"
assert tree("(1 + 2) * 3") == "(* (+ 1 2) 3)"
assert tree("1 - 2 - 3") == "(- (- 1 2) 3)"
assert tree("a = 1 or b < 2 and not c") == "(or (= a 1) (and (< b 2) (not c)))"
assert tree("a between 1 and 5 and b") == "(and (and (>= a 1) (<= a 5)) b)"
```

## Step 7: from tree to answer

To evaluate a tree you could walk through it for every row. It is faster to walk through it once and build a Python function that takes a row and gives the value. That is called *compiling* an expression. It also finds mistakes, such as a column that does not exist, before the first row is read.

There is one thing to settle first. What is `price > 100` if the price is missing?

[Figure: Three answers, not two](https://jeyavardhan-l.github.io/Make-your-own-Database/sql.html#unknown) Switch the price between a number and NULL, and see which queries find the order.

NULL means "not known". So the answer to any question about it is "not known" as well, which is NULL again. `WHERE` keeps only rows for which the answer is certainly true.

```python new expressions.py
"""Expressions: from a tree to a Python function that takes a row."""
import operator
import re
from typing import NamedTuple

from errors import DatabaseError
from values import (BIGINT, BOOLEAN, DATE, DOUBLE, INTEGER, NUMBERS, TEXT,
                    UNKNOWN, Type, fit, from_text, to_text)


class Typed(NamedTuple):
    run: object                    # a function from a row to a value
    type: Type


class Visible(NamedTuple):
    """A column that an expression may use."""
    table: str
    name: str
    type: Type
    hidden: bool = False           # not part of SELECT *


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
```

Look at `both`. `false AND unknown` is false, whatever the unknown part turns out to be. `true AND unknown` is unknown.

`divide` cuts off the fraction when both numbers are whole, as SQL wants. Python's `//` always rounds down, which would give the wrong answer for `-7 / 2`.

```python add expressions.py
class Compiler:
    def __init__(self, columns=()):
        self.columns = columns     # a list of Visible, one per value of a row

    def compile(self, tree):
        kind = type(tree).__name__.lower()
        return getattr(self, "compile_" + kind)(tree)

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
```

Every `compile_` method gives back a function and its type. `compile_column` finds out once at which position the column is, and `itemgetter` picks that position from each row.

The last method handles operators and functions:

```python inside expressions.py Compiler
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
```

## Step 8: tables

A table is a heap together with the names and types of its columns.

```python new table.py
"""A table: a heap whose records are rows."""
from errors import DatabaseError
from expressions import Visible
from heap import Heap
from values import Layout, Type

TID = Type("tid", 27, 6)           # the type of a row's address


class Table:
    def __init__(self, number, name, fields, file):
        self.number, self.name, self.fields = number, name, fields
        self.types = [field.type for field in fields]
        self.layout = Layout(self.types)
        self.heap = Heap(file)

    def columns(self, alias=None):
        """What a row of this table looks like to an expression."""
        alias = alias or self.name
        return [Visible(alias, field.name, field.type)
                for field in self.fields] + [
                Visible(alias, "ctid", TID, hidden=True)]

    def check(self, row):
        for field, value in zip(self.fields, row):
            if value is None and field.required:
                raise DatabaseError(
                    "23502", f'null value in column "{field.name}" of relation'
                    f' "{self.name}" violates not-null constraint')

    def insert(self, row):
        self.check(row)
        return self.heap.insert(self.layout.encode(row))

    def scan(self):
        """Every row, with its place at the end."""
        for place, record in self.heap.scan():
            yield self.layout.decode(record) + (place,)
```

Each row carries its own address in a hidden column with the name `ctid`. `SELECT *` leaves it out, and `SELECT ctid` shows it. You will need it to change rows.

The database has to remember its tables when it is restarted. The list of tables is called the *catalog*. Where should it live? In a heap, of course. You already have one that works.

```python new catalog.py
"""The catalog: which tables there are. It lives in a heap itself."""
import json

from errors import DatabaseError
from heap import Heap
from sql import Field
from table import Table
from values import INTEGER, TEXT, TYPES, Layout

ENTRY = Layout([INTEGER, TEXT, TEXT])  # number, kind, details as JSON


class Catalog:
    def __init__(self, pool):
        self.pool = pool
        self.heap = Heap(pool.open("catalog.db"))
        self.tables = {}           # name -> Table
        self.places = {}           # number -> where its entry is
        self.next = 1
        entries = [ENTRY.decode(record) + (place,)
                   for place, record in self.heap.scan()]
        for number, kind, details, place in sorted(entries):
            self.places[number] = place
            self.next = number + 1
            getattr(self, "load_" + kind)(number, json.loads(details))

    def remember(self, kind, details):
        """Write an entry and give it a number that nobody had before."""
        number, self.next = self.next, self.next + 1
        entry = ENTRY.encode((number, kind, json.dumps(details)))
        self.places[number] = self.heap.insert(entry)
        getattr(self, "load_" + kind)(number, details)
        return number

    def forget(self, number):
        self.heap.delete(self.places.pop(number))

    def load_table(self, number, details):
        fields = [Field(name, TYPES[type_], required)
                  for name, type_, required in details["fields"]]
        self.tables[details["name"]] = Table(
            number, details["name"], fields, self.pool.open(f"{number}.db"))

    def create_table(self, name, fields):
        if name in self.tables:
            raise DatabaseError("42P07", f'relation "{name}" already exists')
        names = [field.name for field in fields]
        if len(names) > 64:
            raise DatabaseError("54011", "a table can have 64 columns")
        for field in names:
            if names.count(field) > 1:
                raise DatabaseError(
                    "42701", f'column "{field}" specified more than once')
        self.remember("table", {"name": name, "fields": [
            (field.name, field.type.name, field.required)
            for field in fields]})

    def table(self, name):
        if name not in self.tables:
            raise DatabaseError("42P01", f'relation "{name}" does not exist')
        return self.tables[name]

    def drop_table(self, name):
        table = self.table(name)
        self.forget(table.number)
        del self.tables[name]
        self.pool.drop(f"{table.number}.db")
```

```python inside pool.py Pool
    def drop(self, name):
        """Forget a file and delete it."""
        for key in [key for key in self.frames if key[0] == name]:
            del self.frames[key]
        self.clock = deque(key for key in self.clock if key[0] != name)
        self.files.pop(name).disk.close()
        os.remove(os.path.join(self.folder, name))
```

A file is named after the table's number and not after its name. A new table with an old name can never pick up old data by accident.

## Step 9: put it together

```python new database.py
"""The database: a query goes in, results come out."""
import os
import threading
from typing import NamedTuple

from catalog import Catalog
from errors import DatabaseError
from expressions import Compiler
from pool import Pool
from sql import Column, Item, Parser, Star
from values import NUMBERS, TEXT, UNKNOWN

FORMAT = 4                         # changes when old data files are no use


class Result(NamedTuple):
    tag: str                       # what was done, such as SELECT 1
    columns: list = ()             # pairs of a name and a type
    rows: list = ()                # each row is a list of values


def check_format(folder):
    """Do not touch data that another chapter wrote in another way."""
    path = os.path.join(folder, "format")
    if not os.path.exists(path):
        with open(path, "w") as file:
            file.write(str(FORMAT))
    with open(path) as file:
        if file.read() != str(FORMAT):
            raise SystemExit(f"The folder {folder} was made by the code of "
                             "another chapter. Delete it and start again.")


class Database:
    def __init__(self, folder, pages=1024):
        self.pool = Pool(folder, pages)
        check_format(folder)
        self.catalog = Catalog(self.pool)
        self.lock = threading.RLock()

    def close(self):
        with self.lock:
            self.pool.close()

    def run(self, sql):
        """Give one result for every statement in `sql`."""
        for statement in Parser(sql).statements():
            with self.lock:
                result = self.execute(statement)
            yield result

    def execute(self, statement):
        kind = type(statement).__name__.lower()
        return getattr(self, "run_" + kind)(statement)

    def run_createtable(self, statement):
        self.catalog.create_table(statement.name, statement.fields)
        return Result("CREATE TABLE")

    def run_droptable(self, statement):
        self.catalog.drop_table(statement.name)
        return Result("DROP TABLE")
```

The lock makes sure that only one statement works on the pages at a time. The threads from chapter 1 would otherwise change the same page together and ruin it. It is a crude solution, and chapter 11 has more to say about it.

```python inside database.py Database
    def run_insert(self, statement):
        table = self.catalog.table(statement.table)
        names = [field.name for field in table.fields]
        chosen = statement.names or names
        for name in chosen:
            if name not in names:
                raise DatabaseError("42703", f'column "{name}" of relation '
                                    f'"{table.name}" does not exist')
        rows = [self.new_row(table, chosen, row) for row in statement.rows]
        for row in rows:
            table.insert(row)
        return Result(f"INSERT 0 {len(rows)}")

    def new_row(self, table, chosen, trees):
        if len(trees) > len(chosen):
            raise DatabaseError(
                "42601", "INSERT has more expressions than target columns")
        given = dict(zip(chosen, trees))
        return tuple(assign(Compiler(), field, given[field.name]).run(())
                     if field.name in given else None
                     for field in table.fields)

    def run_select(self, select):
        table = select.table and self.catalog.table(select.table)
        columns = table.columns() if table else []
        compiler = Compiler(columns)
        items = expand(select.items, columns)
        outputs = [compiler.compile(item.tree) for item in items]
        rows = table.scan() if table else [()]
        if select.where:
            keep = compiler.condition(select.where, "WHERE")
            rows = (row for row in rows if keep(row) is True)
        rows = [[output.run(row) for output in outputs] for row in rows]
        return Result(f"SELECT {len(rows)}", header(items, outputs), rows)
```

```python add database.py
def assign(compiler, field, tree):
    """An expression whose value will be stored in this column."""
    typed = compiler.compile(tree)
    fine = typed.type in (field.type, UNKNOWN) or field.type == TEXT or (
        typed.type in NUMBERS and field.type in NUMBERS)
    if not fine:
        raise DatabaseError(
            "42804", f'column "{field.name}" is of type {field.type.name} '
            f"but expression is of type {typed.type.name}")
    return compiler.convert(typed, field.type)


def expand(items, columns):
    """Replace * by the columns it stands for."""
    found = []
    for item in items:
        if isinstance(item.tree, Star):
            found += [Item(Column(c.name, c.table), c.name)
                      for c in columns if not c.hidden]
        else:
            found.append(item)
    return found


def header(items, outputs):
    return [(item.name, TEXT if output.type == UNKNOWN else output.type)
            for item, output in zip(items, outputs)]
```

And the start:

```python new main.py
"""Starts the database: python main.py --port 5433 --dir data"""
import argparse
import signal

from database import Database
from server import serve


def add_options(parser):
    parser.add_argument("--port", type=int, default=5433)
    parser.add_argument("--dir", default="data",
                        help="the folder that holds the data")
    parser.add_argument("--pages", type=int, default=1024,
                        help="pages of 8 KB to keep in memory")


def stop(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_options(parser)
    options = parser.parse_args()
    for name in ("SIGTERM", "SIGBREAK"):       # other ways to say stop
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    database = Database(options.dir, options.pages)
    try:
        serve(database, options.port)
    except KeyboardInterrupt:
        pass
    finally:
        database.close()
```

`close` writes the changed pages to the disk. It has to run however the server is asked to stop. Ctrl+C is one way. The checker uses another, called `SIGTERM` on macOS and Linux and `SIGBREAK` on Windows.

## See it work

Start your server and connect:

```
nightowl=> CREATE TABLE orders (id integer, buyer text NOT NULL, price integer, paid boolean, day date);
CREATE TABLE
nightowl=> INSERT INTO orders VALUES (1, 'Ana', 4500, true, '2027-05-14'), (2, 'Bo', 3200, false, '2027-05-14'), (3, 'Cy', NULL, false, NULL);
INSERT 0 3
nightowl=> SELECT buyer, price / 100 AS euros, day + 1 AS next_day FROM orders WHERE NOT paid;
 buyer | euros |  next_day
-------+-------+------------
 Bo    |    32 | 2027-05-15
 Cy    |       |
(2 rows)

nightowl=> SELECT * FROM orders WHERE price < 4000 OR price >= 4000;
 id | buyer | price | paid |    day
----+-------+-------+------+------------
  1 | Ana   |  4500 | t    | 2027-05-14
  2 | Bo    |  3200 | f    | 2027-05-14
(2 rows)
```

Look at the last query again. Every price is either below 4000 or not, and still Cy is missing. Cy's price is not known.

Stop the server with Ctrl+C, start it again, and the orders are still there.

```
python check.py 4
```

## Common traps

> **`= NULL` finds nothing.** The answer to `price = NULL` is always unknown. Write `price IS NULL`.

> **Text in double quotes.** In SQL, `'Ana'` is a text and `"Ana"` is the name of a column. Double quotes around a value lead to the error "column does not exist".

> **A method that swallows a token.** If an error points at the word after the real problem, some method stepped forward too early. Only `accept` and `expect` should move `at` without looking.

## How PostgreSQL does it

- **A generated parser.** PostgreSQL's grammar is a file of many thousand lines, from which a tool called Bison generates the parser. Yours is written by hand, and a few databases do the same.
- **An extra stage.** PostgreSQL first builds a raw tree and then checks names and types in a second pass. You do both while compiling.
- **Exact decimals.** In PostgreSQL, `1.5` is of type `numeric`, which counts exactly. Yours is a `double precision`, which is why this guide stores prices in cents.
- **A larger catalog.** PostgreSQL keeps its catalog in tables as well, with one row for every column. You can query them, and `\d` in `psql` does that. Your server does not have those tables, so `\d` gives an error.
- **Values apart from the query.** PostgreSQL's extended protocol sends a query with gaps and the values separately. That is the best protection against the trap in step 2.

## Say it out loud

**In:** What does a database do with a query before it touches any data?

**Out:** It cuts the text into tokens and parses them into a tree that shows which parts belong together. Then it looks up the names in the catalog and checks the types. If a column does not exist, the query fails here. After that comes the planner, which decides how to get the rows.

## Test yourself

<details><summary>What is <code>NOT (price > 100)</code> when the price is NULL?</summary>

Unknown. `price > 100` is unknown, and the opposite of unknown is still unknown. `WHERE` leaves the row out in both cases.
</details>

<details><summary>Why is <code>10 - 4 - 3</code> read as <code>(10 - 4) - 3</code>?</summary>

After the first minus, `expression` is called with the strength of minus. The second minus is equally strong and not stronger, so the inner call stops, and the outer loop takes it.
</details>

<details><summary>How does your database find its tables after a restart?</summary>

It scans the heap in `catalog.db`. Every record there describes one table: its number, its name and its columns. The number leads to the file.
</details>
