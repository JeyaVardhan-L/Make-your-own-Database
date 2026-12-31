"""SQL: from text to tokens, and from tokens to a tree."""
import re
from dataclasses import dataclass
from typing import NamedTuple

from errors import DatabaseError
from values import BIGINT, BOOLEAN, DOUBLE, INTEGER, TYPES, UNKNOWN, Type
from values import vector
from values import TEXT

TOKEN = re.compile(r"""
    (?P<space>  \s+ | --[^\n]* )
  | (?P<number> \d+ (?: \.\d+ )? (?: e[+-]?\d+ )? )
  | (?P<text>   ' (?: [^'] | '' )* ' )
  | (?P<name>   " [^"]+ " )
  | (?P<word>   [^\W\d]\w* )
  | (?P<symbol> <=> | <-> | <\#> | <@> | <= | >= | <> | != | :: | \|\|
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


class From(NamedTuple):
    """A table in a query, and how it is joined to those before it."""
    table: str
    alias: str
    args: tuple = None             # for generate_series(1, 10)
    left: bool = False             # LEFT JOIN
    on: object = None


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
    lock: bool = False             # FOR UPDATE


class Field(NamedTuple):
    """A column of a table."""
    name: str
    type: Type
    required: bool = False         # NOT NULL


@dataclass
class CreateTable:
    name: str
    fields: list
    keys: list                     # pairs: PRIMARY or UNIQUE, column names


@dataclass
class CreateIndex:
    name: str
    table: str
    columns: list
    unique: bool = False
    method: str = "btree"
    operators: str = None          # such as vector_cosine_ops


@dataclass
class DropIndex:
    name: str


@dataclass
class Explain:
    query: object
    analyze: bool = False          # run it too


@dataclass
class Analyze:
    table: str = None              # or all of them


@dataclass
class DropTable:
    name: str


@dataclass
class Insert:
    table: str
    names: list
    rows: list = ()
    query: object = None           # INSERT INTO ... SELECT ...


RESERVED = set("""select from where group having order limit offset on join
    inner left and or not in is like between as asc desc distinct values set
    null true false for using cross primary unique""".split())


class Parser:
    def __init__(self, sql, user=""):
        self.tokens = tokens(sql)
        self.at = 0
        self.user = user           # what current_user means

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
        if self.accept("current_user"):
            return Constant(self.user, TEXT)
        if self.accept("not"):
            return Call("not", (self.expression(3),))
        if self.accept("-"):
            return Call("minus", (self.expression(10),))
        if self.accept("("):
            trees = self.list_of(self.expression)
            self.expect(")")
            return trees[0] if len(trees) == 1 else Call("row", tuple(trees))
        name = self.name()
        if self.accept("("):
            return Call(name, self.arguments())
        if self.accept("."):
            return Star(name) if self.accept("*") else Column(
                self.name(), name)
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
        if name == "vector":
            self.expect("(")
            size = self.whole_number()
            self.expect(")")
            return vector(size)
        if name not in TYPES:
            raise DatabaseError("42704", f'type "{name}" does not exist')
        return TYPES[name]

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
        if self.accept("for"):
            self.expect("update")
            select.lock = True
        return select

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

    def source(self):
        name = self.name()
        args = self.arguments() if self.accept("(") else None
        token = self.tokens[self.at]
        if self.accept("as") or token.kind == "name" or (
                token.kind == "word" and token.value not in RESERVED):
            return From(name, self.name(), args)
        return From(name, name, args)

    def order(self):
        tree = self.expression()
        return Order(tree, self.accept("asc", "desc") == "desc")

    def whole_number(self):
        token = self.tokens[self.at]
        if token.kind != "number" or not token.value.isdigit():
            self.wrong()
        self.at += 1
        return int(token.value)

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
        if self.accept("unique"):
            self.expect("index")
            return self.create_index(unique=True)
        kind = self.accept("table", "index", "user", "policy")
        return getattr(self, "create_" + (kind or self.wrong()))()

    def create_user(self):
        name = self.name()
        self.expect("password")
        token = self.tokens[self.at]
        if token.kind != "text":
            self.wrong()
        self.at += 1
        return CreateUser(name, token.value)

    def create_policy(self):
        name = self.name()
        self.expect("on")
        table = self.name()
        user = self.name() if self.accept("to") else None
        self.expect("using", "(")
        start = self.at
        tree = self.expression()
        tokens = self.tokens[start:self.at]
        self.expect(")")
        return CreatePolicy(name, table, user, tokens, tree)

    def parse_alter(self):
        self.expect("user")
        name = self.name()
        self.expect("set")
        return AlterUser(name, self.parse_set())

    def parse_grant(self, give=True):
        rights = self.list_of(lambda: self.accept(*RIGHTS, "all")
                              or self.wrong())
        self.expect("on")
        self.accept("table")
        table = self.name()
        self.expect("to" if give else "from")
        return Grant(list(RIGHTS) if "all" in rights else rights, table,
                     self.list_of(self.name), give)

    def parse_revoke(self):
        return self.parse_grant(give=False)

    def create_index(self, unique=False):
        name = None if self.next_is("on") else self.name()
        self.expect("on")
        table, operators = self.name(), None
        method = self.name() if self.accept("using") else "btree"
        self.expect("(")
        columns = self.list_of(self.name)
        if not self.next_is(")"):
            operators = self.name()
        self.expect(")")
        return CreateIndex(name, table, columns, unique, method, operators)

    def parse_explain(self):
        analyze = bool(self.accept("analyze"))
        return Explain(self.statement(), analyze)

    def parse_analyze(self):
        if self.tokens[self.at].kind in ("word", "name"):
            return Analyze(self.name())
        return Analyze()

    def create_table(self):
        name, keys = self.name(), []
        self.expect("(")
        fields = self.list_of(lambda: self.field(keys))
        self.expect(")")
        return CreateTable(name, [f for f in fields if f], keys)

    def field(self, keys):
        """A column, or a PRIMARY KEY (a, b) for several columns."""
        if kind := self.accept("primary", "unique"):
            if kind == "primary":
                self.expect("key")
            self.expect("(")
            keys.append((kind, self.list_of(self.name)))
            self.expect(")")
            return None
        name, type_, required = self.name(), self.type(), False
        while word := self.accept("not", "primary", "unique"):
            if word == "not":
                self.expect("null")
                required = True
                continue
            if word == "primary":
                self.expect("key")
            keys.append((word, [name]))
        return Field(name, type_, required)

    def parse_drop(self):
        kind = self.accept("table", "index", "user", "policy") or (
            self.wrong())
        name = self.name()
        if kind == "policy":
            self.expect("on")
            return DropPolicy(name, self.name())
        return {"table": DropTable, "index": DropIndex,
                "user": DropUser}[kind](name)

    def parse_insert(self):
        self.expect("into")
        table, names = self.name(), None
        if self.accept("("):
            names = self.list_of(self.name)
            self.expect(")")
        if self.accept("select"):
            return Insert(table, names, query=self.parse_select())
        self.expect("values")
        return Insert(table, names, self.list_of(self.row))

    def row(self):
        self.expect("(")
        values = self.list_of(self.expression)
        self.expect(")")
        return values

    def parse_update(self):
        source = self.source()
        self.expect("set")
        changes = self.list_of(self.assignment)
        where = self.expression() if self.accept("where") else None
        return Update(source, changes, where)

    def assignment(self):
        name = self.name()
        self.expect("=")
        return name, self.expression()

    def parse_delete(self):
        self.expect("from")
        source = self.source()
        where = self.expression() if self.accept("where") else None
        return Delete(source, where)

    def parse_begin(self):
        self.accept("transaction", "work")
        if not self.accept("isolation"):
            return Begin()
        self.expect("level")
        if self.accept("serializable"):
            return Begin("serializable")
        first = self.accept("read", "repeatable") or self.wrong()
        second = "committed" if first == "read" else "read"
        self.expect(second)
        return Begin(f"{first} {second}")

    def parse_commit(self):
        self.accept("transaction", "work")
        return Commit()

    def parse_rollback(self):
        self.accept("transaction", "work")
        return Rollback()

    parse_end, parse_abort = parse_commit, parse_rollback

    def parse_vacuum(self):
        analyze = bool(self.accept("analyze"))
        return Vacuum(self.parse_analyze().table, analyze)

    def parse_set(self):
        name = self.name()
        while self.accept("."):
            name += "." + self.name()
        self.accept("=", "to") or self.wrong()
        return Set(name, self.whole_number())


STRENGTH = {"or": 1, "and": 2, "is": 4,
            "=": 5, "<>": 5, "<": 5, "<=": 5, ">": 5, ">=": 5,
            "in": 6, "like": 6, "between": 6, "not": 6,
            "||": 7, "<->": 7, "<=>": 7, "<#>": 7,
            "+": 8, "-": 8, "*": 9, "/": 9, "%": 9, "::": 11}
NULL = Constant(None, UNKNOWN)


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


def show(tree):
    """A tree as text, for people."""
    if isinstance(tree, Constant):
        value = tree.value
        return "NULL" if value is None else (
            f"'{value}'" if isinstance(value, str) else str(value).lower())
    if isinstance(tree, Column):
        return f"{tree.table}.{tree.name}" if tree.table else tree.name
    if isinstance(tree, Cast):
        return f"{show(tree.value)}::{tree.type.name}"
    if isinstance(tree, Call):
        parts = [show(arg) for arg in tree.args]
        if tree.name == "is null":
            return f"{parts[0]} IS NULL"
        if tree.name not in STRENGTH or len(parts) < 2:
            return f"{tree.name}({', '.join(parts)})"
        if tree.name in ("and", "or"):
            return f"({f' {tree.name.upper()} '.join(parts)})"
        return f" {tree.name} ".join(parts)
    return getattr(tree, "name", "*")


@dataclass
class Update:
    source: From
    changes: list                  # pairs of a column name and a tree
    where: object = None


@dataclass
class Delete:
    source: From
    where: object = None


@dataclass
class Begin:
    level: str = None


class Commit:
    pass


class Rollback:
    pass


TRUE = Constant(True, BOOLEAN)


@dataclass
class Vacuum:
    table: str = None              # or all of them
    analyze: bool = False


@dataclass
class Set:
    name: str
    value: object


STRENGTH["<@>"] = STRENGTH["<->"]


@dataclass
class CreateUser:
    name: str
    password: str


@dataclass
class DropUser:
    name: str


@dataclass
class AlterUser:
    name: str
    change: Set


@dataclass
class Grant:
    rights: list                   # such as ["select", "insert"]
    table: str
    users: list
    give: bool = True              # or take away


@dataclass
class CreatePolicy:
    name: str
    table: str
    user: str                      # or None for everybody
    tokens: list
    tree: object


@dataclass
class DropPolicy:
    name: str
    table: str


FALSE = Constant(False, BOOLEAN)
RIGHTS = ("select", "insert", "update", "delete")


STRENGTH["AND"] = STRENGTH["and"]
