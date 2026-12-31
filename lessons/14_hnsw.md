# 14. Too many to compare one by one

Connect the vectors to a graph, and walk to the nearest ones in place of comparing all of them.

Nightowl never throws an event away. Together with the archive there are now ten thousand of them, and people like to search in the archive, too. The search box answers more slowly every month.

The reason is easy to see. To find the five nearest events, the database calculates the distance to *every* event. Twice as many events take twice as long.

An index helped in chapter 6. It kept the values in order, so that you could jump to the right place. But points on a map with 64 directions have no order. Which of two events comes "before" the other one? The B+tree cannot help here.

## Ask your way

Imagine that you are looking for a house in a city that you do not know, and you have no map. But everybody in this city knows some neighbours, and can tell you which one of them lives closest to that house. So you ask somebody, go to the neighbour they name, and ask again. When nobody knows a neighbour who is closer, you have arrived.

This is the whole idea. Each vector gets links to some of its neighbours. All vectors and links together are called a *graph*, and the vectors are its *nodes*. A search begins somewhere and walks along the links, always towards the goal. It compares the vectors that it meets on the way, and never sees the others.

[Figure: Walk through the graph](https://jeyavardhan-l.github.io/Make-your-own-Database/hnsw.html#walk) Choose a goal and walk. Count how many of the points were compared.

You will build it with three additions to this simple idea:

- **Remember more than one.** A walk that only knows its best node can end in a dead end. So keep a list of the best nodes so far, for example 40, and continue from each of them until none of them leads to anything better. The length of this list is called the *width* of the search. A wider search finds more and takes longer.
- **Links in different directions.** If a node only knew its very nearest neighbours, a group of similar events would only know each other, and nobody could get in or out.
- **Layers.** To cross the city quickly, take the underground first. Every node is on layer 0. About one of twelve is also on layer 1, one of twelve of those is also on layer 2, and so on. The upper layers have few nodes, so their links are long. A search begins at the top and goes down a layer whenever it gets no closer.

The method is called HNSW, for *hierarchical navigable small world*. Yury Malkov and Dmitry Yashunin described it in 2016.

It has a price. The walk can miss a node that is nearer than those it has found. The answer is *approximate*. For search results this is usually fine, and you will measure how good it is.

## Step 1: a graph on pages

A node needs a place on the disk. Its record holds the vector, the links, and the place of the row in the table. All nodes with the same number of layers have records of the same length, with empty room for links. So a new link never moves a record.

A link is the address of another node in one number: its page times 256, plus its slot. The number 0 means "no link". Nobody needs it for a node, because the first record on page 0 is special. It says at which node every search begins.

```python new hnsw.py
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
```

A new node changes the links of its neighbours, and then often again those of the same ones. It would be a waste to write a page each time. So, while the graph changes, the new links stay in memory. They are written once, at the end. The vectors stay in memory, too, because the same ones are needed again and again:

```python inside hnsw.py Graph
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
```

## Step 2: walk

The walk needs two lists. `todo` holds nodes whose links we have not followed yet, the nearest first. `best` holds the best nodes so far, and its *worst* one comes first, because that is the one to throw out. Python's `heapq` always gives you the smallest entry quickly. To get the largest distance first, store it with a minus sign.

```python inside hnsw.py Graph
    def walk(self, vector, start, width, layer):
        """The nearest nodes that we can reach, as (distance, id)."""
        seen = {id for _, id in start}
        todo, best = list(start), [(-far, id) for far, id in start]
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
                    heappush(best, (-far, id))
                    if len(best) > width:
                        heappop(best)
        return sorted((-far, id) for far, id in best)
```

The complete search begins at the top. On the upper layers it is enough to follow a single node. Only on layer 0 is the walk wide:

```python inside hnsw.py Graph
    def nearest(self, vector, width):
        id, layers = self.entry()
        if not id:
            return []
        found = [(math.dist(vector, self.vector(id)), id)]
        for layer in range(layers - 1, 0, -1):
            found = self.walk(vector, found, 1, layer)
        return self.walk(vector, found, width, 0)
```

## Step 3: choose neighbours

To put a new node into the graph, search for it. The search finds the nodes that are closest to its place. Which of them become its neighbours?

Take the nearest one first. Then go through the others, from near to far. Take one only if it is closer to the new node than to every neighbour you have already chosen. Otherwise you can get there through that neighbour, and you save the link for another direction.

[Figure: Which neighbours?](https://jeyavardhan-l.github.io/Make-your-own-Database/hnsw.html#neighbours) Link each node to its nearest ones, or to neighbours in different directions, and try to walk from one group to the other.

```python inside hnsw.py Graph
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
```

A link has to go in both directions, because otherwise nobody would find the new node. If a neighbour has no room for one more link, it has to choose again.

## Step 4: a new node

Two rows can have exactly the same vector. This happens all the time: if somebody changes the *price* of an event, the new version of the row has the same meaning as the old one. As nodes of their own, thirty versions of one event would only have links to each other, and the rest of the graph would lose them.

So give each vector only one node. If the search finds a node at distance 0, the new row becomes its *twin*. A twin is a short record with the place of the row and the address of the next twin, and no links.

```python inside hnsw.py Graph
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
```

How many layers does a node get? Roll a die with twelve sides: each time you roll a one, it gets one layer more. Then about one of twelve nodes is on layer 1, whatever the order in which they arrive.

If the new node has more layers than any other one, all searches begin there from now on.

Try it with a thousand points on a flat map, and compare with a search that looks at all of them:

```python try
import math
import random
import tempfile
from hnsw import Graph
from pool import Pool

rng = random.Random(5)
points = [(rng.random(), rng.random()) for _ in range(1000)]
pool = Pool(tempfile.mkdtemp())
graph = Graph(pool.open("graph.db"), 2)
with graph.remember():
    for i, point in enumerate(points):
        graph.insert(point, (i, 0))

right = 0
for _ in range(50):
    goal = rng.random(), rng.random()
    best = sorted(range(1000), key=lambda i: math.dist(points[i], goal))
    found = [next(graph.places(id))[0] for _, id in graph.nearest(goal, 20)]
    right += len(set(best[:5]) & set(found[:5]))
print(right, "of 250 were right")
assert right > 240
```

## Step 5: take nodes away

When the vacuum of chapter 12 takes a version out of a table, it asks every index to forget it. For a graph, this is the difficult part. If you simply took a node out, its neighbours would lose a link, and perhaps the only way to some other node.

So every node that loses a neighbour looks at the neighbours of that neighbour, and chooses again:

```python inside hnsw.py Graph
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
```

The order matters again, as in chapter 12. First the living nodes get their new links. The dead ones are thrown away only when nobody leads to them any more. If the server crashes in between, there are some dead nodes in the graph, and the next vacuum finds them.

## Step 6: an index like the others

The rest of the database should not notice how special this index is. It has the same methods as the index from chapter 6. Only the lists `names` and `types` are empty: with them, the planner checks whether an index helps with `WHERE` or with a join, and this one never does.

There is one more trick. The graph measures with a ruler, because `math.dist` is the fastest way in Python. But for texts we need the cosine distance. If you stretch all vectors to the length 1, both give the same order. So the index stretches every vector before it goes into the graph.

```python add hnsw.py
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
```

A row whose vector is `NULL` has no place on the map, so it is not in the index. The same goes for a vector of zeros with the cosine distance, because it has no direction.

`build` calls `remember` once around everything. So a new index is built in memory, and written at the end.

```python replace index.py Index.__init__
    method = "btree"

    def __init__(self, number, name, table, names, unique, file):
        self.number, self.name, self.table = number, name, table
        self.names, self.unique = names, unique
        all_names = [field.name for field in table.fields]
        self.positions = [all_names.index(name) for name in names]
        self.types = [table.types[i] for i in self.positions]
        self.tree = BTree(file)
```

## Step 7: tell SQL about it

pgvector has a syntax for this, and yours will be the same:

```
CREATE INDEX ON archive USING hnsw (meaning vector_cosine_ops);
```

The last word says which distance the index is for. An index for `<=>` cannot help a query with `<->`.

```python replace sql.py CreateIndex
@dataclass
class CreateIndex:
    name: str
    table: str
    columns: list
    unique: bool = False
    method: str = "btree"
    operators: str = None          # such as vector_cosine_ops
```

```python replace sql.py Parser.create_index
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
```

The width of a search is a setting. Each client can choose its own with `SET hnsw.ef_search = 100`. That is pgvector's name for it, too.

```python add sql.py
@dataclass
class Set:
    name: str
    value: object
```

```python inside sql.py Parser
    def parse_set(self):
        name = self.name()
        while self.accept("."):
            name += "." + self.name()
        self.accept("=", "to") or self.wrong()
        return Set(name, self.whole_number())
```

The catalog writes down what kind of index it is. Indexes that you made before this chapter have no `method` in their entry, and they are B+trees:

```python replace catalog.py Catalog.load_index
    def load_index(self, number, details):
        table = next(table for table in self.tables.values()
                     if table.number == details["table"])
        table.indexes.append(self.make_index(number, table, details))

    def make_index(self, number, table, details):
        file = self.pool.open(f"{number}.db")
        if details.get("method") == "hnsw":
            index = GraphIndex(number, details, table, file)
        else:
            index = Index(number, details["name"], table,
                          details["columns"], details["unique"], file)
        index.details = details
        return index
```

```python replace catalog.py Catalog.new_index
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
```

```python replace catalog.py Catalog.add_index
    def add_index(self, index):
        self.remember("index", index.details, index.number)
```

```python add catalog.py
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
    if unique or len(columns) > 1:
        raise DatabaseError("0A000", f'access method "{method}" does not '
                            "support unique or multicolumn indexes")
    type_ = next(f.type for f in table.fields if f.name == columns[0])
    if not operators:
        raise DatabaseError(
            "42704", f"data type {type_.name} has no default operator class "
            f'for access method "{method}"')
    if not is_vector(type_):
        raise DatabaseError("42804", f'operator class "{operators}" does not '
                            f"accept data type {type_.name}")


METHODS = {"btree": (), "hnsw": OPERATORS}
```

```python imports catalog.py
from hnsw import OPERATORS, GraphIndex
from values import is_vector
```

In `database.py`, `CREATE INDEX` passes on the two new values, and every session gets settings of its own:

```python replace database.py Database.run_createindex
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
```

```python extend database.py Database.__init__
        self.settings = dict(SETTINGS)
```

```python replace database.py Database.session
    def session(self):
        """The same database for one client, with its own transaction."""
        other = copy(self)
        other.settings = dict(self.settings)
        return other
```

```python inside database.py Database
    def run_set(self, statement):
        name, value = statement.name, statement.value
        if name not in SETTINGS:
            raise DatabaseError("42704", "unrecognized configuration "
                                f'parameter "{name}"')
        low, high = RANGES[name]
        if not low <= value <= high:
            raise DatabaseError(
                "22023", f"{value} is outside the valid range for parameter "
                f'"{name}" ({low} .. {high})')
        self.settings[name] = value
        return Result("SET")
```

```python add database.py
SETTINGS = {"hnsw.ef_search": 40}  # name: value at the beginning
RANGES = {"hnsw.ef_search": (1, 1000)}
```

## Step 8: when does it pay?

The new step looks like the index scan from chapter 6. It gives the rows one after the other, the nearest first.

But how many will be needed? With `LIMIT 5` you want five rows. Some of the forty nodes that a search has found may lead to old versions, or to events in the wrong city. If there are not enough good ones, the step searches again, twice as widely. Because the steps of a plan pull rows from one another, this happens only if somebody asks for more.

```python add nodes.py
class GraphScan(IndexScan):
    """The rows in the order of their distance from a point."""

    def __init__(self, table, alias, index, point, width):
        self.table, self.columns = table, table.columns(alias)
        self.index, self.point, self.width = index, point, width

    def rows(self):
        graph, seen, last, width = self.index.graph, set(), 0, self.width
        while True:
            found = graph.nearest(self.point, width)
            for far, id in found:
                if id in seen or far < last:
                    continue       # had it before, or it comes too late
                seen.add(id)
                last = far
                for place in graph.places(id):
                    row = self.table.read(place, self.transaction.snapshot)
                    if row:
                        yield row
            if len(found) < width:
                return             # that was everything
            width *= 2
```

Now the planner has a new choice. It has already found the cheapest way to read the rows. After that, it would have to calculate all distances and sort. Or it can take the graph and get the rows in the right order.

A condition changes the calculation. If one row in a hundred is from Vienna, the graph has to find about 500 rows to get five good ones. Then it can be cheaper to read all events from Vienna and compare each of them.

```python inside planner.py Planner
    def ranked(self, select, node, order):
        """ORDER BY … LIMIT: does an index have the rows in this order?"""
        source = select.tables[0] if len(select.tables) == 1 else None
        if (source is None or source.args is not None or select.lock
                or select.distinct or select.limit is None
                or len(order) != 1 or order[0].down):
            return node, order
        better = self.by_graph(select, source, node, order[0].tree)
        return (better, []) if better else (node, order)

    def by_graph(self, select, source, node, tree):
        """A walk through a graph, if this is cheaper than sorting."""
        table = self.catalog.table(source.table)
        conditions = split_and(select.where)
        rows, _ = table.size()
        share = max(self.guess.share(conditions), 1 / max(rows, 1))
        need = min((select.limit + select.skip) / share, rows)
        width = max(self.settings["hnsw.ef_search"], round(need))
        cost = SEARCH + width * HOP + need * FETCH
        if cost >= node.cost + node.guess * DISTANCE:
            return None
        for index in table.indexes:
            point = index.method == "hnsw" and index.goal(tree)
            if point:
                node = price(GraphScan(table, source.alias, index, point,
                                       width), need, cost)
                return self.filter(node, conditions)
```

```python add planner.py
DISTANCE = 1.0                     # calculate one distance and sort
HOP = 6.0                          # make a walk wider by one
```

```python replace planner.py Planner.__init__
    def __init__(self, catalog, settings=None):
        self.catalog, self.settings = catalog, settings
```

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
        else:
            node, order = self.ranked(select, node, order)
        return self.finish(select, node, items, order)
```

```python imports planner.py
from nodes import GraphScan
```

```python replace database.py Database.plan
    def plan(self, select):
        """The top step, and the names and types of the result."""
        node, header = Planner(self.catalog, self.settings).select(select)
        attach(node, self.transaction)
        return node, header
```

If `ranked` returns an empty list for the order, the planner adds no `Sort`, because the rows already arrive in order.

## See it work

The archive needs ten thousand events. Make them from the two hundred that you have: each one takes its name from one event and its description from another. If the table `events` from the last chapter is still there, leave out its first three lines.

```
shop=> CREATE TABLE events (id integer PRIMARY KEY, name text, kind text, city text, day date, price integer, about text, meaning vector(64));
CREATE TABLE
shop=> \i shop/events.sql
INSERT 0 200
shop=> UPDATE events SET meaning = embed(name || '. ' || about);
UPDATE 200
shop=> CREATE TABLE archive (id integer PRIMARY KEY, name text, city text, about text, meaning vector(64));
CREATE TABLE
shop=> INSERT INTO archive SELECT a.id * 1000 + b.id, a.name, a.city, b.about, embed(a.name || '. ' || b.about) FROM events AS a, events AS b WHERE a.id <= 50;
INSERT 0 10000
shop=> ANALYZE;
ANALYZE
```

This takes some seconds. Now search, first without an index:

```
shop=> SELECT name, about FROM archive ORDER BY meaning <=> embed('poems about the sea') LIMIT 5;
     name      |                                           about
---------------+--------------------------------------------------------------------------------------------
 Poems and Tea | Sixty people sing sea shanties at the top of their lungs. You are the sixty first.
 Poems and Tea | An astronomer explains how stars are born and die. Afterwards we look through a telescope.
 Poems and Tea | Two sisters sing about summer, cold lakes and first love.
 Poems and Tea | A women's choir sings songs about the north, the light and the way home.
 Poems and Tea | Ten short films about ordinary objects. The director is there and likes questions.
(5 rows)

shop=> EXPLAIN ANALYZE SELECT name FROM archive ORDER BY meaning <=> embed('poems about the sea') LIMIT 5;
                                        QUERY PLAN
-------------------------------------------------------------------------------------------
 Limit  (found 5, 194.1 ms)
    -> Project  (found 5, 194.0 ms)
       -> Sort  (found 5, 0.0 ms)
          -> Table scan on archive  (guess 10000 rows, cost 10000)  (found 10000, 85.6 ms)
(4 rows)
```

Then build the graph. This takes longer than anything else in this guide. On the laptop that the guide was written on, it took 13 seconds:

```
shop=> CREATE INDEX ON archive USING hnsw (meaning vector_cosine_ops);
CREATE INDEX
shop=> SELECT name, about FROM archive ORDER BY meaning <=> embed('poems about the sea') LIMIT 5;
     name      |                                           about
---------------+--------------------------------------------------------------------------------------------
 Poems and Tea | Sixty people sing sea shanties at the top of their lungs. You are the sixty first.
 Poems and Tea | An astronomer explains how stars are born and die. Afterwards we look through a telescope.
 Poems and Tea | Two sisters sing about summer, cold lakes and first love.
 Poems and Tea | A women's choir sings songs about the north, the light and the way home.
 Poems and Tea | Ten short films about ordinary objects. The director is there and likes questions.
(5 rows)

shop=> EXPLAIN ANALYZE SELECT name FROM archive ORDER BY meaning <=> embed('poems about the sea') LIMIT 5;
                                              QUERY PLAN
-------------------------------------------------------------------------------------------------------
 Limit  (found 5, 2.5 ms)
    -> Project  (found 5, 2.5 ms)
       -> Index scan on archive using archive_meaning_idx  (guess 5 rows, cost 275)  (found 5, 2.4 ms)
(3 rows)
```

The same five events in 2.5 milliseconds, where it was 194 before. Your numbers will be different. The two plans show why it is faster: the first one reads 10,000 rows, and the second one reads five.

The answers are often the same, but not always. To see what the graph misses, compare it with a very wide search, for example after `SET hnsw.ef_search = 1000`. Chapter 17 measures this properly.

With a condition, the planner decides again:

```
shop=> EXPLAIN SELECT name FROM archive WHERE city = 'Vienna' ORDER BY meaning <=> embed('poems about the sea') LIMIT 5;
                                       QUERY PLAN
----------------------------------------------------------------------------------------
 Limit
    -> Project
       -> Filter: city = 'Vienna'  (guess 5 rows, cost 401)
          -> Index scan on archive using archive_meaning_idx  (guess 42 rows, cost 397)
(4 rows)

shop=> EXPLAIN SELECT name FROM archive WHERE id < 1050 ORDER BY meaning <=> embed('poems about the sea') LIMIT 5;
                                     QUERY PLAN
-------------------------------------------------------------------------------------
 Limit
    -> Project
       -> Sort
          -> Filter: id < 1050  (guess 196 rows, cost 628)
             -> Index scan on archive using archive_pkey  (guess 196 rows, cost 608)
(5 rows)
```

About one event in eight is in Vienna. So the planner expects that it has to look at 42 events to get five good ones, and the graph still pays. But only 196 events have a number below 1050. The planner reads all of them through the primary key, compares them, and gets an exact answer.

```
python check.py 14
```

## Common traps

> **The index does not help, and nobody tells you.** It only works for `ORDER BY`, a distance, and `LIMIT`, in exactly this form: `ORDER BY meaning <=> … LIMIT 5`. With `DESC`, with a second sort column, without `LIMIT`, or with another sign than the index was made for, the database compares every row. The answer is right, only slow. Look at `EXPLAIN`.

> **Different answers after `CREATE INDEX`.** Other indexes only change the speed. This one can change the result, because it can miss a row. Before you rely on it, compare some searches with and without the index.

> **Links only to the nearest.** If you leave the rule out of `choose`, small tests still work. With real texts, which form groups, some groups can no longer be reached.

> **Events without a vector.** A row whose `meaning` is `NULL` is not in the graph, so a search with the index never returns it.

## How PostgreSQL does it

- **pgvector does the same.** Its HNSW index also has one record for the vector and one for the links on 8 KB pages, and several rows can share a node. Its default values are 16 links, a width of 64 for building, and 40 for searching.
- **Building in parallel.** Several processes of PostgreSQL can work on one graph. Yours builds it alone, and during this time nobody else can use the database at all.
- **Searching again.** Before version 0.8, pgvector looked at 40 nodes and then applied the condition. If only two of them were in Vienna, you got two rows with `LIMIT 5`. Now you can turn on an *iterative scan* that continues, as yours does.
- **A second kind of index.** pgvector also has IVFFlat. It sorts the vectors into groups and searches only in the nearest groups. It is faster to build, and usually finds less in the same time.
- **Three settings are fixed here.** In pgvector, you choose the number of links and the width for building in `CREATE INDEX … WITH (m = 16, ef_construction = 64)`. An index for `<#>` does not exist in yours.

## Say it out loud

**In:** How does an HNSW index find the nearest vectors without comparing all of them, and what do you pay for it?

**Out:** It keeps the vectors in a graph in which each one is linked to some close ones in different directions. A search starts at a fixed node, always continues from the best node it has seen, and stops when no node on its list leads to something better. A few upper layers with fewer nodes help to cover long distances. The price is that the result is approximate, that the index takes long to build and needs much memory, and that every insert has to do a search and change several neighbours. With `ef_search` I can decide how much time I want to spend for a better result.

## Test yourself

<details><summary>What happens to the result and to the time if you set <code>hnsw.ef_search</code> from 40 to 400?</summary>

The walk keeps the best 400 nodes and follows the links of all of them. It misses less and takes longer, because it compares many more vectors.
</details>

<details><summary>Why does an update of the price not add a new node to the graph?</summary>

The new version has the same vector. It becomes a twin of the node that is already there. If the twins were nodes, they would use up the links of each other and form an island.
</details>

<details><summary>Why does the vacuum repair the links before it throws a node away?</summary>

If the server crashed after the node was gone but before the links were repaired, links would lead to an empty slot, or later to a different event. The other way round, only some dead nodes are left, and the next vacuum finds them.
</details>
