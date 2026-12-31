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

    def embed(self, text):
        vectors = [self.vector(piece) for piece in self.pieces(text)]
        if not vectors:
            return None
        total = [sum(numbers) for numbers in zip(*vectors)]
        length = math.hypot(*total) or 1.0
        return tuple([number / length for number in total])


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
