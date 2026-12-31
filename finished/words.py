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
