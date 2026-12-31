"""Transactions: changes that count together or not at all."""
from errors import DatabaseError
from pages import SIZE, START
from threading import Condition
import time

ROOM = SIZE - START                # transactions per page of the file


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
        self.lock = lock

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
            self.file.pool.write_record()
            if transaction.changes:
                self.wait_for_disk()   # rule 2: only now is it a promise
        finally:
            self.end(transaction)

    def wait_for_disk(self):
        """One of us goes to the disk, for all who are waiting."""
        log = self.file.pool.log
        goal = log.end
        while log.flushed < goal:
            if log.busy:
                self.ended.wait()
            else:
                log.flush_for_all(self.lock)
                self.ended.notify_all()

    def end(self, transaction):
        """Without a commit before it, this is a rollback."""
        for table, _ in transaction.writes:
            table.changes += 1
        transaction.writes = []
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
                me.check_time()
                self.ended.wait(max(me.deadline - time.perf_counter(), 0) + 0.001
                                if me.deadline else None)
        finally:
            me.waits_for = None

    def wait_for_all(self):
        while self.running:
            self.ended.wait()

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
                       if number in self.running or
                       not all(s.sees(number) for s in watching)]

    def pause(self):
        """Let others work for a moment."""
        self.ended.wait(0.001)


class Waited(Exception):
    """Somebody was in the way, and now they have ended. Look again."""


class Snapshot:
    """What had been committed at one moment."""

    def __init__(self, transaction):
        self.transaction = transaction
        self.manager = transaction.manager
        self.next = self.manager.next
        self.running = frozenset(self.manager.running)
        self.known = {0: False}    # the answers so far

    def sees(self, number):
        """Does the work of this transaction count here?"""
        if number not in self.known:
            self.known[number] = number == self.transaction.number or (
                number < self.next and number not in self.running
                and self.manager.committed(number))
        return self.known[number]

    def shows(self, made_by, removed_by):
        """Is a version with these two numbers visible?"""
        return self.sees(made_by) and not self.sees(removed_by)


class Transaction:
    """What one client does between BEGIN and COMMIT."""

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
        self.allows = None         # checks new rows
        self.deadline = 0          # when the statement has to be done
        self.changes = False       # nothing yet that has to be kept

    def look(self):
        """Before every statement: take a snapshot, if it is time."""
        if self.snapshot is None or self.level == "read committed":
            self.snapshot = Snapshot(self)
            self.manager.active.add(self)

    def mark(self):
        """The number to write next to a change."""
        if not self.number:
            self.number = self.manager.new_number(self)
        return self.number

    def check_time(self):
        if self.deadline and time.perf_counter() > self.deadline:
            raise DatabaseError("57014", "canceling statement due to "
                                "statement timeout")
