# 1. Talk to psql

Open a door that PostgreSQL's own client can walk through, and answer its first question.

Meet Nightowl, a small shop that sells concert tickets. Its orders live in a text file on one laptop. This morning the owner asked how many tickets were sold last night. The answer took an hour, because only one person knows the script that reads the file.

Nightowl needs a *database*: a program that keeps the data and answers questions about it, for anybody who asks. In seventeen chapters you will write one. It starts here with a program that can answer a single question.

## Borrow a language

Somebody has to ask the questions. You could write your own client program for that, and then everyone at Nightowl would have to learn it.

There is a better way. PostgreSQL is a well known database, and it comes with a client called `psql`. You type a question, `psql` sends it to the database and prints the answer as a table. If your program answers in the way PostgreSQL does, `psql` will not notice the difference.

So you need to know what the two say to each other. That set of rules is called the *wire protocol*. It is public, and PostgreSQL's manual describes every byte.

Some words before you look at it. The program that waits for questions is the *server*. The program that asks is the *client*. A TCP *connection* joins them. It works like a pipe: bytes that go in at one end come out at the other end, in the same order.

[Figure: The first conversation](https://jeyavardhan-l.github.io/Make-your-own-Database/wire.html#talk) Press Next to follow the messages between `psql` and the server. The boxes at the bottom show what each message is made of.

It takes a few polite sentences to get to the question:

1. `psql` asks whether the connection can be encrypted. Your server says no, with the single letter `N`.
2. `psql` says who it is and which database it wants. This is the *startup message*.
3. The server says "come in", tells `psql` a few facts about itself, and says that it is ready.
4. From now on `psql` sends a query, the server answers it and says "ready" again. This repeats until `psql` says goodbye.

## Every message says how long it is

The pipe has one surprise. It keeps the order of your bytes, and it does not keep your messages apart. If `psql` sends 15 bytes, your program may receive 15, or 3 now and 12 a little later.

So how do you know when a message is complete? The protocol solves this by announcing the length first. After the greeting, every message has the same three parts:

| Part | Size | What it is |
|---|---|---|
| Type | 1 byte | A letter. `Q` is a query |
| Length | 4 bytes | How many bytes follow, counting these 4 |
| Body | the rest | What the message says |

[Figure: Is the message complete?](https://jeyavardhan-l.github.io/Make-your-own-Database/wire.html#frame) Type a query. Then drag the slider to let its bytes arrive one by one, and watch what the server can know at each point.

The length counts its own 4 bytes, but not the letter in front. It is easy to be off by four here, and everything after that turns to nonsense.

The startup message is the one exception. It has no letter in front. PostgreSQL's manual only says that this has historical reasons.

## Step 1: errors with a code

Work in the `workspace` folder, and make the first file. Things will go wrong for two different reasons, and it helps to give each its own name.

```python new errors.py
"""The two ways in which things go wrong."""


class DatabaseError(Exception):
    """Something to tell the client. The code is one that PostgreSQL uses."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Disconnected(Exception):
    """The client has gone. There is nobody left to tell."""
```

PostgreSQL gives every error a code of five characters. `42601` means "syntax error", for example. Programs look at the code, and people read the text.

## Step 2: read a message

Python can wrap a connection so that it reads like a file. Then `stream.read(5)` waits until all five bytes are there. It returns fewer only when the client has closed the connection.

```python new wire.py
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
```

`struct` turns bytes into numbers and back. In `"!i"`, the `i` stands for a whole number of 4 bytes. The `!` says that the big end comes first, which is how numbers travel through networks. So the four bytes `0 0 0 14` are the number 14.

Look at the check in `read_body`. Without it, a broken client could announce two billion bytes, and your server would sit there and wait for them.

The names and values in the startup message are separated by zero bytes. `split` gives one long list of words. The last line takes every second word as a name and the words after them as values.

## Step 3: write a message

Going the other way is easier. One function puts the letter and the length in front of a body, and all the others use it.

```python add wire.py
def message(kind, body=b""):
    return kind + struct.pack("!i", len(body) + 4) + body


def text(value):
    """Text ends with a zero byte."""
    return value.encode() + b"\0"


def welcome():
    return message(b"R", struct.pack("!i", 0))


def setting(name, value):
    return message(b"S", text(name) + text(value))


def ready():
    return message(b"Z", b"I")     # I for idle


def error(problem, severity="ERROR"):
    fields = [("S", severity), ("V", severity),
              ("C", problem.code), ("M", str(problem))]
    body = b"".join(name.encode() + text(value) for name, value in fields)
    return message(b"E", body + b"\0")
```

An error has several fields. Each one starts with a letter: `C` for the code and `M` for the text a person reads. A zero byte ends the list.

## Step 4: send a table

An answer to a query is a small table, even if it holds just one number. It takes three kinds of message to send it:

| Letter | Name | What it says |
|---|---|---|
| `T` | Row description | The name and type of each column |
| `D` | Data row | The values of one row. There is one `D` for every row |
| `C` | Command complete | The table is finished, and it had this many rows |

[Figure: An answer, taken apart](https://jeyavardhan-l.github.io/Make-your-own-Database/wire.html#answer) Choose a value and see the messages that carry it. Compare an empty text with NULL.

*NULL* is how databases say "there is no value here". It is different from an empty text, so it needs its own sign. A length of -1 says "NULL", and no bytes follow.

```python add wire.py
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
```

The six numbers after a column's name matter less than they seem to. You need two of them: the number of the type, and its size in bytes. The others say which stored table the column comes from. Your server has no tables yet, so they stay 0.

Now test it. Save this as `try.py` in `workspace` and run it with `python try.py`. If it prints nothing, everything is right.

```python try
import io

from errors import Disconnected
from wire import message, read_message

whole = message(b"Q", b"SELECT 1;\0")
assert whole == b"Q\0\0\0\x0eSELECT 1;\0"
assert read_message(io.BytesIO(whole)) == (b"Q", b"SELECT 1;\0")

for cut in range(len(whole)):
    try:
        read_message(io.BytesIO(whole[:cut]))
    except Disconnected:
        continue
    raise AssertionError(f"{cut} bytes should not be enough")
```

`io.BytesIO` is a pretend connection that holds bytes you chose. The loop cuts the message at every possible place, and no piece may pass for a whole one.

## Step 5: a database that knows one answer

Keep the server and the database apart. The server knows about connections and bytes. The database gets a text and gives back results. It does not know who is asking, and it never sees a byte of the protocol.

```python new values.py
"""The types a column can have."""
from typing import NamedTuple


class Type(NamedTuple):
    name: str
    number: int                    # how PostgreSQL's clients know the type
    size: int                      # in bytes, or -1 if it varies


INTEGER = Type("integer", 23, 4)
```

Why 23? PostgreSQL gives every type a number, and its clients know the common ones by heart. If you say 23, `psql` treats the value as a whole number and lines it up on the right.

```python new database.py
"""The database: a query goes in, results come out."""
import re
from typing import NamedTuple

from errors import DatabaseError
from values import INTEGER


class Result(NamedTuple):
    tag: str                       # what was done, such as SELECT 1
    columns: list = ()             # pairs of a name and a type
    rows: list = ()                # each row is a list of values


class Database:
    def run(self, sql):
        """Give one result for every statement in `sql`."""
        if not sql.strip(" \n\r\t;"):
            return                 # nothing was asked
        found = re.fullmatch(r"\s*select\s+(-?\d{1,9})\s*;?\s*", sql, re.I)
        if not found:
            raise DatabaseError(
                "42601", "I only understand SELECT and a number so far")
        number = int(found[1])
        yield Result("SELECT 1", [("?column?", INTEGER)], [[number]])
```

Two things look strange here. The tag `SELECT 1` does not repeat the question. It says that a SELECT returned one row. `SELECT 42` has the same tag. And `?column?` is the name PostgreSQL gives to a column when you did not choose one.

The regular expression is a stand-in. In chapter 4 a real parser takes its place, and the server will not notice.

## Step 6: one client

Each client gets a `Connection` object that looks after it from hello to goodbye. Start with the greeting.

```python new server.py
"""The server: looks after connections and leaves queries to the database."""
import socket
import threading
import traceback

import wire
from errors import DatabaseError, Disconnected

SETTINGS = {
    "server_version": "14.0",
    "server_encoding": "UTF8",
    "client_encoding": "UTF8",
    "standard_conforming_strings": "on",
    "DateStyle": "ISO, MDY",
}


class Connection:
    """One client, from hello to goodbye."""

    def __init__(self, sock, database):
        self.sock = sock
        self.stream = sock.makefile("rb")
        self.database = database
        self.waiting = bytearray()     # bytes not sent yet

    def send(self, data):
        self.waiting += data
        if len(self.waiting) > 65536:
            self.flush()

    def flush(self):
        self.sock.sendall(self.waiting)
        self.waiting.clear()

    def run(self):
        with self.sock, self.stream:
            try:
                self.talk()
            except (Disconnected, OSError):
                pass                   # the client has gone

    def talk(self):
        try:
            if self.greet():
                self.answer_queries()
        except DatabaseError as problem:
            self.send(wire.error(problem, "FATAL"))
            self.flush()

    def greet(self):
        """Agree on how to talk. False if the client wants no answers."""
        version, options = wire.read_startup(self.stream)
        while version in (wire.SSL_REQUEST, wire.GSS_REQUEST):
            self.sock.sendall(b"N")    # no encryption here
            version, options = wire.read_startup(self.stream)
        if version == wire.CANCEL_REQUEST:
            return False
        major, minor = version >> 16, version & 0xFFFF
        if major != 3:
            raise DatabaseError(
                "0A000", f"unsupported protocol version {major}.{minor}")
        extras = [name for name in options if name.startswith("_pq_.")]
        if minor > 0 or extras:
            self.send(wire.oldest_version(extras))
        self.send(wire.welcome())
        for name, value in SETTINGS.items():
            self.send(wire.setting(name, value))
        return True
```

Why collect bytes in `waiting` and not send them at once? A result with a thousand rows would turn into a thousand tiny deliveries. It is much faster to send them together.

`psql` asks for encryption twice, because there are two kinds: SSL and GSSAPI. Say `N` to each. Encryption matters a lot when bytes leave your computer. This server only listens to your own machine, so they never do.

The version number holds two numbers in one. The upper half is 3 and the lower half is 0. Newer clients may ask for 3.2. Then the server answers "I only speak 3.0", and the client decides whether that is good enough:

```python add wire.py
def oldest_version(extras):
    """We speak 3.0 only, and we know none of these extras."""
    body = struct.pack("!ii", 3 << 16, len(extras))
    return message(b"v", body + b"".join(text(name) for name in extras))
```

## Step 7: the question loop

Now the heart of the server. Say "ready", wait for a message, answer it, and start over.

```python inside server.py Connection
    def answer_queries(self):
        while True:
            self.send(wire.ready())
            self.flush()
            kind, body = wire.read_message(self.stream)
            if kind == b"X":           # goodbye
                return
            if kind == b"Q":
                self.query(body)
            elif kind in b"PBDECH":
                self.refuse()
            elif kind != b"S":
                raise DatabaseError("08P01", "unknown message type")

    def query(self, body):
        try:
            answered = False
            for result in self.database.run(self.decode(body)):
                self.send_result(result)
                answered = True
            if not answered:
                self.send(wire.empty_query())
        except DatabaseError as problem:
            self.send(wire.error(problem))
        except Exception:              # a mistake in our own code
            traceback.print_exc()
            problem = DatabaseError("XX000", "internal error")
            self.send(wire.error(problem))

    def decode(self, body):
        try:
            return body.partition(b"\0")[0].decode()
        except UnicodeDecodeError:
            raise DatabaseError("22021", "this is not valid UTF-8") from None

    def send_result(self, result):
        if result.columns:
            self.send(wire.row_description(result.columns))
            for row in result.rows:
                self.send(wire.data_row(
                    [None if v is None else str(v) for v in row]))
        self.send(wire.complete(result.tag))
```

An error does not end the connection. The server reports it, says "ready" again, and the client may ask something else. Even a mistake in your own code costs only one query. The details go to your terminal, where you can read them, and the client sees "internal error".

There is a second way to send queries, in several small messages. Many programs use it, and this guide leaves it out. A polite server still has to say so, and then it must skip the rest of what the client sent. The letter `S` marks the end of that.

```python inside server.py Connection
    def refuse(self):
        """Queries in several parts. We say no and skip to the end."""
        problem = DatabaseError(
            "0A000", "this server only supports simple queries")
        self.send(wire.error(problem))
        self.flush()
        while wire.read_message(self.stream)[0] != b"S":
            pass
```

## Step 8: many clients

While `read` waits for one client, that part of the program can do nothing else. Suppose Ana opens `psql` and goes to lunch. Should Bo have to wait until Ana is back?

[Figure: Ana goes to lunch](https://jeyavardhan-l.github.io/Make-your-own-Database/wire.html#lunch) First let one thread serve everybody and see who gets stuck. Then give each client a thread of its own.

A *thread* is a second worker inside the same program. The main thread only opens the door. It hands every new client to a fresh thread and goes back to the door.

```python add server.py
def serve(database, port):
    """Open the door, and give each client a thread."""
    with socket.create_server(("127.0.0.1", port)) as door:
        door.settimeout(0.5)           # so that Ctrl+C gets a turn
        print(f"Ready on port {port}", flush=True)
        while True:
            try:
                sock, _ = door.accept()
            except TimeoutError:
                continue
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            connection = Connection(sock, database)
            threading.Thread(target=connection.run, daemon=True).start()
```

`127.0.0.1` is the address of your own computer. Nobody else on the network can reach the server. Keep it that way: it has no passwords until chapter 16.

`TCP_NODELAY` tells the system to send small messages at once. Otherwise it may hold them back for a moment, hoping for more. `daemon=True` means that a thread does not keep the program alive when you stop it.

Last, replace everything in `main.py`:

```python new main.py
"""Starts the database: python main.py --port 5433"""
import argparse

from database import Database
from server import serve


def add_options(parser):
    parser.add_argument("--port", type=int, default=5433)
    parser.add_argument("--dir", default="data",
                        help="the folder that holds the data")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_options(parser)
    options = parser.parse_args()
    try:
        serve(Database(), options.port)
    except KeyboardInterrupt:
        pass
```

PostgreSQL uses port 5432. Yours uses 5433, so both can run on the same computer.

## See it work

Start your server in one terminal, from the course folder:

```
python workspace/main.py
```

It prints `Ready on port 5433` and waits. Open a second terminal and start `psql`:

```
psql -h 127.0.0.1 -p 5433 -U nightowl
```

Then ask:

```
nightowl=> SELECT 1;
 ?column? 
----------
        1
(1 row)

nightowl=> SELECT tickets;
ERROR:  I only understand SELECT and a number so far
```

That is PostgreSQL's own client, and it believes it is talking to PostgreSQL. Leave with `\q`.

If you do not have `psql`, use the small client that comes with the course. It speaks the same protocol:

```
python talk.py
```

Now let the checker try the difficult cases, such as messages that arrive one byte at a time:

```
python check.py 1
```

It ends with `All passed.`

## Common traps

> **Off by four.** The length counts itself but not the letter. If `psql` hangs after connecting, look at `len(body) + 4` in `message` first. A length that is too big makes `psql` wait for bytes that never come.

> **Forgetting "ready".** After every answer, including an error, the client waits for `Z`. Without it `psql` shows no prompt and seems frozen. Here one line at the top of the loop takes care of it.

> **Reading from the socket directly.** `sock.recv(5)` may return two bytes, and that is no error. It works on your desk and fails on a busy network. `stream.read(5)` waits for all five.

## How PostgreSQL does it

- **A process for each client.** PostgreSQL starts a separate process where you start a thread. Processes share less memory than threads do, so a mistake in one is less likely to spoil the work of another. The price is more memory for each connection, so busy sites put a program in between that shares a few connections among many clients.
- **Encryption and passwords.** PostgreSQL can answer the first question with `S` and go on encrypted. Yours always says `N`.
- **Two ways to ask.** The way you left out is called the *extended query protocol*. It sends the text of a query and its values apart from each other. Most database libraries can use it, and some always do. Those cannot talk to your server.
- **Stopping a query.** PostgreSQL gives each client a secret number, and Ctrl+C in `psql` sends it back over a second connection. Your server closes such a connection and does nothing.
- **The version.** Your server says it is version 14.0, because `psql` asks and expects a number. It is not a claim that it can do what version 14 can. `psql` commands that start with `\d` do not work, since they ask about system tables you do not have.

## Say it out loud

**In:** A client sends one query. Why might the server need several reads to get it, and how does it know when it has everything?

**Out:** TCP delivers a stream of bytes, and it has no idea where one message ends. A query can arrive in pieces, or together with the next one. So the protocol puts the length of each message in front of it. The server reads the letter and the length first, and then goes on reading until it has exactly that many bytes.

## Test yourself

<details><summary>The query is `SELECT 1;`. Which number is in the length field?</summary>

14. The text has 9 bytes, the zero byte at the end makes it 10, and the length field counts its own 4. The letter `Q` is not counted.
</details>

<details><summary>How does the client tell an empty text from NULL?</summary>

By the length in the data row. An empty text has length 0. NULL has length -1.
</details>

<details><summary>The query fails. Which two messages does the server send?</summary>

`E` with the error, and then `Z` to say that it is ready for the next query. The connection stays open.
</details>

<details><summary>Why does each client get its own thread?</summary>

Reading waits until bytes arrive. With a single thread, one quiet client would keep all the others waiting.
</details>
