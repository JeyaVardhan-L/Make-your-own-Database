# 11. The same seat

Let people wait for each other, notice when they wait in a circle, and offer a level at which nothing can go wrong.

Rain Trio sells numbered seats now. At eight in the morning, Ana and Bo both click on seat A12. The program looks at the seat for each of them, finds it free, and writes the name of the buyer. Both get a ticket for A12.

Neither of the two programs made an obvious mistake. Each looked first and wrote afterwards. But both looked before either had written.

So far, your database has only one answer when two transactions want the same row: an error. In this chapter it learns to wait. Then you will see which problems waiting solves, and which it does not.

## Three stories

[Figure: Two at the same time](https://jeyavardhan-l.github.io/Make-your-own-Database/locks.html#duet) Go through three encounters, one statement at a time.

**The same seat.** Bo's update meets a row that Ana has changed and not committed yet. Nobody can know if Ana's change will count. So Bo waits until Ana is finished, and then looks at the row again.

**A deadlock.** Ana has changed row 1 and wants row 2. Bo has changed row 2 and wants row 1. Each waits for the other, forever. Somebody has to notice this and send one of them away.

**The empty door.** Somebody must be at the door during a concert. Kim and Lee are both on duty, and both want to go home. Each checks that the other is still there and signs off. They changed different rows, so nobody waited, and now the door is empty. This is called *write skew*, and no waiting for rows can prevent it.

## Step 1: wait

A transaction that meets a change of somebody else sleeps until the other one has ended. Python has a tool for this, the `Condition`. Its method `wait` gives the lock away, so that others can work, and takes it again when somebody calls `notify_all`.

```python replace transactions.py Transactions
class Transactions:
    """Who is still at work, who has committed, and who waits for whom."""

    def __init__(self, pool, lock):
        self.file = pool.open("transactions.db")
        self.next = max(self.file.count * ROOM, 1)
        self.running = {}          # number -> Transaction
        self.ended = Condition(lock)
        self.locks = {}            # (table, place) -> Transaction
        self.active = set()        # everybody with a snapshot
        self.recent = []           # who committed lately, and what changed

    def new_number(self, transaction):
        number, self.next = self.next, self.next + 1
        if number // ROOM == self.file.count:
            self.file.add()
        self.running[number] = transaction
        return number

    def committed(self, number):
        page, at = divmod(number, ROOM)
        return self.file.read(page).data[START + at] == 1

    def commit(self, transaction):
        try:
            if transaction.number:
                self.check_reads(transaction)
                n, at = divmod(transaction.number, ROOM)
                with self.file.change(n) as page:
                    page.data[START + at] = 1
                self.recent.append((transaction.number, transaction.writes))
            self.file.pool.save()  # rule 2: only now is it a promise
        finally:
            self.end(transaction)

    def end(self, transaction):
        """Without a commit before it, this is a rollback."""
        self.running.pop(transaction.number, None)
        self.active.discard(transaction)
        for key in transaction.locks:
            self.locks.pop(key, None)
        transaction.locks.clear()
        self.forget()
        self.ended.notify_all()

    def counts(self, number, me):
        """Does this transaction's work count? Mine does."""
        if number == 0:
            return False           # nobody
        if number == me.number:
            return True
        if number in self.running:
            self.wait_for(number, me)
            raise Waited
        return self.committed(number)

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
                self.ended.wait()
        finally:
            me.waits_for = None

    def wait_for_all(self):
        while self.running:
            self.ended.wait()


class Waited(Exception):
    """Somebody was in the way, and now they have ended. Look again."""
```

```python imports transactions.py
from threading import Condition
```

The deadlock check is the loop in `wait_for`. Before Bo starts to wait for Ana, he asks: for whom is Ana waiting? And for whom is that person waiting? If this chain leads back to Bo, he must not wait. He gets an error, his transaction is over, and the others can go on.

[Figure: Who waits for whom](https://jeyavardhan-l.github.io/Make-your-own-Database/locks.html#circle) Let transactions wait for each other, until somebody would close the circle.

Why does `counts` raise `Waited` instead of simply going on? Because time has passed. While we slept, others have changed the tables. Whatever we had read before may be wrong now. So everybody who calls `counts` has to start their check from the beginning.

```python replace transactions.py Transaction.__init__
    def __init__(self, manager):
        self.manager = manager
        self.number = 0            # until the first change
        self.block = False         # started with BEGIN
        self.failed = False
        self.level = "read committed"
        self.snapshot = None
        self.waits_for = None
        self.locks = []            # rows that nobody else may change
        self.reads, self.writes = [], []           # see step 4
```

```python replace transactions.py Transaction.look
    def look(self):
        """Before every statement: take a snapshot, if it is time."""
        if self.snapshot is None or self.level == "read committed":
            self.snapshot = Snapshot(self)
            self.manager.active.add(self)
```

## Step 2: look again

After waiting, Bo looks at the row again. There are four possibilities:

- **Ana rolled back.** The old version is still the current one, and Bo can change it.
- **Ana committed, and Bo is at READ COMMITTED.** Bo goes on with the newest version. But first he checks his condition again, because the row may not fit any more.
- **Ana committed a deletion.** There is no row left, and Bo skips it.
- **Ana committed, and Bo has an older snapshot that he must keep.** Then he gets the error 40001 from chapter 9.

To find the newest version, follow the pointer that every old version carries.

```python inside table.py Table
    def claim(self, place, transaction):
        """Wait until nobody else is changing this row. Gives the place
        of the newest version, or None if there is none any more."""
        manager = transaction.manager
        while True:
            _, removed_by, *newer = VERSION.unpack_from(
                self.heap.read(place))
            holder = manager.locks.get((self.number, place), transaction)
            if holder is not transaction:
                manager.wait_for(holder.number, transaction)
            elif removed_by in manager.running and (
                    removed_by != transaction.number):
                manager.wait_for(removed_by, transaction)
            elif not manager.counts(removed_by, transaction):
                return place
            elif removed_by == transaction.number:
                return None
            elif transaction.level != "read committed":
                raise DatabaseError("40001", "could not serialize access "
                                    "due to concurrent update")
            elif tuple(newer) == NOWHERE:
                return None
            else:
                place = tuple(newer)

    def claimed(self, rows, test, transaction):
        """The newest versions of these rows, if they still fit."""
        for row in rows:
            old = row[len(self.fields)]
            place = self.claim(old, transaction)
            if place and place != old:
                row = self.row(place, self.heap.read(place))
            if place and (place == old or test(row) is True):
                yield row
```

```python replace table.py Table.insert
    def insert(self, row, transaction):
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

```python replace table.py Table.delete
    def delete(self, place, transaction, newer=NOWHERE):
        """Write down who removed a version. It stays where it is."""
        record = self.heap.read(place)
        made_by, *_ = VERSION.unpack_from(record)
        self.heap.overwrite(place, VERSION.pack(
            made_by, transaction.mark(), *newer))
        if newer == NOWHERE:       # note it once
            transaction.writes.append((self, self.row(place, record)))
```

```python imports table.py
from transactions import Waited
```

Both now note what they did in `transaction.writes`. Step 4 will need these notes. `update` does not have to look for conflicts any more, because `claim` has done that:

```python replace table.py Table.update
    def update(self, place, row, transaction):
        """Remove the old version, add a new one, and connect them."""
        self.delete(place, transaction)
        newer = self.insert(row, transaction)
        self.delete(place, transaction, newer)
```

`UPDATE` and `DELETE` now claim each row before they touch it:

```python replace database.py Database.run_update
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
```

```python replace database.py Database.run_delete
    def run_delete(self, statement):
        table = self.catalog.table(statement.source.table)
        node, test = self.targets(statement)
        rows, count = list(node.rows()), 0
        for row in table.claimed(rows, test, self.transaction):
            table.delete(row[len(table.fields)], self.transaction)
            count += 1
        return Result(f"DELETE {count}")
```

```python replace database.py Database.targets
    def targets(self, statement):
        """The plan that finds the rows, and the condition by itself."""
        node = Planner(self.catalog).targets(statement.source,
                                             statement.where)
        attach(node, self.transaction)
        return node, Compiler(node.columns).condition(
            statement.where or TRUE, "WHERE")
```

```python imports database.py
from sql import TRUE
```

```python add sql.py
TRUE = Constant(True, BOOLEAN)
```

The transactions need the lock of the database, and changes to the catalog can wait now instead of giving up:

```python replace database.py Database.__init__
    def __init__(self, folder, pages=1024):
        self.pool = Pool(folder, pages)
        check_format(folder)
        self.catalog = Catalog(self.pool)
        self.catalog.clean_up()
        self.lock = threading.RLock()
        self.transactions = Transactions(self.pool, self.lock)
        self.transaction = None    # until there is something to do
```

```python replace database.py Database.stand_alone
    def stand_alone(self, name):
        """Changes to the catalog do not mix with transactions."""
        if self.transaction and self.transaction.block:
            raise DatabaseError("25001", f"{name} cannot run inside a "
                                "transaction block")
        self.finish()
        self.transactions.wait_for_all()
```

## Step 3: lock what you have only read

Now to seat A12. There are two good ways to sell it.

The first is to put the question into the update:

```
UPDATE seats SET buyer = 'Bo' WHERE id = 'A12' AND buyer IS NULL;
```

Bo waits for Ana, looks at the newest version, checks the condition again, and finds that the seat has a buyer. The answer is `UPDATE 0`, and the program knows that Bo was too late.

The second way is for programs that must think between reading and writing. `SELECT … FOR UPDATE` reads a row and locks it at the same time. Everybody else who wants to change or lock it has to wait.

```python replace sql.py Select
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
```

```python replace sql.py Parser.parse_select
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
```

```python add nodes.py
class LockRows(Node):
    """Nobody else may change these rows until we are done."""

    def __init__(self, source, table, test):
        self.source, self.columns = source, source.columns
        self.table, self.test = table, test

    def rows(self):
        me = self.transaction
        for row in self.table.claimed(list(self.source.rows()),
                                      self.test, me):
            key = self.table.number, row[len(self.table.fields)]
            if me.manager.locks.get(key) is not me:
                me.mark()
                me.manager.locks[key] = me
                me.locks.append(key)
            yield row
```

These locks are only in memory. After a crash they are gone, and that is right, because the transactions that held them are gone too.

```python replace planner.py Planner.select
    def select(self, select):
        """Give the top step and the names and types of the result."""
        self.all_columns = []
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
```

```python imports planner.py
from nodes import LockRows
from sql import TRUE
```

## Step 4: serializable

Back to the empty door. Kim's transaction read "how many are on duty?" and wrote her own row. Lee did the same. No row was changed twice. The problem is that each *read* something that the other *changed*.

If one of them had come after the other, all would be well. Lee would have seen that Kim is gone. This is the goal of the third isolation level, **SERIALIZABLE**: the result is always one that could have come from running the transactions one after the other.

How do you get there? You could really run them one after the other, but then everybody waits. Be optimistic instead. Let them run side by side, and check at the end:

> At `COMMIT`: has anybody who committed since my snapshot changed a row that I have read?

If so, the transaction gets an error and starts again. If not, it did all its reading in a world that has not changed since. So it is as if all of it had happened at the moment of the commit.

For this check, a transaction needs to remember what it has read. A list of rows is not enough. "Nobody else is on duty" is something you learn from rows that are *not* there. So remember the question itself, which is the table and the condition. Then you can ask of every changed row whether it would have been part of the answer, in its old or in its new version.

```python add nodes.py
def questions(node, condition=None):
    """What a plan asks: pairs of a table and a condition, or None."""
    if isinstance(node, (TableScan, IndexScan)):
        yield node.table, condition
    if isinstance(node, LookupJoin):
        yield node.table, None     # a whole table, to be safe
    condition = node.condition if isinstance(node, Filter) else None
    for child in (node.source, node.right):
        if child:
            yield from questions(child, condition)
```

```python replace nodes.py attach
def attach(node, transaction):
    """Tell every step for whom it works."""
    if transaction.level == "serializable":
        transaction.reads += questions(node)
    steps = [node]
    for step in steps:
        step.transaction = transaction
        steps += [child for child in (step.source, step.right) if child]
```

`Table.insert` and `Table.delete` already note every version that they add or remove, in `transaction.writes`. The check compares the two lists:

```python inside transactions.py Transactions
    def check_reads(self, me):
        """Did somebody change what I have read?"""
        for number, writes in self.recent:
            if me.snapshot.sees(number):
                continue
            for table, row in writes:
                for read, condition in me.reads:
                    if read is table and (
                            condition is None or condition(row) is True):
                        raise DatabaseError(
                            "40001", "could not serialize access due to read/"
                            "write dependencies among transactions")

    def forget(self):
        """Keep only what some serializable transaction may ask for."""
        watching = [t.snapshot for t in self.active
                    if t.level == "serializable"]
        self.recent = [(number, writes) for number, writes in self.recent
                       if not all(s.sees(number) for s in watching)]
```

A transaction that only reads is never sent away. It sees exactly what was committed at the moment of its snapshot. So it is as if it had run at that moment.

```python replace sql.py Parser.parse_begin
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
```

This is what each level protects you from. The tests of this chapter check every cell.

| | READ COMMITTED | REPEATABLE READ | SERIALIZABLE |
|---|---|---|---|
| Seeing changes that were never committed | safe | safe | safe |
| Two different answers in one transaction | possible | safe | safe |
| Reading, then overwriting somebody's change | possible | error | error |
| The empty door (write skew) | possible | possible | error |

"Error" means 40001. The program should then repeat the whole transaction. A program that uses the two higher levels always needs a loop for this.

## See it work

Again with two windows. `(waits)` is not printed by psql. It means that nothing happens until the other window commits.

```
ana=> CREATE TABLE seats (id text PRIMARY KEY, buyer text);
CREATE TABLE
ana=> INSERT INTO seats VALUES ('A11', NULL), ('A12', NULL), ('A13', NULL);
INSERT 0 3
ana=> BEGIN;
BEGIN
ana=*> UPDATE seats SET buyer = 'Ana' WHERE id = 'A12' AND buyer IS NULL;
UPDATE 1
bo=> UPDATE seats SET buyer = 'Bo' WHERE id = 'A12' AND buyer IS NULL;
(waits)
UPDATE 0
ana=*> COMMIT;
COMMIT
bo=> SELECT * FROM seats WHERE id = 'A12';
 id  | buyer
-----+-------
 A12 | Ana
(1 row)
```

Bo got the answer `UPDATE 0` at the moment when Ana committed.

Now a deadlock:

```
ana=> UPDATE seats SET buyer = NULL;
UPDATE 3
ana=> BEGIN;
BEGIN
ana=*> UPDATE seats SET buyer = 'Ana' WHERE id = 'A11';
UPDATE 1
bo=> BEGIN;
BEGIN
bo=*> UPDATE seats SET buyer = 'Bo' WHERE id = 'A13';
UPDATE 1
ana=*> UPDATE seats SET buyer = 'Ana' WHERE id = 'A13';
(waits)
UPDATE 1
bo=*> UPDATE seats SET buyer = 'Bo' WHERE id = 'A11';
ERROR:  deadlock detected
bo=!> ROLLBACK;
ROLLBACK
ana=*> COMMIT;
COMMIT
```

Bo's transaction was over at the moment of the error, so Ana could go on at once.

And the empty door, at the highest level:

```
kim=> CREATE TABLE door (name text PRIMARY KEY, on_duty boolean);
CREATE TABLE
kim=> INSERT INTO door VALUES ('Kim', true), ('Lee', true);
INSERT 0 2
kim=> BEGIN ISOLATION LEVEL SERIALIZABLE;
BEGIN
lee=> BEGIN ISOLATION LEVEL SERIALIZABLE;
BEGIN
kim=*> SELECT count(*) FROM door WHERE on_duty;
 count
-------
     2
(1 row)

lee=*> SELECT count(*) FROM door WHERE on_duty;
 count
-------
     2
(1 row)

kim=*> UPDATE door SET on_duty = false WHERE name = 'Kim';
UPDATE 1
lee=*> UPDATE door SET on_duty = false WHERE name = 'Lee';
UPDATE 1
kim=*> COMMIT;
COMMIT
lee=*> COMMIT;
ERROR:  could not serialize access due to read/write dependencies among transactions
```

Try the same with `REPEATABLE READ`. Both commits succeed, and nobody is at the door.

```
python check.py 11
```

## Common traps

> **Changing rows in a different order.** Most deadlocks come from two places in a program that touch the same rows in a different order. If everybody takes seats in the order of their numbers, there is no circle.

> **Repeating only the last statement.** After 40001 or 40P01, the whole transaction must be repeated, including everything it read. What it read is exactly what has changed.

> **Mixing the levels.** The promise of SERIALIZABLE holds among transactions that all use it. If the door program uses it and a second program does not, the door can still be empty.

## How PostgreSQL does it

- **Locks in the row.** PostgreSQL keeps row locks in the header of the row, so millions of them need no extra memory. Yours are in a dictionary.
- **Late detection.** PostgreSQL waits for one second before it looks for a circle, because the search costs time and most waits are short. Yours always looks at once.
- **Fewer false alarms.** At SERIALIZABLE, PostgreSQL uses a method called *serializable snapshot isolation*. It lets a transaction pass if one other has changed what it read, and only stops it when a dangerous pattern of two such pairs appears. Yours is simpler and sends away some transactions that would have been harmless.
- **Its own false alarms.** PostgreSQL remembers rows and pages, or whole tables if there are too many. You remember conditions, which is more precise, and it makes each commit slower when many transactions run side by side.
- **Table locks.** `CREATE INDEX` in PostgreSQL waits only for transactions that change this table. Yours waits for all that change anything.

## Say it out loud

**In:** Two transactions run at REPEATABLE READ. Each reads a total, sees that it is above the limit, and takes something away from a different row. Why can the total end up below the limit?

**Out:** Each works with its own snapshot, which does not contain the change of the other. They change different rows, so neither has to wait, and there is no conflict to notice. This is write skew. Three things help: SERIALIZABLE, which also checks what was read, a `FOR UPDATE` lock on the rows that the decision depends on, or storing the total in one row that both must change.

## Test yourself

<details><summary>Bo runs <code>UPDATE seats SET buyer = 'Bo' WHERE id = 'A12'</code> without <code>buyer IS NULL</code>. Ana has changed the row and commits. What happens at READ COMMITTED?</summary>

Bo waits, finds the newest version, and his condition still fits. So his name replaces Ana's. The database did what it was told, and Ana's change is lost.
</details>

<details><summary>Can a transaction that waits for nobody be part of a deadlock?</summary>

No. In a circle, everybody waits. That is why it is enough to check at the moment when somebody starts to wait.
</details>

<details><summary>Why is a list of the rows that were read not enough for SERIALIZABLE?</summary>

A new row can change an answer, too. If you counted the orders above 100 euros and somebody adds one, then no row that you have read was changed, but your count is wrong.
</details>
