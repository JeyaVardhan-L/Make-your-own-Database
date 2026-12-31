"""The catalog: which tables there are. It lives in a heap itself."""
import json

from errors import DatabaseError
from heap import Heap
from sql import Field
from table import Table
from values import INTEGER, TEXT, TYPES, Layout
from index import Index
from stats import analyze, load
import os
from values import named
from hnsw import OPERATORS, GraphIndex
from values import is_vector
from words import WordIndex

ENTRY = Layout([INTEGER, TEXT, TEXT])  # number, kind, details as JSON


class Catalog:
    def __init__(self, pool):
        self.pool = pool
        self.heap = Heap(pool.open("catalog.db"))
        self.tables = {}           # name -> Table
        self.users = {}            # name -> what we know about them
        self.policies = {}         # number of a table -> its rules
        self.places = {}           # number -> where its entry is
        self.next = 1
        entries = [ENTRY.decode(record) + (place,)
                   for place, record in self.heap.scan()]
        for number, kind, details, place in sorted(entries):
            self.places[number] = place
            self.next = number + 1
            getattr(self, "load_" + kind)(number, json.loads(details))

    def remember(self, kind, details, number=None):
        """Write an entry, with a number that nobody had before."""
        if number is None:
            number, self.next = self.next, self.next + 1
        entry = ENTRY.encode((number, kind, json.dumps(details)))
        self.places[number] = self.heap.insert(entry)
        getattr(self, "load_" + kind)(number, details)
        return number

    def forget(self, number):
        self.heap.delete(self.places.pop(number))

    def load_table(self, number, details):
        fields = [Field(name, named(type_), required)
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
        with self.pool.step():
            self.forget_stats(table)
            for part in [table, *table.indexes]:
                self.forget(part.number)
            for policy in self.policies.pop(table.number, []):
                self.forget(policy["number"])
        del self.tables[name]
        for part in [table, *table.indexes]:
            self.pool.drop(f"{part.number}.db")

    def load_index(self, number, details):
        table = next(table for table in self.tables.values()
                     if table.number == details["table"])
        table.indexes.append(self.make_index(number, table, details))

    def make_index(self, number, table, details):
        file = self.pool.open(f"{number}.db")
        kinds = {"hnsw": GraphIndex, "bm25": WordIndex}
        method = details.get("method", "btree")
        if method in kinds:
            index = kinds[method](number, details, table, file)
        else:
            index = Index(number, details["name"], table,
                          details["columns"], details["unique"], file)
        index.details = details
        return index

    def index(self, name):
        for table in self.tables.values():
            for index in table.indexes:
                if index.name == name:
                    return index

    def free(self, name):
        """Refuse a name that is taken."""
        if name in self.tables or self.index(name):
            raise DatabaseError("42P07", f'relation "{name}" already exists')

    def new_index(self, name, table, columns, unique=False,
                  method="btree", operators=None):
        """An empty index. Nobody else knows it before `add_index`."""
        table = self.table(table)
        for column in columns:
            if column not in [field.name for field in table.fields]:
                raise DatabaseError(
                    "42703", f'column "{column}" does not exist')
        check_method(table, columns, unique, method, operators)
        name = name or "_".join([table.name, *columns, "idx"])
        self.free(name)
        number, self.next = self.next, self.next + 1
        return self.make_index(number, table, {
            "name": name, "table": table.number, "columns": columns,
            "unique": unique, "method": method, "operators": operators})

    def add_index(self, index):
        self.remember("index", index.details, index.number)

    def drop_index(self, index):
        self.forget(index.number)
        index.table.indexes.remove(index)
        self.pool.drop(f"{index.number}.db")

    def load_stats(self, number, details):
        table = next(table for table in self.tables.values()
                     if table.number == details["table"])
        load(table, dict(details))
        table.stats_numbers.append(number)

    def analyze(self, table, rows):
        """Replace what we know about a table."""
        self.forget_stats(table)
        for summary in analyze(table, rows):
            self.remember("stats", summary)

    def forget_stats(self, table):
        for number in table.stats_numbers:
            self.forget(number)
        table.stats_numbers.clear()
        table.stats.clear()

    def clean_up(self):
        """Delete files whose table or index is not in the catalog."""
        for name in os.listdir(self.pool.folder):
            number, dot, ending = name.partition(".")
            if ending == "db" and number.isdigit() and (
                    int(number) not in self.places):
                self.pool.open(name)
                self.pool.drop(name)

    def load_user(self, number, details):
        self.users[details["name"]] = details | {"number": number}

    def user(self, name):
        if name not in self.users:
            raise DatabaseError("42704", f'role "{name}" does not exist')
        return self.users[name]

    def change_user(self, name, **news):
        user = self.user(name)
        with self.pool.step():
            self.forget(user["number"])
            self.remember("user", user | news)

    def drop_user(self, name):
        self.forget(self.user(name)["number"])
        del self.users[name]

    def load_policy(self, number, details):
        self.policies.setdefault(details["table"], []).append(
            details | {"number": number})

    def drop_policy(self, table, name):
        for policy in self.policies.get(table.number, []):
            if policy["name"] == name:
                self.forget(policy["number"])
                self.policies[table.number].remove(policy)
                return
        raise DatabaseError("42704", f'policy "{name}" for table '
                            f'"{table.name}" does not exist')


def check_method(table, columns, unique, method, operators):
    """Refuse an index that does not make sense."""
    if method not in METHODS:
        raise DatabaseError(
            "42704", f'access method "{method}" does not exist')
    if operators and operators not in METHODS[method]:
        raise DatabaseError("42704", f'operator class "{operators}" does not '
                            f'exist for access method "{method}"')
    if method == "btree":
        return
    if unique or method == "hnsw" and len(columns) > 1:
        raise DatabaseError("0A000", f'access method "{method}" does not '
                            "support unique or multicolumn indexes")
    types = [f.type for name in columns
             for f in table.fields if f.name == name]
    if method == "hnsw" and not operators:
        raise DatabaseError(
            "42704", f"data type {types[0].name} has no default operator "
            f'class for access method "{method}"')
    for type_ in types:
        if not (is_vector(type_) if method == "hnsw" else type_ == TEXT):
            raise DatabaseError("42804", f'access method "{method}" does not '
                                f"accept data type {type_.name}")


METHODS = {"btree": (), "hnsw": OPERATORS, "bm25": ()}
