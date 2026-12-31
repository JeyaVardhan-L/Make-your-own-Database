"""The PostgreSQL wire protocol, version 3.0: messages as bytes."""
import struct

from errors import DatabaseError, Disconnected

BIGGEST = 64 * 1024 * 1024         # bytes in one message

# These take the place of a version number in the first message.
CANCEL_REQUEST = 80877102
SSL_REQUEST = 80877103
GSS_REQUEST = 80877104


def read_exactly(stream, count):
    data = stream.read(count)
    if len(data) < count:
        raise Disconnected
    return data


def read_body(stream, smallest, biggest):
    """A length, and then as many bytes as it promises."""
    size, = struct.unpack("!i", read_exactly(stream, 4))
    if not smallest <= size <= biggest:
        raise DatabaseError("08P01", "invalid message length")
    return read_exactly(stream, size - 4)


def read_startup(stream):
    """The first message: a version number, then names and values."""
    body = read_body(stream, 8, 10_000)
    version, = struct.unpack("!i", body[:4])
    words = body[4:].decode("utf-8", "replace").split("\0")
    return version, dict(zip(words[::2], words[1::2]))


def read_message(stream):
    """Any later message: its letter and its body."""
    kind = read_exactly(stream, 1)
    return kind, read_body(stream, 4, BIGGEST)


def message(kind, body=b""):
    return kind + struct.pack("!i", len(body) + 4) + body


def text(value):
    """Text ends with a zero byte."""
    return value.encode() + b"\0"


def welcome():
    return message(b"R", struct.pack("!i", 0))


def setting(name, value):
    return message(b"S", text(name) + text(value))


def ready(state=b"I"):
    return message(b"Z", state)    # I for idle


def error(problem, severity="ERROR"):
    fields = [("S", severity), ("V", severity),
              ("C", problem.code), ("M", str(problem))]
    body = b"".join(name.encode() + text(value) for name, value in fields)
    return message(b"E", body + b"\0")


def row_description(columns):
    body = struct.pack("!h", len(columns))
    for name, type_ in columns:
        body += text(name) + struct.pack(
            "!ihihih", 0, 0, type_.number, type_.size, -1, 0)
    return message(b"T", body)


def data_row(values):
    """Values arrive as text. None stands for NULL."""
    body = struct.pack("!h", len(values))
    for value in values:
        if value is None:
            body += struct.pack("!i", -1)
        else:
            data = value.encode()
            body += struct.pack("!i", len(data)) + data
    return message(b"D", body)


def complete(tag):
    return message(b"C", text(tag))


def empty_query():
    return message(b"I")


def oldest_version(extras):
    """We speak 3.0 only, and we know none of these extras."""
    body = struct.pack("!ii", 3 << 16, len(extras))
    return message(b"v", body + b"".join(text(name) for name in extras))


def login_step(number, text=""):
    """10: use SCRAM. 11: my random text. 12: my proof."""
    return message(b"R", struct.pack("!i", number) + text.encode())


def read_password(stream):
    """The client's part of a login."""
    kind, body = read_message(stream)
    if kind != b"p":
        raise DatabaseError("08P01", "expected a password message")
    return body
