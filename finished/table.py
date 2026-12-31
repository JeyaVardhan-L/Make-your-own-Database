"""A table: a heap whose records are versions of rows."""
import struct

from errors import DatabaseError
from expressions import Visible
from heap import Heap
from values import Layout, Type
import itertools
from transactions import Waited

TID = Type("tid", 27, 6)           # the type of a row's address
XID = Type("xid8", 5069, 8)        # the type of a transaction's number
VERSION = struct.Struct("!QQIH")   # made by, removed by, the next version
NOWHERE = (0, 65535)               # there is no such slot


class Table:
    def __init__(self, number, name, fields, file):
        self.number, self.name, self.fields = number, name, fields
        self.types = [field.type for field in fields]
        self.layout = Layout(self.types)
        self.heap = Heap(file)
        self.indexes = []
        self.stats = {}            # column name -> summary
        self.stats_numbers = []    # their entries in the catalog
        self.changes = 0           # since the last vacuum
        self.limit = 0             # the horizon of the last vacuum

    def columns(self, alias=None):
        """What a row of this table looks like to an expression."""
        alias = alias or self.name
        return [Visible(alias, field.name, field.type, False, self)
                for field in self.fields] + [
                Visible(alias, "ctid", TID, hidden=True),
                Visible(alias, "xmin", XID, hidden=True),
                Visible(alias, "xmax", XID, hidden=True)]

    def row(self, place, record):
        made_by, removed_by, *_ = VERSION.unpack_from(record)
        return self.layout.decode(record[VERSION.size:]) + (
            place, made_by, removed_by)

    def read(self, place, snapshot):
        """One row by its address, or None if it is not visible."""
        record = self.heap.read(place)
        if record and snapshot.shows(*VERSION.unpack_from(record)[:2]):
            return self.row(place, record)

    def scan(self, snapshot):
        """Every visible row."""
        for place, record in self.heap.scan():
            if snapshot.shows(*VERSION.unpack_from(record)[:2]):
                yield self.row(place, record)

    def versions(self):
        """Everything that is stored, visible or not."""
        return itertools.starmap(self.row, self.heap.scan())

    def check(self, row):
        for field, value in zip(self.fields, row):
            if value is None and field.required:
                raise DatabaseError(
                    "23502", f'null value in column "{field.name}" of relation'
                    f' "{self.name}" violates not-null constraint')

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

    def delete(self, place, transaction, newer=NOWHERE):
        """Write down who removed a version. It stays where it is."""
        record = self.heap.read(place)
        made_by, *_ = VERSION.unpack_from(record)
        self.heap.overwrite(place, VERSION.pack(
            made_by, transaction.mark(), *newer))
        if newer == NOWHERE:       # note it once
            transaction.writes.append((self, self.row(place, record)))

    def update(self, place, row, transaction):
        """Remove the old version, add a new one, and connect them."""
        self.delete(place, transaction)
        newer = self.insert(row, transaction)
        self.delete(place, transaction, newer)

    def alive(self, place, transaction):
        """Is this the current version, for somebody who wants to write?"""
        made_by, removed_by, *_ = VERSION.unpack_from(self.heap.read(place))
        counts = transaction.manager.counts
        return counts(made_by, transaction) and not (
            counts(removed_by, transaction))

    def size(self):
        """About how many rows, and exactly how many pages."""
        pages = self.heap.file.count
        if self.stats:
            known = next(iter(self.stats.values()))
            return known["rows"] * pages / max(known["pages"], 1), pages
        first = len(self.heap.file.read(0)) if pages else 0
        return first * pages, pages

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
