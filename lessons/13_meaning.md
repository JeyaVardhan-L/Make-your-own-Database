# 13. Search by meaning

Turn texts into points, so that things with a similar meaning are close together, and let SQL find the nearest ones.

Nightowl has grown to two hundred events, and each has a short description. On Sunday afternoon somebody types "something calm for a Sunday evening" into the search box and finds nothing.

The shop searches with `LIKE '%calm%'`. This finds texts that contain the four letters c, a, l, m. It does not find "soft piano at sunset", or "the quietest concert of the year", because no letter in them says that quiet and calm are nearly the same.

## Words as points

Imagine a map on which every word has a place. "Quiet" and "calm" are neighbours. "Trumpet" is near "trombone", and both are far away from "invoice". On such a map you can measure how similar two words are: with a ruler.

A flat map has too few directions for this. "Trumpet" should be near other instruments, and also near "loud", "jazz" and "brass". So take 64 directions instead of two. A place on this map is a list of 64 numbers, called a *vector*. The numbers have no meaning one by one. Only the distances count.

Where do the places come from? A program reads a huge amount of text and moves the words around, until words that are used in similar ways are close to each other. This takes a lot of computing, but it has to be done only once. The course contains a finished map with 29,528 words and parts of words, in the file `shop/words.bin`. It was made from the model *potion-base-2M* by the Minish Lab, which anybody may use under the MIT license. `shop/words.md` has the details.

A text gets a place, too. Take the average of all its words. This is called an *embedding* of the text.

