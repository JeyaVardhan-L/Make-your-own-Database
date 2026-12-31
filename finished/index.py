"""An index: leads from values to the places of rows."""
import struct

from btree import BTree
from errors import DatabaseError
from values import sort_key

PLACE = struct.Struct("!IH")       # a page and a slot
AFTER = b"\xff" * 7                # sorts after every place


class Index:
    method = "btree"

    def __init__(self, number, name, table, names, unique, file):
        self.number, self.name, self.table = number, name, table
        self.names, self.unique = names, unique
        all_names = [field.name for field in table.fields]
        self.positions = [all_names.index(name) for name in names]
        self.types = [table.types[i] for i in self.positions]
        self.tree = BTree(file)

    def key(self, row):
        return b"".join([sort_key(type_, row[i])
                         for type_, i in zip(self.types, self.positions)])

    def check(self, row, transaction):
        """Refuse a value that must be unique and is there already."""
        if self.unique and None not in [row[i] for i in self.positions]:
            key = self.key(row)
            for place in self.places(key, key + AFTER):
                if self.table.alive(place, transaction):
                    raise DatabaseError("23505", "duplicate key value "
                                        "violates unique constraint "
                                        f'"{self.name}"')

    def insert(self, row, place):
        self.tree.insert(self.key(row) + PLACE.pack(*place))

    def places(self, low, high):
        for entry in self.tree.scan(low, high):
            yield PLACE.unpack(entry[-PLACE.size:])

    def build(self, transaction):
        """Fill a new index with every version that exists already."""
        for row in sorted(self.table.versions(), key=self.key):
            place = row[len(self.table.fields)]
            if self.unique and self.table.alive(place, transaction):
                self.check(row, transaction)
            self.insert(row, place)

    def remove(self, rows):
        """Take out the entries of these versions."""
        at = len(self.table.fields)
        self.tree.remove({self.key(row) + PLACE.pack(*row[at])
                          for row in rows})
