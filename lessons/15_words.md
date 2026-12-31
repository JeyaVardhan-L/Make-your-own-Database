# 15. Words and meaning together

Find exact words with an index of your own, and merge its ranking with the one by meaning.

Somebody hears about a band called Rain Trio, and types exactly these two words into the search box. The band plays at Nightowl next month. The search shows other concerts, and Rain Trio is at place 49.

It is easy to see what went wrong. The search by meaning looks for things that have to do with *rain* and with *trio*. The text of the event talks about piano, brushes on the drums and slow pieces. As a place on the map, "slow piano music" is somewhere else than "rain".

People who type a name do not want something similar. They want this one.

## Which words count?

So search for the words. But `LIKE '%rain%'` also finds "train" and "brain". And if many texts contain a word, it does not say which one comes first. Three thoughts lead to a good order:

- **Rare words count more.** "Trio" is in a few texts, and "the" is in nearly all of them. If a text contains the rare word, this says much more.
- **More often is better, but only a little.** A text with "piano" twice fits better than one with "piano" once. But the tenth time says almost nothing new.
- **Short texts count more.** One "piano" in five words means more than one "piano" in five hundred.

The formula that puts these three together is called *BM25*. It comes from the search research of the 1990s, and many search engines use it to this day. For each word of the question, a text gets

```text
rarity × often × 2.2 / (often + 1.2 × (0.25 + 0.75 × length / average length))
```

points, and the points of all words are added. "Often" says how many times the word is in this text. The numbers 1.2 and 0.75 are settings that work well in general.

