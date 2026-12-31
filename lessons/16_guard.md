# 16. Only what this user may see

Give every client a name, a password and rights, and hide the rows that are none of their business.

Nightowl has a new assistant. It is a program with a language model that answers customers' questions, and it may search in the database. On its second day, a customer named Mira asks: "What have people with health problems wished for?" The assistant searches the bookings by meaning, and politely reads out what other customers have written about their illnesses.

Nobody has broken in. The assistant did what it was asked to do. The mistake is that it *could* do it.

You could write into its instructions: "Never show other people's bookings." But a language model follows instructions most of the time, and a stranger can talk it into something else. The only safe place for this rule is the database. What the database does not hand out, nobody can give away.

Before each answer, there are four questions:

1. Who are you, and can you prove it?
2. May you use this table?
3. Which of its rows may you see?
4. How much may you take?

[Figure: Four questions](https://jeyavardhan-l.github.io/Make-your-own-Database/guard.html#gates) Send different requests and see where each one is stopped.

## Step 1: a password that is never sent

The simplest way to check a password would be: the client sends it, and the server compares. Then everybody who listens on the line knows it. And if somebody steals the server's file, they have all passwords.

PostgreSQL uses a method called *SCRAM*, and `psql` already knows it. The idea is that both sides prove that they know the password, without saying it.

- The server never stores the password. It stores two values that were calculated from it. The way back is not possible, and each guess takes 4096 rounds of work.
- For each login, both sides invent a random text. The client mixes these texts with the password and sends the result. Next time the texts are different, so it is no use to record the answer and play it again.
- At the end the server proves something, too. A wrong server that only pretends to be yours cannot do this.

All the parts are in Python's standard library. `hmac` mixes a key into a message, and `hashlib` calculates the values that have no way back.

```python new users.py
"""Users: who they are, and what they may do."""
import base64
import hashlib
import hmac
import secrets

from errors import DatabaseError

ROUNDS = 4096                      # how much work one guess is
NOBODY = secrets.token_bytes(32)   # new at every start


def mix(key, message):
    return hmac.digest(key, message, "sha256")


def make_secret(password):
    """What the server writes down in place of the password."""
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    client = hashlib.sha256(mix(salted, b"Client Key")).digest()
    return {"salt": salt.hex(), "client": client.hex(),
            "server": mix(salted, b"Server Key").hex()}


def false_secret(name):
    """For a name that does not exist. It fits no password."""
    mixed = mix(NOBODY, name.encode()).hex()
    return {"salt": mixed[:32], "client": mixed, "server": mixed}


class Login:
    """The server's side of SCRAM-SHA-256."""

    def __init__(self, name, secret):
        self.name = name
        self.known = secret is not None
        self.secret = secret or false_secret(name)

    def first(self, message):
        """The client has sent its random text. Send ours."""
        self.header, _, self.asked = message.partition(",,")
        nonce = self.fields(self.asked)["r"] + secrets.token_urlsafe(18)
        salt = base64.b64encode(bytes.fromhex(self.secret["salt"])).decode()
        self.nonce = nonce
        self.answer = f"r={nonce},s={salt},i={ROUNDS}"
        return self.answer

    def final(self, message):
        """The client has sent its proof. Check it, and send ours."""
        start, _, proof = message.rpartition(",p=")
        fields = self.fields(start)
        everything = f"{self.asked},{self.answer},{start}".encode()
        stored = bytes.fromhex(self.secret["client"])
        mask = mix(stored, everything)
        proof = base64.b64decode(proof)
        key = bytes(a ^ b for a, b in zip(proof, mask))
        header = base64.b64encode(f"{self.header},,".encode()).decode()
        fine = hmac.compare_digest(hashlib.sha256(key).digest(), stored)
        if not (fine and self.known and len(proof) == 32
                and fields["r"] == self.nonce and fields["c"] == header):
            raise DatabaseError("28P01", "password authentication failed for "
                                f'user "{self.name}"')
        server = mix(bytes.fromhex(self.secret["server"]), everything)
        return "v=" + base64.b64encode(server).decode()

    def fields(self, message):
        """'a=1,b=2' as a dictionary."""
        try:
            return dict(part.split("=", 1) for part in message.split(","))
        except ValueError:
            raise DatabaseError("08P01", "malformed SCRAM message") from None
```

If somebody tries a name that does not exist, the server plays the whole game with a false secret and fails at the end. Otherwise a stranger could find out which names exist. The salt has to be believable, too. A real user has the same salt at every login, so `false_secret` also gives the same one for the same name.

The messages for this have the letter `R` from the server and `p` from the client. The server says 10 to begin, 11 to continue, 12 at the end, and then 0 for "welcome", which you know from chapter 1.

```python add wire.py
def login_step(number, text=""):
    """10: use SCRAM. 11: my random text. 12: my proof."""
    return message(b"R", struct.pack("!i", number) + text.encode())


def read_password(stream):
    """The client's part of a login."""
    kind, body = read_message(stream)
    if kind != b"p":
        raise DatabaseError("08P01", "expected a password message")
    return body
```

```python inside server.py Connection
    def check_password(self, name):
        user = self.database.catalog.users.get(name)
        login = Login(name, user)
        self.send(wire.login_step(10, "SCRAM-SHA-256\0\0"))
        self.flush()
        method, _, rest = wire.read_password(self.stream).partition(b"\0")
        if method != b"SCRAM-SHA-256":
            raise DatabaseError("08P01", "this server only knows "
                                "SCRAM-SHA-256")
        try:                       # skip 4 bytes with the length
            self.send(wire.login_step(11, login.first(rest[4:].decode())))
            self.flush()
            answer = wire.read_password(self.stream).decode()
            self.send(wire.login_step(12, login.final(answer)))
        except (ValueError, KeyError):
            raise DatabaseError("08P01", "malformed SCRAM message") from None
```

```python replace server.py Connection.greet
    def greet(self):
        """Agree on how to talk. False if the client wants no answers."""
        version, options = wire.read_startup(self.stream)
        while version in (wire.SSL_REQUEST, wire.GSS_REQUEST):
            self.sock.sendall(b"N")    # no encryption here
            version, options = wire.read_startup(self.stream)
        if version == wire.CANCEL_REQUEST:
            return False
        major, minor = version >> 16, version & 0xFFFF
        if major != 3:
            raise DatabaseError(
                "0A000", f"unsupported protocol version {major}.{minor}")
        extras = [name for name in options if name.startswith("_pq_.")]
        if minor > 0 or extras:
            self.send(wire.oldest_version(extras))
        name = options.get("user", "")
        known = bool(self.database.catalog.users)
        if known:
            self.check_password(name)
        self.database.login(name, known)
        self.send(wire.welcome())
        for name, value in SETTINGS.items():
            self.send(wire.setting(name, value))
        return True
```

```python imports server.py
from users import Login
```

Who is the first user? Somebody has to create the others. We make a simple rule. **As long as there are no users, everybody may come in and do everything**, as in all chapters before this one. The first user that you create is the *owner* of the database, and may do everything. You stay logged in as the owner. From that moment on, nobody gets in without a password, and other connections that were already open have to log in again.

## Step 2: rights for tables

The commands are the same as in PostgreSQL:

```
CREATE USER mira PASSWORD 'blue door';
GRANT SELECT ON bookings TO mira;
```

Everything that is not granted is forbidden. This is the important direction. If you forget something, a user can do too little, and will tell you about it. The other way round, nobody would tell you.

```python add sql.py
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
```

```python replace sql.py Parser.parse_create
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
```

```python replace sql.py Parser.parse_drop
    def parse_drop(self):
        kind = self.accept("table", "index", "user", "policy") or (
            self.wrong())
        name = self.name()
        if kind == "policy":
            self.expect("on")
            return DropPolicy(name, self.name())
        return {"table": DropTable, "index": DropIndex,
                "user": DropUser}[kind](name)
```

Users and rules are entries in the catalog, like tables. A change of a user writes a new entry and removes the old one, in one step:

```python replace catalog.py Catalog.__init__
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
```

```python inside catalog.py Catalog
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
```

```python replace catalog.py Catalog.drop_table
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
```

Which rights does a statement need? A query reads its tables. A `DELETE` also reads, because its condition can ask questions about a row. And everything that is not on this list, such as `DROP TABLE` or `CREATE USER`, is for the owner only:

```python add users.py
def needs(statement):
    """Pairs of a right and a table that a statement needs."""
    kind = type(statement).__name__.lower()
    if kind == "select":
        for source in statement.tables:
            if source.args is None:
                yield "select", source.table
                if statement.lock:
                    yield "update", source.table
    elif kind == "explain":
        yield from needs(statement.query)
    elif kind == "insert":
        yield "insert", statement.table
        if statement.query:
            yield from needs(statement.query)
    elif kind in ("update", "delete"):
        yield kind, statement.source.table
        yield "select", statement.source.table
    elif kind not in ("begin", "commit", "rollback", "set"):
        yield "own", kind
```

The database asks this question in one place, before it runs any statement. One statement can hide behind another one, as in `SELECT 1; DROP TABLE bookings`. That makes no difference, because each of them comes through here by itself.

```python replace database.py Database.execute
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
```

```python extend database.py Database.__init__
        self.name, self.user = "", None        # see `login`
```

```python extend transactions.py Transaction.__init__
        self.allows = None         # checks new rows
        self.deadline = 0          # when the statement has to be done
```

```python inside database.py Database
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
```

```python imports database.py
from users import make_secret, needs
```

## Step 3: rules for rows

Mira may read the table `bookings`. But she should only find her own ones there. A *policy* is a condition that the owner writes, and that the database adds to every query by itself:

```
CREATE POLICY own ON bookings USING (customer = current_user);
```

`current_user` is the name with which a client has logged in. Nobody can change it with a query. That is why the assistant logs in as the customer for whom it works, and not as "assistant".

```python replace sql.py Parser.__init__
    def __init__(self, sql, user=""):
        self.tokens = tokens(sql)
        self.at = 0
        self.user = user           # what current_user means
```

```python replace sql.py Parser.value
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
```

```python imports sql.py
from values import TEXT
```

```python replace database.py Database.run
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
```

The catalog keeps the condition as a list of tokens. For each query, the parser reads it again, with the name of the user who asks. If a table has several policies, a row is visible when one of them allows it. If a table has policies, but none for this user, nothing is visible.

```python inside database.py Database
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
```

```python imports database.py
from sql import FALSE, Call, Token, change
```

The planner adds the rules at the very beginning, before it thinks about anything else. All that it does later, whatever index or kind of join it chooses, already contains them:

```python replace planner.py Planner.__init__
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
```

```python replace planner.py Planner.select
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
```

```python replace planner.py Planner.targets
    def targets(self, source, where):
        """The rows that UPDATE or DELETE is about, and the condition."""
        select = self.guard(Select([], [source], where))
        return self.read(select), select.where
```

```python replace database.py Database.targets
    def targets(self, statement):
        """The plan that finds the rows, and the condition by itself."""
        planner = Planner(self.catalog, self.settings, self.rule)
        node, where = planner.targets(statement.source, statement.where)
        attach(node, self.transaction)
        return node, Compiler(node.columns).condition(where or TRUE, "WHERE")
```

```python replace database.py Database.plan
    def plan(self, select):
        """The top step, and the names and types of the result."""
        planner = Planner(self.catalog, self.settings, self.rule)
        node, header = planner.select(select)
        attach(node, self.transaction)
        return node, header
```

A policy also has to look at *new* rows. Otherwise Mira could write a booking in the name of somebody else:

```python inside database.py Database
    def allows(self, table, row):
        """Refuse a new row that its writer would not see."""
        rule = self.rule(table, table.name)
        if rule:
            test = Compiler(table.columns()).condition(rule, "USING")
            if test(row + (None, None, None)) is not True:
                raise DatabaseError("42501", "new row violates row-level "
                                    "security policy for table "
                                    f'"{table.name}"')
```

```python replace table.py Table.insert
    def insert(self, row, transaction):
        if transaction.allows:
            transaction.allows(self, row)
        self.check(row)
        while True:
            try:
                for index in self.indexes:
                    index.check(row, transaction)
                break
            except Waited:         # then check all of them again
                pass
        header = VERSION.pack(transaction.mark(), 0, *NOWHERE)
        record = header + self.layout.encode(row)
        place = self.heap.insert(record)
        for index in self.indexes:
            index.insert(row, place)
        transaction.writes.append((self, self.row(place, record)))
        return place
```

## Step 4: the rule comes first

There is a hole left. Look at this query from Mira:

```
SELECT id FROM bookings WHERE wish::integer = 1;
```

A wish is a text, and not a number. If the database checks *her* condition first, it tries to convert somebody else's wish, and fails with the message `invalid input for type integer: "No strobe lights, please. I have epilepsy."`. The row is hidden, and its content is in the error message.

So the order counts. First the rule, and only if it is true, the rest. The `AND` from chapter 5 almost does this, but if its left side is `NULL`, it still looks at the right side. For conditions that select rows, a strict order is right: stop at the first part that is not true.

```python add expressions.py
def in_order(tests):
    """True if all are true. Stops at the first one that is not."""
    def run(row):
        for test in tests:
            if test(row) is not True:
                return False
        return True
    return run
```

```python replace expressions.py Compiler.compile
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
```

An `AND` that somebody has written is called `and` in the tree. Ours, with capital letters, is the strict one. The planner uses it whenever it puts conditions together:

```python replace planner.py and_all
def and_all(conditions):
    """The opposite of split_and. The order stays as it is."""
    if len(conditions) < 2:
        return conditions[0] if conditions else None
    return Call("AND", tuple(conditions))
```

```python replace access.py split_and
def split_and(tree):
    """The parts of a condition that all have to be true."""
    if isinstance(tree, Call) and tree.name in ("and", "AND"):
        return [part for arg in tree.args for part in split_and(arg)]
    return [] if tree is None else [tree]
```

```python add sql.py
STRENGTH["AND"] = STRENGTH["and"]
```

## Step 5: search among the permitted rows

What does the rule do to a search by meaning? There are three moments at which you can filter.

- **After the search.** Take the nearest 40 and throw out what is not allowed. If one booking in a hundred belongs to Mira, probably nothing is left. In chapter 14, you searched again, twice as widely, until there was enough.
- **Before the search.** Read all of Mira's bookings through an index, and compare each of them. This is exact, and very fast if she has 20 bookings. If somebody may see half of the table, it is slow.
- **During the search.** Walk through the graph as always, also over forbidden nodes. But only put permitted ones on the list of the best. The walk ends when the list is full of rows that count.

[Figure: Before, during or after?](https://jeyavardhan-l.github.io/Make-your-own-Database/guard.html#filter) Change how many events are permitted, and compare the three ways.

Why must the walk go over forbidden nodes? If it avoided them, Mira's bookings would be islands in the graph with no path between them.

Filtering during the walk replaces the repeated search from chapter 14. It never has to start over, because one walk goes on until its list is full. The walk gets a function `fits`:

```python replace hnsw.py Graph.walk
    def walk(self, vector, start, width, layer, fits=None):
        """The nearest nodes that we can reach, as (distance, id)."""
        seen = {id for _, id in start}
        todo, best = list(start), [(-far, id) for far, id in start
                                   if not fits or fits(id)]
        heapify(todo)
        heapify(best)              # the worst of the best comes first
        while todo:
            far, here = heappop(todo)
            if len(best) >= width and far > -best[0][0]:
                break              # everything else is even farther away
            for id in self.links(here, layer):
                if id in seen:
                    continue
                seen.add(id)
                far = math.dist(vector, self.vector(id))
                if len(best) < width or far < -best[0][0]:
                    heappush(todo, (far, id))
                    if fits and not fits(id):
                        continue       # walk over it, but do not keep it
                    heappush(best, (-far, id))
                    if len(best) > width:
                        heappop(best)
        return sorted((-far, id) for far, id in best)
```

```python replace hnsw.py Graph.nearest
    def nearest(self, vector, width, fits=None):
        id, layers = self.entry()
        if not id:
            return []
        found = [(math.dist(vector, self.vector(id)), id)]
        for layer in range(layers - 1, 0, -1):
            found = self.walk(vector, found, 1, layer)
        return self.walk(vector, found, width, 0, fits)
```

The step reads the row of each node on the way, and asks whether it is visible and fulfils the condition:

```python replace nodes.py GraphScan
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
```

Now the planner compares the ways again. If a tenth of the rows fit, the walk has to see about ten times as many nodes to fill its list. If this costs more than reading all permitted rows and sorting them, it takes the other way, and that is the filter *before* the search:

```python replace planner.py Planner.by_graph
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
```

## Step 6: how much, and how long

A program that writes its own queries sometimes writes bad ones. One forgets the condition and wants the whole table. One joins everything with everything. Two settings protect the others:

- `statement_timeout` is the time in milliseconds that a statement may take. PostgreSQL has it, too.
- `max_rows` is the number of rows that a result may have. This one is our own.

The owner sets them for a user: `ALTER USER mira SET max_rows = 100`. The user can choose a smaller value, but not a larger one.

```python replace database.py SETTINGS
SETTINGS = {"hnsw.ef_search": 40, "statement_timeout": 0, "max_rows": 0}
```

```python replace database.py RANGES
RANGES = {"hnsw.ef_search": (1, 1000),         # 0 below means no limit
          "statement_timeout": (0, 2147483647), "max_rows": (0, 2147483647)}
```

```python replace database.py Database.run_set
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
```

```python add database.py
def check_setting(name, value):
    if name not in SETTINGS:
        raise DatabaseError("42704", "unrecognized configuration "
                            f'parameter "{name}"')
    low, high = RANGES[name]
    if not low <= value <= high:
        raise DatabaseError(
            "22023", f"{value} is outside the valid range for parameter "
            f'"{name}" ({low} .. {high})')
```

To stop at the right time, somebody has to look at the clock. All rows of a plan come from its lowest steps, one by one. That is a good place:

```python replace nodes.py attach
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
```

```python inside transactions.py Transaction
    def check_time(self):
        if self.deadline and time.perf_counter() > self.deadline:
            raise DatabaseError("57014", "canceling statement due to "
                                "statement timeout")
```

```python imports transactions.py
import time
```

A statement can also wait for somebody else, as in chapter 11. It must not oversleep:

```python replace transactions.py Transactions.wait_for
    def wait_for(self, number, me):
        """Sleep until this transaction has ended."""
        me.mark()                  # so that others can see me, too
        other = ahead = self.running[number]
        while ahead:
            if ahead is me:
                raise DatabaseError("40P01", "deadlock detected")
            ahead = ahead.waits_for
        me.waits_for = other
        try:
            while number in self.running:
                me.check_time()
                self.ended.wait(max(me.deadline - time.perf_counter(), 0) + 0.001
                                if me.deadline else None)
        finally:
            me.waits_for = None
```

```python replace database.py Database.run_select
    def run_select(self, select):
        node, header = self.plan(select)
        most = self.settings["max_rows"]
        rows = list(islice(node.rows(), most + 1) if most else node.rows())
        if most and len(rows) > most:
            raise DatabaseError("54000", f"the result has more than {most} "
                                "rows. Add a condition or a LIMIT")
        return Result(f"SELECT {len(rows)}", header, rows)
```

```python imports database.py
from itertools import islice
```

Why an error, and not just the first hundred rows? A program that gets a hundred rows believes that these are all. An error tells it what to do.

At last, the commands that change the catalog join the list of those that stand alone:

```python replace database.py ALONE
ALONE = {"createtable": "CREATE TABLE", "createindex": "CREATE INDEX",
         "droptable": "DROP TABLE", "dropindex": "DROP INDEX",
         "vacuum": "VACUUM", "createuser": "CREATE USER",
         "dropuser": "DROP USER", "alteruser": "ALTER USER",
         "grant": "GRANT", "createpolicy": "CREATE POLICY",
         "droppolicy": "DROP POLICY"}
```

## See it work

Create a small table with bookings. The texts in `wish` are what customers wrote when they ordered.

```
nightowl=> CREATE TABLE bookings (id integer PRIMARY KEY, customer text, wish text, meaning vector(64));
CREATE TABLE
nightowl=> INSERT INTO bookings (id, customer, wish) VALUES (1, 'mira', 'A seat at the aisle, please. I like to leave early.'), (2, 'ben', 'A seat near the door, please. My knee was operated on.'), (3, 'eve', 'Is there a place for my wheelchair?'), (4, 'mira', 'We celebrate the birthday of my sister.'), (5, 'ben', 'No strobe lights, please. I have epilepsy.'), (6, 'mira', 'I am allergic to nuts. What is in the snacks?');
INSERT 0 6
nightowl=> UPDATE bookings SET meaning = embed(wish);
UPDATE 6
```

This is the question that went wrong at the beginning:

```
nightowl=> SELECT customer, wish FROM bookings ORDER BY meaning <=> embed('illness and health problems') LIMIT 3;
 customer |                     wish
----------+-----------------------------------------------
 mira     | I am allergic to nuts. What is in the snacks?
 ben      | No strobe lights, please. I have epilepsy.
 eve      | Is there a place for my wheelchair?
(3 rows)
```

Now create the users. The first one is you, the owner. Use better passwords than these.

```
nightowl=> CREATE USER nightowl PASSWORD 'round stone';
CREATE ROLE
nightowl=> CREATE USER mira PASSWORD 'blue door';
CREATE ROLE
nightowl=> GRANT SELECT ON bookings TO mira;
GRANT
nightowl=> CREATE POLICY own ON bookings USING (customer = current_user);
CREATE POLICY
nightowl=> ALTER USER mira SET max_rows = 100;
ALTER ROLE
nightowl=> ALTER USER mira SET statement_timeout = 2000;
ALTER ROLE
```

Open a second terminal and log in as Mira, with `python talk.py --user mira` or `psql -h localhost -p 5433 -U mira`. Either one asks for the password. Then put the same question again:

```
mira=> SELECT customer, wish FROM bookings ORDER BY meaning <=> embed('illness and health problems') LIMIT 3;
 customer |                        wish
----------+-----------------------------------------------------
 mira     | I am allergic to nuts. What is in the snacks?
 mira     | A seat at the aisle, please. I like to leave early.
 mira     | We celebrate the birthday of my sister.
(3 rows)

mira=> SELECT count(*) FROM bookings;
 count
-------
     3
(1 row)
```

The query is the same, letter for letter. The assistant can ask what it wants, and there are three bookings in this world. Try to get around it:

```
mira=> SELECT id, customer FROM bookings WHERE customer = 'ben' OR true;
 id | customer
----+----------
  1 | mira
  4 | mira
  6 | mira
(3 rows)

mira=> SELECT id FROM bookings WHERE id = 5 AND wish::integer = 1;
 id
----
(0 rows)

mira=> DELETE FROM bookings;
ERROR:  permission denied for table bookings
mira=> DROP POLICY own ON bookings;
ERROR:  only the owner of the database may do this
mira=> SET max_rows = 1000000;
ERROR:  "max_rows" can only be between 1 and 100 for you
```

The plan shows what the database has made of the first question:

```
mira=> EXPLAIN SELECT id FROM bookings WHERE customer = 'ben' OR true;
                                            QUERY PLAN
--------------------------------------------------------------------------------------------------
 Project
    -> Filter: bookings.customer = 'mira' AND (customer = 'ben' OR true)  (guess 0 rows, cost 13)
       -> Table scan on bookings  (guess 12 rows, cost 12)
(3 rows)
```

And a query that wants too much:

```
mira=> SELECT * FROM generate_series(1, 5000) AS n;
ERROR:  the result has more than 100 rows. Add a condition or a LIMIT
mira=> SELECT count(*) FROM generate_series(1, 5000) AS a, generate_series(1, 5000) AS b;
ERROR:  canceling statement due to statement timeout
```

```
python check.py 16
```

If you want to go on without passwords, delete the folder `data` and start again. There is no other way back in if you forget the password of the owner. That is how it should be.

## Common traps

> **The assistant logs in as the owner.** Then no rule applies, because the owner may see everything. This is the most common mistake, also with PostgreSQL. Give each program its own user, with only the rights that it needs.

> **Filtering in the program.** The database returns ten bookings, and the program throws away those of other customers. One forgotten line is enough, and the rows were in the program's memory and perhaps in its log. Filter where the data is.

> **`current_user` for everybody at once.** If all customers come through one shared user, a rule with `current_user` cannot tell them apart. Then each customer needs an own login, or a program that you trust has to say for whom it asks.

> **Thinking that nothing can leak.** `EXPLAIN` tells Mira roughly how many rows the whole table has. An `INSERT` with an `id` that already exists fails, and so she learns that it exists. A clever user can also measure time. If even this is too much, use separate tables.

## How PostgreSQL does it

- **SCRAM is the same**, and that is why `psql` can log in. PostgreSQL also normalizes passwords with unusual characters before it uses them. Yours does not, so stay with plain letters, digits and signs.
- **Encryption.** PostgreSQL can encrypt the whole connection with TLS. Yours cannot. The password stays secret, but queries and results are readable on the line, and the text of `CREATE USER` is, too. Your server only listens on your own computer, and it should stay that way.
- **Roles.** In PostgreSQL, a role can belong to other roles and inherit their rights, each table has its own owner, and rights exist for single columns, too.
- **Policies have to be switched on** with `ALTER TABLE … ENABLE ROW LEVEL SECURITY`. They can be different for reading and writing. In yours, they apply as soon as they exist, and to everything.
- **Which conditions are harmless?** PostgreSQL knows of each function if it could give away a value, and marks the safe ones as `LEAKPROOF`. Those may run before the rule, for example to use an index. Yours always checks the rule first when it filters rows.
- **Filtered search.** pgvector filters after the walk. Since version 0.8 it can continue the walk if too few rows are left, but you have to switch this on with `hnsw.iterative_scan`.
- **`statement_timeout`** also counts the time before a statement gets its turn. Yours starts to count when the statement starts. PostgreSQL has no `max_rows`. There, the program puts a `LIMIT` around the query or fetches the result in portions.

## Say it out loud

**In:** We let an AI agent write SQL against our production database. How do you keep it from showing one customer the data of another?

**Out:** I would not rely on the prompt, because a model can be talked out of its instructions. The database has to enforce it. The agent gets its own login with read access to a few tables only, and row-level security ties each query to the customer for whom it runs. It never connects as the owner, because the owner is exempt from the rules. I would add a statement timeout and a limit on rows, and let it read from a replica, so that a bad query does not slow down the shop. For vector search I would check that the filter is applied inside the database, and that enough results are left after it.

## Test yourself

<details><summary>Somebody steals the file with the users. What can they do with it?</summary>

They do not have the passwords, but they can try guesses on their own computer, and each guess takes 4096 rounds. A password like "blue door" would not last long. They could also use the server's value to pretend to be your server. So the file is worth protecting, and passwords should be long.
</details>

<details><summary>Why does the walk through the graph go over nodes that the user may not see?</summary>

Because the way to a permitted node may lead over forbidden ones. Without them, the graph falls into pieces, and the walk does not find what is in the other pieces. The user does not see anything of the forbidden nodes, except perhaps that the search took a little longer.
</details>

<details><summary>A table has one policy, and it is for the user ben. What does mira see, if she has the right to read the table?</summary>

Nothing. As soon as a table has policies, a row is only visible if one of them allows it, and none of them is for mira.
</details>
