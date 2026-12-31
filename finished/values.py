"""The types a column can have."""
from typing import NamedTuple
import struct
from datetime import date
from errors import DatabaseError


class Type(NamedTuple):
    name: str
    number: int                    # how PostgreSQL's clients know the type
    size: int                      # in bytes, or -1 if it varies


INTEGER = Type("integer", 23, 4)


BIGINT = Type("bigint", 20, 8)
DOUBLE = Type("double precision", 701, 8)
BOOLEAN = Type("boolean", 16, 1)
DATE = Type("date", 1082, 4)
TEXT = Type("text", 25, -1)

CODES = {"integer": "i", "bigint": "q", "double precision": "d",
         "boolean": "?", "date": "i"}      # anything else: a length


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


UNKNOWN = Type("unknown", 705, -2)   # 'quoted' text whose type is open

TYPES = {type_.name: type_ for type_ in
         (INTEGER, BIGINT, DOUBLE, BOOLEAN, DATE, TEXT)}
TYPES |= {"int": INTEGER, "float": DOUBLE, "bool": BOOLEAN,
          "varchar": TEXT}
NUMBERS = [INTEGER, BIGINT, DOUBLE]  # each one fits into the next
BOOLEANS = {"t": True, "true": True, "f": False, "false": False}


def fit(type_, value):
    """Refuse whole numbers that need more bytes than the type has."""
    if type_ in (INTEGER, BIGINT) and value is not None:
        limit = 1 << 8 * type_.size - 1
        if not -limit <= value < limit:
            raise DatabaseError("22003", f"{type_.name} out of range")
    return value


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
