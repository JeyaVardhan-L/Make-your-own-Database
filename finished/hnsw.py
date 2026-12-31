"""HNSW: a graph of vectors in which you can walk to the nearest ones."""
import math
import random
import struct
from contextlib import contextmanager
from heapq import heapify, heappop, heappush

from errors import DatabaseError
from expressions import Compiler
from heap import Heap
from access import is_constant
from sql import Call, Column

LINKS = 12                         # how many links a new node makes
FIRST = 2 * LINKS                  # room for links on layer 0
WIDTH = 48                         # how widely to look for neighbours
TOP = 6                            # no node has more layers
HEAD = struct.Struct("!IHBI")      # the row, number of layers, a twin
ENTRY = struct.Struct("!IB")       # where walks begin, and its layers


class Graph:
    """A node is a record: head, vector, and links for each layer."""

    def __init__(self, file, size):
        self.heap = Heap(file)
        self.point = struct.Struct(f"<{size}f")
        self.vectors = self.known = None       # see `remember`
        self.dice = random.Random(1)
        if not file.count:
            self.heap.insert(ENTRY.pack(0, 0))

    def find(self, id):
        """The page of a node, and where its record begins there."""
        n, slot = divmod(id, 256)
        page = self.heap.file.read(n)
        return page.data, page.slot(slot)[0]

    def head(self, id):
        return HEAD.unpack_from(*self.find(id))

    def vector(self, id):
        if self.vectors and id in self.vectors:
            return self.vectors[id]
        data, at = self.find(id)
        vector = self.point.unpack_from(data, at + HEAD.size)
        if self.vectors is not None:
            self.vectors[id] = vector
        return vector

    def part(self, layer):
        """Where a record has the links of a layer, and how many."""
        at = HEAD.size + self.point.size
        if layer == 0:
            return at, struct.Struct(f"!{FIRST}I")
        return (at + 4 * (FIRST + LINKS * (layer - 1)),
                struct.Struct(f"!{LINKS}I"))

    def links(self, id, layer):
        if self.known and (id, layer) in self.known:
            return self.known[id, layer]
        data, at = self.find(id)
        start, shape = self.part(layer)
        return [x for x in shape.unpack_from(data, at + start) if x]

    def entry(self):
        return ENTRY.unpack(self.heap.read((0, 0)))

    @contextmanager
    def remember(self):
        """Keep what was read, and write new links at the end."""
        self.vectors, self.known = {}, {}
        try:
            yield
            for (id, layer), links in self.known.items():
                start, shape = self.part(layer)
                room = shape.size // 4 - len(links)
                n, slot = divmod(id, 256)
                with self.heap.file.change(n) as page:
                    shape.pack_into(page.data, page.slot(slot)[0] + start,
                                    *links, *[0] * room)
        finally:
            self.vectors = self.known = None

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

    def nearest(self, vector, width, fits=None):
        id, layers = self.entry()
        if not id:
            return []
        found = [(math.dist(vector, self.vector(id)), id)]
        for layer in range(layers - 1, 0, -1):
            found = self.walk(vector, found, 1, layer)
        return self.walk(vector, found, width, 0, fits)

    def choose(self, found, most):
        """Neighbours in different directions."""
        chosen = []
        for far, id in found:
            vector = self.vector(id)
            if all(math.dist(vector, self.vector(other)) > far
                   for other in chosen):
                chosen.append(id)
                if len(chosen) == most:
                    break
        return chosen

    def connect(self, id, layer, found):
        """Link a new node and its neighbours in both directions."""
        self.known[id, layer] = self.choose(found, LINKS)
        most = LINKS if layer else FIRST
        for other in self.known[id, layer]:
            links = self.links(other, layer) + [id]
            if len(links) > most:
                links = self.choose(self.sort(other, links), most)
            self.known[other, layer] = links

    def sort(self, id, others):
        """Other nodes with their distances from this one."""
        vector = self.vector(id)
        return sorted((math.dist(vector, self.vector(other)), other)
                      for other in others)

    def insert(self, vector, place):
        start, top = self.entry()
        layers = 1
        while layers < TOP and self.dice.random() < 1 / LINKS:
            layers += 1
        near, found = [], []
        if start:
            near = [(math.dist(vector, self.vector(start)), start)]
        for layer in range(top - 1, -1, -1):
            width = WIDTH if layer < layers else 1
            near = self.walk(vector, near, width, layer)
            found.insert(0, near)
        if near and near[0][0] == 0:
            return self.add_twin(near[0][1], place)
        id = self.store(HEAD.pack(*place, layers, 0)
                        + self.point.pack(*vector)
                        + bytes(4 * (FIRST + LINKS * (layers - 1))))
        for layer, near in enumerate(found[:layers]):
            self.connect(id, layer, near)
        if layers > top:
            self.heap.overwrite((0, 0), ENTRY.pack(id, layers))

    def store(self, record):
        page, slot = self.heap.insert(record)
        return page * 256 + slot

    def add_twin(self, id, place):
        *head, twin = self.head(id)
        new = self.store(HEAD.pack(*place, 0, twin))
        self.heap.overwrite(divmod(id, 256), HEAD.pack(*head, new))

    def twins(self, id):
        """The node itself and all others with the same vector."""
        while id:
            yield id
            id = self.head(id)[3]

    def places(self, id):
        """The rows that belong to a node."""
        for twin in self.twins(id):
            yield self.head(twin)[:2]

    def remove(self, places):
        """Forget these rows."""
        heads = {}
        for (n, slot), record in self.heap.scan():
            if (n, slot) != (0, 0):
                heads[n * 256 + slot] = HEAD.unpack_from(record)
        dead = {id for id, head in heads.items()
                if head[2] and not self.shorten(id, places)}
        if not dead:
            return
        with self.remember():
            for id, (_, _, layers, _) in heads.items():
                for layer in range(layers if id not in dead else 0):
                    links = self.links(id, layer)
                    if not dead.isdisjoint(links):
                        self.known[id, layer] = self.choose(
                            self.sort(id, self.around(id, layer, dead)),
                            LINKS if layer else FIRST)
        start, _ = self.entry()
        if start in dead:
            layers, start = max([(head[2], id) for id, head in heads.items()
                                 if id not in dead], default=(0, 0))
            self.heap.overwrite((0, 0), ENTRY.pack(start, layers))
        for id in dead:
            self.discard(id)

    def around(self, id, layer, dead):
        """Neighbours, and in place of dead ones their neighbours."""
        seen, todo = {id}, [id]
        for here in todo:
            for other in self.links(here, layer):
                if other not in seen:
                    seen.add(other)
                    if other in dead:
                        todo.append(other)
        return seen - dead - {id}

    def shorten(self, id, places):
        """Take rows out of a chain of twins. Is there anything left?"""
        chain = list(self.twins(id))
        before = [self.head(twin)[:2] for twin in chain]
        left = [place for place in before if place not in places]
        keep = left or before[:1]      # a dead one stays for a moment
        if len(keep) < len(chain):
            layers = self.head(id)[2]
            with self.heap.file.pool.step():
                for i, place in enumerate(keep):
                    twin = chain[i + 1] if i + 1 < len(keep) else 0
                    self.heap.overwrite(divmod(chain[i], 256), HEAD.pack(
                        *place, 0 if i else layers, twin))
                for twin in chain[len(keep):]:
                    self.discard(twin)
        return bool(left)

    def discard(self, id):
        n, slot = divmod(id, 256)
        self.heap.clear(n, [slot])
        if n not in self.heap.spare:
            self.heap.spare.append(n)


