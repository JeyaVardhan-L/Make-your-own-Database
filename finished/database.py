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
from planner import Planner
from explain import explain
from sql import NULL, Select, Slot
from explain import measure
from copy import copy

from nodes import attach
from transactions import Transaction, Transactions
from sql import TRUE
import time
from vacuum import clean, worth_it
from users import make_secret, needs
from sql import FALSE, Call, Token, change
from itertools import islice

FORMAT = 9                         # changes when old data files are no use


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
        self.catalog.clean_up()
        self.lock = threading.RLock()
        self.transactions = Transactions(self.pool, self.lock)
        self.transaction = None    # until there is something to do
        self.settings = dict(SETTINGS)
        self.name, self.user = "", None        # see `login`

    def session(self):
        """The same database for one client, with its own transaction."""
        other = copy(self)
        other.settings = dict(self.settings)
        return other

    def close(self):
        self.lock.acquire()        # for good: nobody may work after this
        self.pool.close()

    def run(self, sql):
        """Give one result for every statement in `sql`."""
        try:
            statements = Parser(sql, self.name).statements()
            for i, statement in enumerate(statements, 1):
                with self.lock:
                    result = self.execute(statement)
                    if i == len(statements):
                        self.finish()
                yield result
        except Exception:
            with self.lock:
                self.give_up()
            raise

    def finish(self):
        """Commit, unless the client wants to do that itself."""
        if self.transaction and not self.transaction.block:
            self.run_commit()

    def give_up(self):
        """After an error, nothing of the transaction may count."""
        if self.transaction and self.transaction.block:
            self.transactions.end(self.transaction)
            self.transaction.failed = True
        else:
            self.run_rollback()

    def execute(self, statement):
        kind = type(statement).__name__.lower()
        run = getattr(self, "run_" + kind)
        ending = kind in ("commit", "rollback")
        if self.transaction and self.transaction.failed and not ending:
            raise DatabaseError("25P02", "current transaction is aborted, "
                                "commands ignored until end of transaction "
                                "block")
        if ending or kind == "begin":
            return run(statement)
        self.allow(statement)
        if kind in ALONE:
            self.stand_alone(ALONE[kind])
        if not self.transaction:
            self.transaction = Transaction(self.transactions)
        self.transaction.look()
        self.transaction.allows = self.allows
        if kind != "select":
            self.transaction.changes = True
        limit = self.settings["statement_timeout"]
        self.transaction.deadline = limit and time.perf_counter() + limit / 1000
        return run(statement)

    def login(self, name, known):
        """`known` means that the name has been proved."""
        self.name = name
        if known:
            self.user = name
            self.settings |= self.catalog.users[name]["limits"]

    def me(self):
        """The user's entry, or None for somebody who may do all."""
        if not self.catalog.users:
            return None
        if self.user is None:
            raise DatabaseError("28000", "there are users now, log in again")
        user = self.catalog.user(self.user)
        return None if user["owner"] else user

    def allow(self, statement):
        """Raise an error if the user may not do this."""
        user = self.me()
        if user is None:
            return
        for right, name in needs(statement):
            if right == "own":
                raise DatabaseError("42501", "only the owner of the database "
                                    "may do this")
            table = self.catalog.table(name)
            if right not in user["rights"].get(str(table.number), ()):
                raise DatabaseError(
                    "42501", f"permission denied for table {name}")

    def stand_alone(self, name):
        """These commands do not mix with transactions."""
        if self.transaction and self.transaction.block:
            raise DatabaseError("25001", f"{name} cannot run inside a "
                                "transaction block")
        self.finish()
        if name != "VACUUM":
            self.transactions.wait_for_all()

    def run_begin(self, statement):
        self.transaction = self.transaction or Transaction(self.transactions)
        self.transaction.block = True
        self.transaction.level = statement.level or self.transaction.level
        return Result("BEGIN")

    def run_commit(self, statement=None):
        if self.transaction and self.transaction.failed:
            return self.run_rollback()
        if self.transaction:
            done, self.transaction = self.transaction, None
            self.transactions.commit(done)
        return Result("COMMIT")

    def run_rollback(self, statement=None):
        if self.transaction:
            self.transactions.end(self.transaction)
            self.transaction = None
        return Result("ROLLBACK")

    def leave(self):
        """The client has gone. What it did not commit does not count."""
        with self.lock:
            self.run_rollback()

    def state(self):
        """What the client's prompt shows: idle, in a transaction, error."""
        if not self.transaction:
            return b"I"
        return b"E" if self.transaction.failed else b"T"

    def run_createtable(self, statement):
        fields = statement.fields
        for kind, columns in statement.keys:
            for name in columns:
                if name not in [field.name for field in fields]:
                    raise DatabaseError("42703", f'column "{name}" named in '
                                        "key does not exist")
            if kind == "primary":
                fields = [field._replace(required=field.required
                                         or field.name in columns)
                          for field in fields]
        table = statement.name
        keys = {f"{table}_pkey" if kind == "primary"
                else "_".join([table, *columns, "key"]): columns
                for kind, columns in statement.keys}
        for name in keys:
            self.catalog.free(name)
        self.make_table(table, fields, keys)
        return Result("CREATE TABLE")

    def make_table(self, table, fields, keys):
        with self.pool.step():
            self.catalog.create_table(table, fields)
            for name, columns in keys.items():
                self.catalog.add_index(self.catalog.new_index(
                    name, table, columns, unique=True))

    def run_createindex(self, statement):
        index = self.catalog.new_index(
            statement.name, statement.table, statement.columns,
            statement.unique, statement.method, statement.operators)
        try:
            index.build(self.transaction)
        except DatabaseError:          # two rows with the same value
            self.pool.drop(f"{index.number}.db")
            raise
        self.catalog.add_index(index)
        return Result("CREATE INDEX")

    def run_dropindex(self, statement):
        index = self.catalog.index(statement.name)
        if not index:
            raise DatabaseError(
                "42704", f'index "{statement.name}" does not exist')
        self.catalog.drop_index(index)
        return Result("DROP INDEX")

    def run_droptable(self, statement):
        self.catalog.drop_table(statement.name)
        return Result("DROP TABLE")

    def run_insert(self, statement):
        table = self.catalog.table(statement.table)
        chosen = statement.names or [field.name for field in table.fields]
        must_have(table, chosen)
        if statement.query:
            rows = self.rows_from(statement.query, table, chosen)
        else:
            rows = [self.new_row(table, chosen, row)
                    for row in statement.rows]
        for row in rows:
            table.insert(row, self.transaction)
        return Result(f"INSERT 0 {len(rows)}")

    def rows_from(self, query, table, chosen):
        """The rows of a query, brought into the shape of a table."""
        node, header = self.plan(query)
        slots = [Slot(i, type_, name)
                 for i, (name, type_) in enumerate(header)]
        if len(slots) > len(chosen):
            raise DatabaseError(
                "42601", "INSERT has more expressions than target columns")
        given = dict(zip(chosen, slots))
        runs = [assign(Compiler(), field, given.get(field.name, NULL)).run
                for field in table.fields]
        return [tuple([run(row) for run in runs]) for row in node.rows()]

    def new_row(self, table, chosen, trees):
        if len(trees) > len(chosen):
            raise DatabaseError(
                "42601", "INSERT has more expressions than target columns")
        given = dict(zip(chosen, trees))
        return tuple(assign(Compiler(), field, given[field.name]).run(())
                     if field.name in given else None
                     for field in table.fields)

    def plan(self, select):
        """The top step, and the names and types of the result."""
        planner = Planner(self.catalog, self.settings, self.rule)
        node, header = planner.select(select)
        attach(node, self.transaction)
        return node, header

    def run_select(self, select):
        node, header = self.plan(select)
        most = self.settings["max_rows"]
        rows = list(islice(node.rows(), most + 1) if most else node.rows())
        if most and len(rows) > most:
            raise DatabaseError("54000", f"the result has more than {most} "
                                "rows. Add a condition or a LIMIT")
        return Result(f"SELECT {len(rows)}", header, rows)

    def run_explain(self, statement):
        if not isinstance(statement.query, Select):
            raise DatabaseError("0A000", "EXPLAIN only knows SELECT")
        node, _ = self.plan(statement.query)
        if statement.analyze:
            measure(node)
            for _ in node.rows():
                pass
        return Result("EXPLAIN", [("QUERY PLAN", TEXT)],
                      [(line,) for line in explain(node, statement.analyze)])

    def run_analyze(self, statement):
        tables = ([self.catalog.table(statement.table)] if statement.table
                  else list(self.catalog.tables.values()))
        for table in tables:
            rows = list(table.scan(self.transaction.snapshot))
            self.catalog.analyze(table, rows)
        return Result("ANALYZE")

    def run_update(self, statement):
        table = self.catalog.table(statement.source.table)
        names = [name for name, _ in statement.changes]
        must_have(table, names)
        if len(set(names)) < len(names):
            raise DatabaseError("42601", "multiple assignments to same column")
        node, test = self.targets(statement)
        compiler, new = Compiler(node.columns), dict(statement.changes)
        runs = [assign(compiler, field,
                       new.get(field.name, Column(field.name))).run
                for field in table.fields]
        rows, count = list(node.rows()), 0     # find all of them first
        for row in table.claimed(rows, test, self.transaction):
            table.update(row[len(table.fields)],
                         tuple([run(row) for run in runs]), self.transaction)
            count += 1
        return Result(f"UPDATE {count}")

    def run_delete(self, statement):
        table = self.catalog.table(statement.source.table)
        node, test = self.targets(statement)
        rows, count = list(node.rows()), 0
        for row in table.claimed(rows, test, self.transaction):
            table.delete(row[len(table.fields)], self.transaction)
            count += 1
        return Result(f"DELETE {count}")

    def targets(self, statement):
        """The plan that finds the rows, and the condition by itself."""
        planner = Planner(self.catalog, self.settings, self.rule)
        node, where = planner.targets(statement.source, statement.where)
        attach(node, self.transaction)
        return node, Compiler(node.columns).condition(where or TRUE, "WHERE")

    def run_vacuum(self, statement):
        tables = ([self.catalog.table(statement.table)] if statement.table
                  else list(self.catalog.tables.values()))
        for table in tables:
            for _ in clean(table, self.transactions):
                self.transactions.pause()
                if self.catalog.tables.get(table.name) is not table:
                    break          # somebody has dropped it
        if statement.analyze:
            self.run_analyze(statement)
        return Result("VACUUM")

    def keep_clean(self, nap):
        """Look after the tables, again and again."""
        session = self.session()
        while True:
            time.sleep(nap)
            with self.lock:
                names = [table.name for table in self.catalog.tables.values()
                         if worth_it(table, self.transactions)]
            for name in names:
                name = name.replace('"', '""')
                try:
                    list(session.run(f'VACUUM ANALYZE "{name}"'))
                except DatabaseError:
                    pass           # it was dropped in the meantime

    def run_set(self, statement):
        name, value = statement.name, statement.value
        check_setting(name, value)
        limit = (self.me() or {"limits": {}})["limits"].get(name)
        if limit and not 0 < value <= limit:
            raise DatabaseError("42501", f'"{name}" can only be between 1 and '
                                f"{limit} for you")
        self.settings[name] = value
        return Result("SET")

    def run_alteruser(self, statement):
        name, value = statement.change.name, statement.change.value
        check_setting(name, value)
        limits = self.catalog.user(statement.name)["limits"]
        self.catalog.change_user(statement.name,
                                 limits=limits | {name: value})
        return Result("ALTER ROLE")

    def run_createuser(self, statement):
        name, users = statement.name, self.catalog.users
        if name in users:
            raise DatabaseError("42710", f'role "{name}" already exists')
        self.catalog.remember("user", make_secret(statement.password) | {
            "name": name, "owner": not users, "rights": {}, "limits": {}})
        if len(users) == 1:
            self.name = self.user = name
        return Result("CREATE ROLE")

    def run_dropuser(self, statement):
        if self.catalog.user(statement.name)["owner"]:
            raise DatabaseError("42501", "the owner has to stay")
        self.catalog.drop_user(statement.name)
        return Result("DROP ROLE")

    def run_grant(self, statement):
        number = str(self.catalog.table(statement.table).number)
        for name in statement.users:
            rights = self.catalog.user(name)["rights"]
            some, given = set(rights.get(number, ())), set(statement.rights)
            some = some | given if statement.give else some - given
            self.catalog.change_user(name, rights=rights | {
                number: sorted(some)})
        return Result("GRANT" if statement.give else "REVOKE")

    def run_createpolicy(self, statement):
        table = self.catalog.table(statement.table)
        Compiler(table.columns()).condition(statement.tree, "USING")
        if statement.user:
            self.catalog.user(statement.user)
        if any(policy["name"] == statement.name for policy
               in self.catalog.policies.get(table.number, ())):
            raise DatabaseError("42710", f'policy "{statement.name}" for '
                                f'table "{table.name}" already exists')
        self.catalog.remember("policy", {
            "table": table.number, "name": statement.name,
            "user": statement.user, "tokens": statement.tokens})
        return Result("CREATE POLICY")

    def run_droppolicy(self, statement):
        self.catalog.drop_policy(self.catalog.table(statement.table),
                                 statement.name)
        return Result("DROP POLICY")

    def rule(self, table, alias):
        """The condition for the rows this user may see, or None."""
        policies = self.catalog.policies.get(table.number)
        if self.me() is None or not policies:
            return None
        rule = FALSE
        for policy in policies:
            if policy["user"] in (None, self.user):
                parser = Parser("", self.name)
                parser.tokens = [Token(*token) for token in
                                 policy["tokens"]] + parser.tokens
                tree = parser.expression()
                rule = tree if rule is FALSE else Call("or", (rule, tree))
        return change(rule, lambda part: Column(part.name, alias)
                      if isinstance(part, Column) else None)

    def allows(self, table, row):
        """Refuse a new row that its writer would not see."""
        rule = self.rule(table, table.name)
        if rule:
            test = Compiler(table.columns()).condition(rule, "USING")
            if test(row + (None, None, None)) is not True:
                raise DatabaseError("42501", "new row violates row-level "
                                    "security policy for table "
                                    f'"{table.name}"')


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


def must_have(table, names):
    known = [field.name for field in table.fields]
    for name in names:
        if name not in known:
            raise DatabaseError("42703", f'column "{name}" of relation '
                                f'"{table.name}" does not exist')


ALONE = {"createtable": "CREATE TABLE", "createindex": "CREATE INDEX",
         "droptable": "DROP TABLE", "dropindex": "DROP INDEX",
         "vacuum": "VACUUM", "createuser": "CREATE USER",
         "dropuser": "DROP USER", "alteruser": "ALTER USER",
         "grant": "GRANT", "createpolicy": "CREATE POLICY",
         "droppolicy": "DROP POLICY"}


SETTINGS = {"hnsw.ef_search": 40, "statement_timeout": 0, "max_rows": 0}
RANGES = {"hnsw.ef_search": (1, 1000),         # 0 below means no limit
          "statement_timeout": (0, 2147483647), "max_rows": (0, 2147483647)}


def check_setting(name, value):
    if name not in SETTINGS:
        raise DatabaseError("42704", "unrecognized configuration "
                            f'parameter "{name}"')
    low, high = RANGES[name]
    if not low <= value <= high:
        raise DatabaseError(
            "22023", f"{value} is outside the valid range for parameter "
            f'"{name}" ({low} .. {high})')