[Figure: Two hundred events on a map](https://jeyavardhan-l.github.io/Make-your-own-Database/meaning.html#map) Choose a search text and see which events are closest to it.

The map in the figure is flat, so it had to squeeze 64 directions into two. That is why the nearest dots on the screen are not always the nearest events. The list was calculated with all 64 numbers.

## Step 1: a type for vectors

A column of the type `vector(64)` holds 64 numbers. On the disk, each one takes 4 bytes. That is less exact than the 8 bytes of `double precision`, and quite enough for a place on a map.

```python add values.py
def vector(size):
    """The type of a list of numbers, such as vector(64)."""
    if not 1 <= size <= 1900:      # a row must fit into a page
        raise DatabaseError("22023", "a vector has 1 to 1900 dimensions")
    name = f"vector({size})"
    return TYPES.setdefault(name, Type(name, 16385, 4 * size))


def is_vector(type_):
    return type_.name.startswith("vector")


def named(name):
    """The type with this name, as the catalog has written it down."""
    if name.startswith("vector"):
        return vector(int(name[7:-1]))
    return TYPES[name]


def read_vector(type_, text):
    """'[1,2.5,3]' becomes numbers, as exact as 4 bytes can be."""
    if text.strip()[:1] + text.strip()[-1:] != "[]":
        raise ValueError
    numbers = [float(part) for part in text.strip()[1:-1].split(",")]
    size = type_.size // 4
    if len(numbers) != size:
        raise DatabaseError("22000", f"expected {size} dimensions, "
                            f"not {len(numbers)}")
    if not all(abs(number) < 3.4e38 for number in numbers):
        raise DatabaseError("22003", "this number does not fit into a vector")
    return struct.unpack(f"{size}f", struct.pack(f"{size}f", *numbers))


def short_number(number):
    """As few digits as possible, but enough to get the same 4 bytes."""
    exact = struct.pack("f", number)
    for digits in range(6, 10):
        text = f"{number:.{digits}g}"
        if struct.pack("f", float(text)) == exact:
            break
    return text
```

The numbers in clients' messages are text, as always. To store a vector, the layout packs all its numbers into one field of a fixed length:

```python replace values.py Layout
class Layout:
    """How the rows of one table become bytes, and rows again."""

    def __init__(self, types):
        self.vectors = [(i, struct.Struct(f"!{type_.size // 4}f"))
                        for i, type_ in enumerate(types) if is_vector(type_)]
        self.empty = [b"" if is_vector(type_) else 0 for type_ in types]
        codes = [f"{type_.size}s" if is_vector(type_)
                 else CODES.get(type_.name, "I") for type_ in types]
        self.fixed = struct.Struct("!Q" + "".join(codes))
        self.long = [i for i, type_ in enumerate(types) if type_.size < 0]
        self.dates = [i for i, type_ in enumerate(types) if type_ == DATE]

    def encode(self, row):
        missing, values, texts = 0, list(row), []
        for i in self.dates:
            if row[i] is not None:
                values[i] = row[i].toordinal()     # days since the year 1
        for i, shape in self.vectors:
            if row[i] is not None:
                values[i] = shape.pack(*row[i])
        for i in self.long:
            if row[i] is not None:
                texts.append(row[i].encode())
                values[i] = len(texts[-1])
        for i, value in enumerate(row):
            if value is None:
                missing |= 1 << i
                values[i] = self.empty[i]
        return self.fixed.pack(missing, *values) + b"".join(texts)

    def decode(self, data):
        missing, *row = self.fixed.unpack_from(data)
        at = self.fixed.size
        for i in self.long:
            end = at + row[i]
            row[i], at = data[at:end].decode(), end
        for i in self.dates:
            row[i] = date.fromordinal(row[i] or 1)
        for i, shape in self.vectors:
            row[i] = shape.unpack(row[i])
        if missing:
            for i in range(len(row)):
                if missing >> i & 1:
                    row[i] = None
        return tuple(row)
```

The three functions that every type goes through learn about vectors:

```python replace values.py from_text
def from_text(type_, text):
    try:
        if type_ in (INTEGER, BIGINT):
            return fit(type_, int(text))
        if type_ == DOUBLE:
            return float(text)
        if type_ == BOOLEAN:
            return BOOLEANS[text.strip().lower()]
        if type_ == DATE:
            return date.fromisoformat(text.strip())
        if is_vector(type_):
            return read_vector(type_, text)
        return text
    except (ValueError, KeyError):
        raise DatabaseError(
            "22P02", f'invalid input for type {type_.name}: "{text}"'
        ) from None
```

```python replace values.py to_text
def to_text(type_, value):
    if type_ == BOOLEAN:
        return "t" if value else "f"
    if type_ == DOUBLE:
        text = repr(value).removesuffix(".0")
        return {"inf": "Infinity", "-inf": "-Infinity",
                "nan": "NaN"}.get(text, text)
    if type_.name == "tid":            # the place of a row
        return "({},{})".format(*value)
    if is_vector(type_):
        return "[" + ",".join(map(short_number, value)) + "]"
    return str(value)
```

```python replace values.py sort_key
def sort_key(type_, value):
    """Bytes that sort in the same order as the values."""
    if value is None:
        return b"\1"               # after everything else
    if type_ == DATE:
        value = value.toordinal()
    if type_ == DOUBLE:
        bits, = struct.unpack("!Q", struct.pack("!d", value + 0.0))
        bits ^= (1 << 64) - 1 if value < 0 else 1 << 63
        return b"\0" + struct.pack("!Q", bits)
    if type_ == TEXT:
        return b"\0" + value.encode().replace(b"\0", b"\0\xff") + b"\0\0"
    if is_vector(type_):
        return b"\0" + b"".join(sort_key(DOUBLE, x) for x in value)
    return b"\0" + struct.pack("!Q", value + (1 << 63))
```

The parser reads the size, and the catalog finds the type again after a restart:

```python replace sql.py Parser.type
    def type(self):
        name = self.name()
        if name == "double":
            self.expect("precision")
            name = "double precision"
        if name == "vector":
            self.expect("(")
            size = self.whole_number()
            self.expect(")")
            return vector(size)
        if name not in TYPES:
            raise DatabaseError("42704", f'type "{name}" does not exist')
        return TYPES[name]
```

```python imports sql.py
from values import vector
```

```python replace catalog.py Catalog.load_table
    def load_table(self, number, details):
        fields = [Field(name, named(type_), required)
                  for name, type_, required in details["fields"]]
        self.tables[details["name"]] = Table(
            number, details["name"], fields, self.pool.open(f"{number}.db"))
```

```python imports catalog.py
from values import named
```

`ANALYZE` would sort all vectors and look for common ones, which helps nobody. So it leaves them out:

```python replace stats.py analyze
def analyze(table, rows):
    """Yield a summary of each column."""
    for i, field in enumerate(table.fields):
        if is_vector(field.type):
            continue
        values = sorted(row[i] for row in rows if row[i] is not None)
        count = Counter(values)
        last = len(values) - 1
        yield {
            "table": table.number, "column": field.name,
            "rows": len(rows), "pages": table.heap.file.count,
            "nulls": len(rows) - len(values), "distinct": len(count),
            "common": [(short(field.type, value), n)
                       for value, n in count.most_common(10) if n > 1],
            "bounds": [short(field.type, values[last * k // PARTS])
                       for k in range(PARTS + 1)] if values else []}
```

```python imports stats.py
from values import is_vector
```

## Step 2: how far is it?

There are three common ways to compare two vectors. The signs for them come from *pgvector*, the extension that teaches PostgreSQL about vectors.

- `<->` is the ordinary distance, as measured with a ruler.
- `<=>` is the *cosine distance*. It only looks at the direction. If two vectors point the same way, it is 0, however long they are. For opposite directions it is 2.
- `<#>` multiplies the numbers pair by pair, adds everything up, and changes the sign, so that smaller means closer here, too. For vectors of length 1 it gives the same order as `<=>` with less work.

[Figure: Three ways to measure](https://jeyavardhan-l.github.io/Make-your-own-Database/meaning.html#measure) Turn and stretch one of two arrows, and compare the three distances.

For texts, the direction is what counts, so use `<=>`.

```python add expressions.py
def cosine(a, b):
    size = math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))
    return 1 - math.sumprod(a, b) / size if size else math.nan


DISTANCES = {"<->": math.dist, "<=>": cosine,
             "<#>": lambda a, b: -math.sumprod(a, b)}


def once(run):
    """Remember the value of an expression that never changes."""
    found = []

    def get(row):
        if not found:
            found.append(run(row))
        return found[0]
    return get
```

`math.dist` and `math.sumprod` are written in C. A loop in Python would be many times slower, and we will call them for every row.

What is `once` for? Look at this query:

```
SELECT name FROM events ORDER BY meaning <=> embed('something calm') LIMIT 5;
```

The left side is different for each row, but `embed('something calm')` is always the same. Without `once`, the database would calculate it two hundred times. An expression without any column can only have one value. So calculate it when it is needed for the first time, and keep it.

```python replace expressions.py Compiler.compile
    def compile(self, tree):
        if isinstance(tree, Call) and tree.name in DISTANCES:
            typed = self.distance(tree)
        else:
            kind = type(tree).__name__.lower()
            typed = getattr(self, "compile_" + kind)(tree)
        if isinstance(tree, Call) and not any(
                isinstance(part, (Column, Slot)) for part in parts(tree)):
            return Typed(once(typed.run), typed.type)
        return typed

    def distance(self, tree):
        sides = [self.compile(arg) for arg in tree.args]
        known = [side.type for side in sides if is_vector(side.type)]
        if known:
            sides = [self.adapt(side, known[0]) for side in sides]
        types = [side.type for side in sides]
        if not all(is_vector(type_) for type_ in types):
            self.no_such(tree.name, sides)
        if types[0] != types[1]:
            sizes = [str(type_.size // 4) for type_ in types]
            raise DatabaseError("22000", "different vector dimensions "
                                + " and ".join(sizes))
        return Typed(strict(DISTANCES[tree.name],
                            *(side.run for side in sides)), DOUBLE)
```

```python imports expressions.py
import math
from sql import Call, parts
from values import is_vector, vector
```

`ORDER BY … LIMIT 5` needs no change. Since chapter 5, the sort step keeps only the best five rows while it reads.

## Step 3: from text to vector

The file `shop/words.bin` begins with the number of words and the size of the vectors. Then come the words, one per line, and then the vectors. To save space, each number of a vector is stored as a single byte between -127 and 127. In front of them is one factor for the whole vector. The file is 2.2 MB instead of 7.7 MB, and the vectors of all our events still point in almost the same direction as with the exact numbers.

```python new meaning.py
"""Meaning: turns a text into a point, with the help of word vectors."""
import math
import re
import struct
import unicodedata
from functools import lru_cache

from errors import DatabaseError

FILE = "shop/words.bin"            # seen from where the server started


def plain(text):
    """Without capital letters and accents."""
    text = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


class Words:
    """The word vectors from the file."""

    def __init__(self, path):
        with open(path, "rb") as file:
            count, self.size = map(int, file.readline().split())
            self.rows = {file.readline()[:-1].decode(): i
                         for i in range(count)}
            self.data = file.read()
        self.row = struct.Struct(f"!f{self.size}b")

    def vector(self, piece):
        factor, *numbers = self.row.unpack_from(
            self.data, self.rows[piece] * self.row.size)
        return [factor * number for number in numbers]
```

Before you can look words up, you have to cut the text into words. `plain` has already removed capital letters and accents. But what about a word that is not in the file? Many long words are made of parts that are. "Vibraphonist" is unknown, so take the longest beginning that you know, then the longest part that continues it, and so on. You get `vi`, `##bra`, `##phon` and `##ist`. The file marks parts that continue a word with `##`, because the "bra" in the middle of this word has nothing to do with the word "bra".

```python inside meaning.py Words
    def pieces(self, text):
        """Cut a text into words that we know, or parts of words."""
        for word in re.findall(r"\w+|[^\w\s]", plain(text)):
            yield from self.split(word)

    def split(self, word):
        """Always take the longest beginning that we know."""
        found, at = [], 0
        while at < len(word):
            for end in range(len(word), at, -1):
                piece = ("##" if at else "") + word[at:end]
                if piece in self.rows:
                    break
            else:
                return []              # nothing fits, so leave it out
            found.append(piece)
            at = end
        return found
```

The text's vector is the average of its pieces, stretched to the length 1. Then all texts can be compared, however long they are. It does not matter whether you divide by the number of words before stretching, so leave this out:

```python inside meaning.py Words
    def embed(self, text):
        vectors = [self.vector(piece) for piece in self.pieces(text)]
        if not vectors:
            return None
        total = [sum(numbers) for numbers in zip(*vectors)]
        length = math.hypot(*total) or 1.0
        return tuple([number / length for number in total])
```

```python add meaning.py
@lru_cache(1)
def words():
    """Read the file when somebody needs it for the first time."""
    try:
        return Words(FILE)
    except OSError:
        raise DatabaseError("58P01", f"cannot read {FILE}. Start the server "
                            "in the folder of the course") from None


def embed(text):
    return words().embed(text)
```

```python try
known = {"vi", "##bra", "##phon", "##ist", "trumpet", "##s"}


def split(word):
    found, at = [], 0
    while at < len(word):
        for end in range(len(word), at, -1):
            piece = ("##" if at else "") + word[at:end]
            if piece in known:
                break
        else:
            return []
        found.append(piece)
        at = end
    return found


assert split("vibraphonist") == ["vi", "##bra", "##phon", "##ist"]
assert split("trumpets") == ["trumpet", "##s"]
assert split("xylophone") == []
```

Now make it a function of SQL:

```python add expressions.py
FUNCTIONS["embed"] = [TEXT], vector(64), embed
```

```python imports expressions.py
from meaning import embed
```

## See it work

The file `shop/events.sql` contains the shop's two hundred events. Every name and every description was invented for this guide. Restart your server, make a table, and load the file. The command `\i` runs a file with SQL. Both `psql` and `talk.py` know it.

```
shop=> CREATE TABLE events (id integer PRIMARY KEY, name text, kind text, city text, day date, price integer, about text, meaning vector(64));
CREATE TABLE
shop=> \i shop/events.sql
INSERT 0 200
shop=> SELECT name FROM events WHERE about LIKE '%calm%';
        name
---------------------
 Ida Solheim Quartet
 Blue Hour Piano
 Silver Needle
(3 rows)
```

Three events contain the letters. Now give each event its place on the map, and ask again:

```
shop=> UPDATE events SET meaning = embed(name || '. ' || about);
UPDATE 200
shop=> SELECT name, about FROM events ORDER BY meaning <=> embed('something calm for a Sunday evening') LIMIT 5;
        name         |                                    about
---------------------+-----------------------------------------------------------------------------
 Blue Hour Piano     | Soft piano at sunset with a view of the river. A calm start to the evening.
 Hush                | The quietest concert of the year. Shoes stay outside and phones stay off.
 Breathe Out         | Gentle yoga with live cello music. Suitable for beginners and stiff backs.
 Bonfire Hymns       | Outdoors around a fire. Song sheets are handed out and nobody is judged.
 Riot at the Library | Loud songs about quiet places. All proceeds go to the city library.
(5 rows)
```

Only the first of these texts contains the word "calm". The last one is about loud songs, and it got in because of its "quiet places". And because it is SQL, you can combine it with everything you already have:

```
shop=> SELECT name, day, price FROM events WHERE city = 'Vienna' AND price < 20 ORDER BY meaning <=> embed('I cannot sleep') LIMIT 3;
            name             |    day     | price
-----------------------------+------------+-------
 The Late Shift              | 2027-10-21 |    15
 Evening Prayer for Doubters | 2027-11-06 |    12
 Songs for Sleeping Trains   | 2027-10-12 |    16
(3 rows)
```

Now look at what does *not* work:

```
shop=> SELECT name, about FROM events ORDER BY meaning <=> embed('loud and angry music') LIMIT 3;
       name       |                                       about
------------------+------------------------------------------------------------------------------------
 The Slow Readers | Sleepy guitars and mumbled words. Perfect for people who dislike being shouted at.
 Nine Volt Parade | Twenty songs in forty minutes. Fast, angry and very funny.
 Bubblegum Riot   | Sweet melodies, rude words and a very pink stage.
(3 rows)

shop=> SELECT name FROM events ORDER BY meaning <=> embed('not calm') LIMIT 3;
      name
----------------
 Hush
 The Late Shift
 Silver Needle
(3 rows)
```

The first answer contains a band for people who dislike being shouted at. "Shouted" is close to "loud", and an average does not know that the sentence says the opposite. The second one is worse. "Not calm" lies very near to "calm", because "not" is only one more word in the average.

```
python check.py 13
```

## Common traps

> **A new text with an old vector.** If somebody changes the description of an event, its vector does not change by itself. Update both in the same transaction.

> **Mixing two models.** Each model has a map of its own. The distance between a vector from one and a vector from another is a number, but it means nothing. If you change the model, all vectors have to be calculated again.

> **There is always a nearest one.** If you search for "tax return", you still get five concerts. The database cannot tell you that nothing fits. Look at the distance too, and test which values are still useful for your texts.

## How PostgreSQL does it

- **An extension.** PostgreSQL itself has no vectors. The type, the three signs and the indexes come from pgvector. Your syntax is the same.
- **No `embed`.** With pgvector, the program calculates the vectors and sends them as numbers. A function in the database that calls a model exists in some services and extensions.
- **Better models.** Averaging word vectors is about the simplest thing that works. Larger models read the whole sentence and understand "not" and the order of words much better. Their vectors often have several hundred or more than a thousand numbers, and calculating them takes a graphics card or a service.
- **Speed.** pgvector compares vectors with special instructions of the processor that handle many numbers at once. Yours is slower, but the principle is the same: every row is compared.

## Say it out loud

**In:** What is an embedding, and why does a search with embeddings find "quiet concert" when I type "calm music"?

**Out:** An embedding is a list of numbers that gives a text a place in a space with many directions. A model was trained so that texts with a similar meaning get places close together. The search calculates the place of the question with the same model and returns the nearest texts. "Quiet" and "calm" are used in similar ways, so their places are close, although they have no letters in common that would help.

## Test yourself

<details><summary>Why does it not matter for <code>&lt;=&gt;</code> that one description has five words and another one has fifty?</summary>

It only compares directions. A sum of more words makes a longer vector, but the length does not count.
</details>

<details><summary>A table has 200 rows. How many times is <code>embed('something calm')</code> calculated in one query, and why?</summary>

Once. It does not contain a column, so it has the same value for every row, and `once` keeps it.
</details>

<details><summary>What happens to "calm music" and "music calm"?</summary>

They get exactly the same place, because an average does not know the order. "Dog bites man" and "man bites dog" would be the same, too.
</details>