OPERATORS = {"vector_l2_ops": "<->", "vector_cosine_ops": "<=>"}


class GraphIndex:
    method, names, types, unique = "hnsw", (), (), False

    def __init__(self, number, details, table, file):
        self.number, self.name, self.table = number, details["name"], table
        self.sign = OPERATORS[details["operators"]]
        self.at = [f.name for f in table.fields].index(details["columns"][0])
        self.type = table.types[self.at]
        self.graph = Graph(file, self.type.size // 4)

    def point(self, vector):
        """Where a vector is in the graph, or None if it is nowhere."""
        if vector is None or self.sign == "<->":
            return vector
        length = math.hypot(*vector)
        if length:
            shape = self.graph.point
            return shape.unpack(shape.pack(*[x / length for x in vector]))

    def check(self, row, transaction):
        pass                       # nothing has to be unique here

    def insert(self, row, place):
        point = self.point(row[self.at])
        if point:
            with self.graph.heap.file.pool.step(), self.graph.remember():
                self.graph.insert(point, place)

    def build(self, transaction):
        with self.graph.remember():
            for row in self.table.versions():
                point = self.point(row[self.at])
                if point:
                    self.graph.insert(point, row[len(self.table.fields)])

    def remove(self, rows):
        if rows:
            self.graph.remove({row[len(self.table.fields)] for row in rows})

    def goal(self, tree):
        """For `column <=> constant`: the constant as a point."""
        if not isinstance(tree, Call) or tree.name != self.sign:
            return None
        name = self.table.fields[self.at].name
        for column, other in (tree.args, tree.args[::-1]):
            if isinstance(column, Column) and column.name == name and (
                    is_constant(other)):
                compiler = Compiler()
                typed = compiler.adapt(compiler.compile(other), self.type)
                if typed.type == self.type:
                    return self.point(typed.run(()))