[Figure: Who gets how many points?](https://jeyavardhan-l.github.io/Make-your-own-Database/words.html#points) Change a text and watch its points.

## Step 1: turn the texts around

To answer quickly, you need to know for each word which texts contain it. A table is made the other way round: for each row, it knows the text. So turn it around, as in the index at the end of a book. That is why it is called an *inverted index*.

You already have a structure that keeps things in order and finds them fast: the B+tree from chapter 6. Put in one entry for each word of each text:

```text
word | place of the row | how often | length of the text
```

All entries of one word are next to each other. To find "piano", jump to the first entry that begins with "piano", and read on until the next word begins.

```python new words.py
"""BM25: an index from words to the rows that contain them."""
import math
import re
import struct
from collections import Counter

from btree import BTree
from meaning import plain

POSTING = struct.Struct("!IHHH")   # the row, how often, length of its text
TOTAL = struct.Struct("!QQ")       # number of texts, and of all words
LONGEST = 60                       # letters of a word that count
MANY, LENGTH = 1.2, 0.75           # the settings of BM25


def split(*texts):
    """The words of some texts, without capital letters and accents."""
    text = " ".join([text for text in texts if text])
    return [word[:LONGEST] for word in re.findall(r"\w+", plain(text))]


def rarity(count, texts):
    """How much a word says that is in `count` of all texts."""
    return math.log(1 + (texts - count + 0.5) / (count + 0.5))


def points(often, length, average):
    return often * (MANY + 1) / (
        often + MANY * (1 - LENGTH + LENGTH * length / average))
```

```python try
from words import points, rarity, split

assert split("Été: a trio's 3rd RAIN", None) == ["ete", "a", "trio", "s",
                                                 "3rd", "rain"]
assert rarity(2, 200) > 3 * rarity(80, 200)        # rare words count more
once, twice, ten = (points(n, 20, 20) for n in (1, 2, 10))
assert once < twice < 2 * once and ten < 2.2       # but only a little
assert points(1, 5, 20) > points(1, 50, 20)        # short texts count more
```

## Step 2: the index

For the formula, you also need the number of texts and their average length. One special entry at the very beginning of the tree keeps both totals. All words begin with the byte 1, and this entry begins with 0, so they never mix.

```python add words.py
class WordIndex:
    method, names, types, unique = "bm25", (), (), False

    def __init__(self, number, details, table, file):
        self.number, self.name, self.table = number, details["name"], table
        self.fields = details["columns"]
        all_names = [field.name for field in table.fields]
        self.positions = [all_names.index(name) for name in self.fields]
        self.tree = BTree(file)

    def words(self, row):
        return split(*[row[i] for i in self.positions])

    def entries(self, row, place):
        words = self.words(row)
        length = min(len(words), 65535)
        return [b"\1" + word.encode() + b"\0" + POSTING.pack(
                    *place, min(often, 65535), length)
                for word, often in Counter(words).items()]

    def total(self):
        """How many texts there are, and how many words in all of them."""
        entry = next(self.tree.scan(b"\0", b"\1"), None)
        return TOTAL.unpack(entry[1:]) if entry else (0, 0)

    def count(self, texts, words):
        """Change the totals."""
        old = self.total()
        self.tree.remove({b"\0" + TOTAL.pack(*old)})
        self.tree.insert(b"\0" + TOTAL.pack(max(old[0] + texts, 0),
                                            max(old[1] + words, 0)))

    def check(self, row, transaction):
        pass                       # nothing has to be unique here

    def insert(self, row, place):
        with self.tree.file.pool.step():
            for entry in self.entries(row, place):
                self.tree.insert(entry)
            self.count(1, len(self.words(row)))

    def build(self, transaction):
        entries, texts, words = [], 0, 0
        for row in self.table.versions():
            entries += self.entries(row, row[len(self.table.fields)])
            texts, words = texts + 1, words + len(self.words(row))
        for entry in sorted(entries):
            self.tree.insert(entry)
        self.count(texts, words)

    def remove(self, rows):
        if rows:
            at = len(self.table.fields)
            self.tree.remove({entry for row in rows
                              for entry in self.entries(row, row[at])})
            self.count(-len(rows),
                       -sum(len(self.words(row)) for row in rows))
```

This looks like the index from chapter 6, and it has the same methods. The difference is that one row has many entries.

The search collects the points for each text that contains at least one of the words. The result is negative. This looks strange, but in SQL small values come first, and the distances of chapter 13 also say "smaller is better". So all kinds of search work in the same way.

```python inside words.py WordIndex
    def postings(self, word):
        start = b"\1" + word.encode()
        for entry in self.tree.scan(start + b"\0", start + b"\1"):
            yield POSTING.unpack(entry[-POSTING.size:])

    def search(self, text):
        """All rows with one of these words: (minus points, place)."""
        texts, words = self.total()
        average, found = words / max(texts, 1) or 1, {}
        for word in dict.fromkeys(split(text)):
            postings = list(self.postings(word))
            rare = rarity(len(postings), texts)
            for *place, often, length in postings:
                place = tuple(place)
                found[place] = found.get(place, 0.0) + rare * points(
                    often, length, average)
        return sorted([(-total, place) for place, total in found.items()])

    def judge(self, text):
        """A function that gives the same result for a single row."""
        texts, words = self.total()
        average = words / max(texts, 1) or 1
        rare = {word: rarity(sum(1 for _ in self.postings(word)), texts)
                for word in dict.fromkeys(split(text))}

        def score(*row):
            words = split(*row)
            often = Counter(words)
            return 0.0 - sum(rare[word] * points(
                often[word], len(words), average)
                for word in rare if often[word])
        return score
```

Why two functions? `search` finds the best rows of the whole table. But somebody could also ask for the points of one row, for example to show them in the result. `judge` calculates them from its text.

## Step 3: a sign for it

The sign is `<@>`. PostgreSQL has nothing like it, but the extension *pg_textsearch* uses the same one. On the left are the columns, on the right are the words:

```
CREATE INDEX ON events USING bm25 (name, about);
SELECT name FROM events ORDER BY (name, about) <@> 'rain trio' LIMIT 5;
```

The lexer has to know the sign, and the parser has to know a list in parentheses:

```python replace sql.py TOKEN
TOKEN = re.compile(r"""
    (?P<space>  \s+ | --[^\n]* )
  | (?P<number> \d+ (?: \.\d+ )? (?: e[+-]?\d+ )? )
  | (?P<text>   ' (?: [^'] | '' )* ' )
  | (?P<name>   " [^"]+ " )
  | (?P<word>   [^\W\d]\w* )
  | (?P<symbol> <=> | <-> | <\#> | <@> | <= | >= | <> | != | :: | \|\|
              | [-+*/%(),.;=<>] )
""", re.VERBOSE | re.IGNORECASE)
```

```python add sql.py
STRENGTH["<@>"] = STRENGTH["<->"]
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

To calculate the points of a row, its text is not enough. You also need to know how rare the words are in the *whole table*, and only the index knows this. So an expression must be able to find the index. Until now, a column that an expression can see has a table name. Now it also knows the table itself:

```python replace expressions.py Visible
class Visible(NamedTuple):
    """A column that an expression may use."""
    table: str
    name: str
    type: Type
    hidden: bool = False           # not part of SELECT *
    home: object = None            # the Table that it belongs to
```

```python replace table.py Table.columns
    def columns(self, alias=None):
        """What a row of this table looks like to an expression."""
        alias = alias or self.name
        return [Visible(alias, field.name, field.type, False, self)
                for field in self.fields] + [
                Visible(alias, "ctid", TID, hidden=True),
                Visible(alias, "xmin", XID, hidden=True),
                Visible(alias, "xmax", XID, hidden=True)]
```

```python replace expressions.py Compiler.compile
    def compile(self, tree):
        if isinstance(tree, Call) and tree.name in DISTANCES:
            typed = self.distance(tree)
        elif isinstance(tree, Call) and tree.name == "<@>":
            typed = self.match(tree)
        else:
            kind = type(tree).__name__.lower()
            typed = getattr(self, "compile_" + kind)(tree)
        if isinstance(tree, Call) and not any(
                isinstance(part, (Column, Slot)) for part in parts(tree)):
            return Typed(once(typed.run), typed.type)
        return typed

    def match(self, tree):
        """The points of a row for some words."""
        index, slots, text = self.word_index(tree)
        if text is None:
            return Typed(lambda row: None, DOUBLE)
        judge = once(lambda row: index.judge(text))
        return Typed(lambda row: judge(row)(*[row[i] for i in slots]),
                     DOUBLE)

    def word_index(self, tree):
        """For (columns) <@> text: the index, the columns' positions,
        and the text."""
        left, right = tree.args
        names = left.args if getattr(left, "name", "") == "row" else (left,)
        slots = [part if isinstance(part, Slot) else self.slot(part)
                 for part in names]
        text = self.adapt(self.compile(right), TEXT)
        if None in slots or text.type != TEXT:
            self.no_such("<@>", [self.compile(names[0]), text])
        if any(isinstance(part, (Column, Slot)) for part in parts(right)):
            raise DatabaseError("0A000", "the words after <@> cannot come "
                                "from a column")
        found = [self.columns[slot.index] for slot in slots]
        wanted = [column.name for column in found]
        for index in found[0].home.indexes if found[0].home else ():
            if index.method == "bm25" and index.fields == wanted:
                return index, [slot.index for slot in slots], text.run(())
        raise DatabaseError("55000", "<@> needs a bm25 index on "
                            f"({', '.join(wanted)})")
```

`CREATE INDEX` accepts the new kind for columns with text:

```python replace catalog.py check_method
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
```

```python replace catalog.py METHODS
METHODS = {"btree": (), "hnsw": OPERATORS, "bm25": ()}
```

```python replace catalog.py Catalog.make_index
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
```

```python imports catalog.py
from words import WordIndex
```

## Step 4: the best rows first

The step for the plan reads the rows in the order of their points. Texts without any of the words have no points. They come last, and only if somebody still asks for more rows.

```python add nodes.py
class WordScan(IndexScan):
    """The rows in the order of their points for some words."""

    def __init__(self, table, alias, index, text, rest=True):
        self.table, self.columns = table, table.columns(alias)
        self.index, self.text, self.rest = index, text, rest

    def rows(self):
        snapshot, seen = self.transaction.snapshot, set()
        for _, place in self.index.search(self.text):
            seen.add(place)
            row = self.table.read(place, snapshot)
            if row:
                yield row
        if self.rest:              # then those without any of the words
            for row in self.table.scan(snapshot):
                if row[len(self.table.fields)] not in seen:
                    yield row
```

```python inside planner.py Planner
    def by_words(self, select, source, node, tree, rest=True):
        """The rows with the most points for some words."""
        compiler = Compiler(self.all_columns)
        index, _, text = compiler.word_index(tree)
        if text is None:
            return None
        table = self.catalog.table(source.table)
        conditions = split_and(select.where)
        rows, _ = table.size()
        share = max(self.guess.share(conditions), 1 / max(rows, 1))
        need = min((select.limit + select.skip) / share, rows)
        scan = WordScan(table, source.alias, index, text, rest)
        return self.filter(price(scan, need, SEARCH + need * FETCH),
                           conditions)
```

## Step 5: merge two rankings

Now there are two rankings. The one by words finds the Rain Trio. The one by meaning finds something calm for a Sunday. Most people who search want a bit of both, and do not tell you which.

Can you add the two results? A cosine distance is between 0 and 2, and the points of BM25 can be 3 or 17. The sum would mean nothing. But both rankings have something in common: a *place*. First place is first place.

So forget the numbers, and use only the places. For each ranking, a row gets

```text
1 / (60 + its place)
```

and the row with the largest sum wins. This is called *reciprocal rank fusion*, RRF for short. The 60 makes sure that the first place in one ranking does not beat everything else. A row that is quite good in both rankings beats a row that is the best in only one.

[Figure: Two rankings become one](https://jeyavardhan-l.github.io/Make-your-own-Database/words.html#merge) Pick a search and see where each event was before and after the merge.

```python add nodes.py
CLOSE = 60                         # makes the first places more similar


class Fusion(Node):
    """Merges two rankings of rows from the same table."""

    def __init__(self, source, right, at):
        self.source, self.right = source, right
        self.columns, self.at = source.columns, at     # where the ctid is

    def rows(self):
        total, rows = {}, {}
        for ranking in (self.source, self.right):
            for place, row in enumerate(ranking.rows(), 1):
                key = row[self.at]
                total[key] = total.get(key, 0) + 1 / (CLOSE + place)
                rows[key] = row
        for key in sorted(total, key=total.get, reverse=True):
            yield rows[key]
```

In SQL it is called `rrf`:

```
SELECT name FROM events ORDER BY rrf(meaning <=> embed('rain trio'), (name, about) <@> 'rain trio') LIMIT 5;
```

It is not a normal function. A normal function calculates its result from a single row, and nobody can know the place of a row without looking at the others. So the planner recognizes the name, makes a plan for each of the two rankings, and puts the new step on top. Each ranking gives its best 40 rows, or more if the query asks for more.

```python inside planner.py Planner
    def by_both(self, select, source, node, tree):
        """The best rows of two rankings, merged by their places."""
        if len(tree.args) != 2:
            raise DatabaseError("42883", "rrf needs two rankings")
        depth = max(DEPTH, select.limit + select.skip)
        part = dataclasses.replace(select, limit=depth, skip=0)
        ways = []
        for ranking in tree.args:
            if getattr(ranking, "name", "") == "<@>":
                way = self.by_words(part, source, None, ranking, rest=False)
                if not way:
                    raise DatabaseError("22004", "the words are NULL")
            else:
                node = self.read(select)
                way = self.by_graph(part, source, node, ranking) or price(
                    Sort(node, [(Compiler(node.columns).compile(ranking).run,
                                 False)], depth), node.guess, node.cost)
            ways.append(price(Limit(way, depth, 0), depth, way.cost))
        at = len(self.catalog.table(source.table).fields)
        return price(Fusion(*ways, at), depth, ways[0].cost + ways[1].cost)
```

```python add planner.py
DEPTH = 40                         # how many rows of a ranking are merged
```

```python replace planner.py Planner.ranked
    def ranked(self, select, node, order):
        """ORDER BY … LIMIT: does an index have the rows in this order?"""
        source = select.tables[0] if len(select.tables) == 1 else None
        name = getattr(order[0].tree, "name", "") if order else ""
        if (source is None or source.args is not None or select.lock
                or select.distinct or select.limit is None
                or len(order) != 1 or order[0].down):
            if name == "rrf":
                raise DatabaseError("0A000", "rrf only works in SELECT … "
                                    "ORDER BY rrf(…) LIMIT …")
            return node, order
        way = {"<@>": self.by_words, "rrf": self.by_both}.get(
            name, self.by_graph)
        better = way(select, source, node, order[0].tree)
        return (better, []) if better else (node, order)
```

```python imports planner.py
import dataclasses
from nodes import Fusion, WordScan
```

## See it work

If your table `events` from chapter 13 is still there, leave out the first three commands.

```
shop=> CREATE TABLE events (id integer PRIMARY KEY, name text, kind text, city text, day date, price integer, about text, meaning vector(64));
CREATE TABLE
shop=> \i shop/events.sql
INSERT 0 200
shop=> UPDATE events SET meaning = embed(name || '. ' || about);
UPDATE 200
shop=> CREATE INDEX ON events USING bm25 (name, about);
CREATE INDEX
shop=> VACUUM ANALYZE events;
VACUUM
```

First the complaint, and then the same search by words:

```
shop=> SELECT name FROM events ORDER BY meaning <=> embed('rain trio') LIMIT 4;
         name
-----------------------
 Harvest Home
 Lanterns on the River
 Night Swimmers
 The Weather Machine
(4 rows)

shop=> SELECT name, about FROM events ORDER BY (name, about) <@> 'rain trio' LIMIT 4;
      name      |                                                about
----------------+------------------------------------------------------------------------------------------------------
 Rain Trio      | Piano, double bass and brushes on the drums. Slow pieces that leave a lot of room between the notes.
 After the Rain | Simple melodies on an old upright piano. The rain is on tape, unless it is real.
 Salon Mirabel  | French songs about rain, wine and lost letters, with an accordion.
 Low Tide       | A guitar trio plays unhurried music with the windows open to the sea.
(4 rows)
```

Rain Trio is first, because it is the only text with both words. Now a search that needs both, words and meaning. Somebody wants "a quiet evening with a saxophone":

```
shop=> SELECT name, about FROM events ORDER BY meaning <=> embed('a quiet evening with a saxophone') LIMIT 4;
        name         |                                    about
---------------------+------------------------------------------------------------------------------
 Midnight Tram       | Clarinet, vibraphone and bass. Relaxed swing for the last drink of the day.
 Ida Solheim Quartet | Saxophone and piano in long, calm lines. Music for a snowy evening.
 Blue Hour Piano     | Soft piano at sunset with a view of the river. A calm start to the evening.
 Harlow and Finch    | Two voices so close that they sound like one. Mostly sad songs, softly sung.
(4 rows)

shop=> SELECT name, about FROM events ORDER BY (name, about) <@> 'a quiet evening with a saxophone' LIMIT 4;
        name         |                                               about
---------------------+---------------------------------------------------------------------------------------------------
 Ida Solheim Quartet | Saxophone and piano in long, calm lines. Music for a snowy evening.
 Ballroom Ghosts     | Waltzes and foxtrots in a ballroom with mirrors. Evening dress is encouraged.
 Blue Hour Piano     | Soft piano at sunset with a view of the river. A calm start to the evening.
 Marta Vellin        | A single piano in a dark room. Quiet pieces for the end of the week, best heard with closed eyes.
(4 rows)

shop=> SELECT name, about FROM events ORDER BY rrf(meaning <=> embed('a quiet evening with a saxophone'), (name, about) <@> 'a quiet evening with a saxophone') LIMIT 4;
         name         |                                            about
----------------------+---------------------------------------------------------------------------------------------
 Ida Solheim Quartet  | Saxophone and piano in long, calm lines. Music for a snowy evening.
 Blue Hour Piano      | Soft piano at sunset with a view of the river. A calm start to the evening.
 Quiet Harbour        | Soft synthesizers and recordings of waves. People lie on mats and some of them fall asleep.
 The Silent Film Hour | A silent comedy from 1924 with a pianist who plays along live.
(4 rows)
```

By meaning, a clarinet comes first. By words, waltzes in a ballroom are second, because their text contains "evening", "with" and "a". The quartet with the saxophone is good in both, and so it wins. This is what people call *hybrid search*.

It is still SQL, so a condition works as always. Look at the plan:

```
shop=> EXPLAIN SELECT name FROM events WHERE city = 'Bergen' ORDER BY rrf(meaning <=> embed('saxophone'), (name, about) <@> 'saxophone') LIMIT 3;
                                           QUERY PLAN
------------------------------------------------------------------------------------------------
 Limit
    -> Project
       -> Fusion  (guess 40 rows, cost 860)
          -> Limit  (guess 40 rows, cost 220)
             -> Sort  (guess 25 rows, cost 220)
                -> Filter: city = 'Bergen'  (guess 25 rows, cost 220)
                   -> Table scan on events  (guess 200 rows, cost 200)
          -> Limit  (guess 40 rows, cost 640)
             -> Filter: city = 'Bergen'  (guess 25 rows, cost 640)
                -> Index scan on events using events_name_about_idx  (guess 200 rows, cost 620)
(10 rows)
```

And now the honest part. Does the merged search find the Rain Trio?

```
shop=> SELECT name FROM events ORDER BY rrf(meaning <=> embed('rain trio'), (name, about) <@> 'rain trio') LIMIT 8;
         name
-----------------------
 Salon Mirabel
 After the Rain
 Slow Food, Slow Music
 Low Tide
 Kitchen Knives
 Harvest Home
 Rain Trio
 Lanterns on the River
(8 rows)
```

It is at place 7. That is better than 49, but not good. The fusion sees that Rain Trio is first in one ranking, and does not see *how clearly* it is first. Events that are fairly good in both rankings pass it. In a real shop, look for an exact name first, for example with `WHERE lower(name) = 'rain trio'`, and show this event above all others.

```
python check.py 15
```

## Common traps

> **Adding points and distances.** It looks simpler than RRF, and it works until the points become larger. BM25 has no upper limit, so one rare word can drown the meaning completely.

> **Expecting "songs" to find "song".** Your index compares whole words. For it, these are as different as "song" and "tax". The search by meaning helps here, and that is one more reason to merge both.

> **Two indexes, one text.** If the vector was made from the name and the description, but the word index only covers the description, the two rankings talk about different texts. Use the same columns.

## How PostgreSQL does it

- **Its own text search.** PostgreSQL has the types `tsvector` and `tsquery` and an inverted index called GIN. It cuts off endings, so "songs" and "song" are the same, and it knows which words to leave out in many languages. Its ranking does not know how rare a word is in your table.
- **BM25 comes from extensions**, for example pg_textsearch and ParadeDB's pg_search. They compress the entries of the index and skip those that cannot make it into the best ten. Yours reads all entries of each word.
- **No `rrf`.** In PostgreSQL, you write the two searches as subqueries, number their rows with `row_number()`, join them, and add up the fractions yourself. It is the same calculation, only longer.
- **Old versions.** Until the vacuum comes, removed texts count when your index weighs a word. Some search engines work this way, too.

## Say it out loud

**In:** Our product search uses embeddings. Users complain that it does not find products by their exact name. What would you do?

**Out:** Embeddings find what is similar, so an exact name can lose against something related. I would add a keyword index with BM25 and merge both rankings, for example with reciprocal rank fusion. It only uses the positions, so I do not have to compare scores that have nothing in common. For exact names and product numbers I would check for a direct hit first, because a fusion can still push it down. And I would collect real searches with the right answers, to measure whether it gets better.

## Test yourself

<details><summary>Why does the word "a" hardly change the order of the results?</summary>

It is in most of the texts, so its rarity is small. Here it is in 126 of 200, which gives 0.46. For "saxophone", which is in one text, it is 4.9.
</details>

<details><summary>An event is at place 3 in one ranking and does not appear in the other. Another one is at place 20 in both. Which one wins with RRF?</summary>

The second one. 1/63 is about 0.016. Two times 1/80 is 0.025.
</details>

<details><summary>Why can <code>rrf</code> not be an ordinary function like <code>lower</code>?</summary>

An ordinary function gets the values of one row. The place of a row in a ranking depends on all the other rows, so the planner has to build steps that look at all of them.
</details>
