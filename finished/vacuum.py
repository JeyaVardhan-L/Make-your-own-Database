"""Vacuum: takes away the versions that nobody can see any more."""
from pages import SIZE
from table import VERSION

BATCH = 32                         # pages to clean before others get a turn


def horizon(manager):
    """All transactions below this number are settled for everybody."""
    oldest = [min(t.snapshot.running, default=t.snapshot.next)
              for t in manager.active]
    return min([manager.next, *manager.running, *oldest])


def is_garbage(manager, limit, made_by, removed_by):
    if made_by >= limit:
        return False
    return not manager.committed(made_by) or (
        0 < removed_by < limit and manager.committed(removed_by))


def clean(table, manager):
    """Clean a table, some pages at a time. Others can work whenever
    this yields."""
    limit, heap = horizon(manager), table.heap
    before, waiting = table.changes, 0
    heap.spare = []
    for first in range(0, heap.file.count, BATCH):
        pages = range(first, min(first + BATCH, heap.file.count))
        slots, rows = {}, []
        for n in pages:
            for slot, record in enumerate(heap.file.read(n).records()):
                if record is None:
                    continue
                made_by, removed_by, *_ = VERSION.unpack_from(record)
                if is_garbage(manager, limit, made_by, removed_by):
                    slots.setdefault(n, []).append(slot)
                    rows.append(table.row((n, slot), record))
                elif removed_by >= limit:
                    waiting += 1       # garbage soon, but not yet
        for index in table.indexes:
            index.remove(rows)
        for n in pages:
            if n in slots:
                heap.clear(n, slots[n])
            if heap.file.read(n).room() > SIZE // 8:
                heap.spare.append(n)
        yield
    table.changes += waiting - before
    table.limit = limit


def worth_it(table, manager):
    rows, _ = table.size()
    return table.changes > 50 + rows / 5 and (
        horizon(manager) > table.limit)
