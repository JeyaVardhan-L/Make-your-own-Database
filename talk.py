"""A small client, for when you do not have psql.

    python talk.py                     connects to port 5433
    python talk.py --port 5432 --user postgres
    python talk.py -c "SELECT 1"       asks one thing and leaves

End a query with ; and leave with \\q or Ctrl+C.
"""
import argparse
import base64
import getpass
import hashlib
import hmac
import os
import secrets
import socket
import struct
import sys

NUMBERS = {20, 21, 23, 26, 28, 700, 701, 1700, 5069}     # types that line up on the right


class ServerError(Exception):
    def __init__(self, fields):
        super().__init__(fields.get("M", ""))
        self.code, self.severity = fields.get("C"), fields.get("S")


class Answer:
    """What one statement gave back."""

    def __init__(self, names=(), types=()):
        self.names, self.types, self.rows, self.tag = list(names), list(types), [], None

    def __repr__(self):
        return f"<{self.tag}: {self.rows}>"


class Client:
    """Speaks the same protocol as psql, simple queries only."""

    def __init__(self, port=5433, user="nightowl", database=None, host="127.0.0.1", timeout=None,
                 greet=True, password=None):
        self.sock = socket.create_connection((host, port), timeout=timeout or 10)
        self.sock.settimeout(timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.stream = self.sock.makefile("rb")
        self.settings, self.state = {}, None
        self.password = password       # or a function that asks for it
        if greet:
            self.start(user=user, database=database or user)

    # messages

    def send(self, kind, body=b""):
        self.sock.sendall(kind + struct.pack("!i", len(body) + 4) + body)

    def exactly(self, count):
        data = self.stream.read(count)
        if len(data) < count:
            raise ConnectionError("the server closed the connection")
        return data

    def read(self):
        kind = self.exactly(1)
        size, = struct.unpack("!i", self.exactly(4))
        return kind, self.exactly(size - 4)

    # conversations

    def start(self, version=3 << 16, **options):
        words = "".join(f"{name}\0{value}\0" for name, value in options.items())
        self.send(b"", struct.pack("!i", version) + words.encode() + b"\0")
        for _ in self.until_ready():
            pass

    def log_in(self):
        """Prove that we know the password, and let the server prove it, too (SCRAM-SHA-256)."""
        password = self.password() if callable(self.password) else self.password
        if password is None:
            raise ServerError({"S": "FATAL", "C": "28P01", "M": "the server wants a password"})
        mine = "n=,r=" + secrets.token_urlsafe(18)
        hello = ("n,," + mine).encode()
        self.send(b"p", b"SCRAM-SHA-256\0" + struct.pack("!i", len(hello)) + hello)
        kind, body = self.read()
        if kind != b"R":
            raise ServerError({"S": "FATAL", "C": "08P01", "M": "this login went wrong"})
        theirs = body[4:].decode()
        nonce, salt, rounds = (part[2:] for part in theirs.split(","))
        salted = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(rounds))
        client, server = (hmac.digest(salted, key, "sha256") for key in (b"Client Key", b"Server Key"))
        end = f"c=biws,r={nonce}"
        everything = f"{mine},{theirs},{end}".encode()
        mask = hmac.digest(hashlib.sha256(client).digest(), everything, "sha256")
        proof = base64.b64encode(bytes(a ^ b for a, b in zip(client, mask))).decode()
        self.proof = base64.b64encode(hmac.digest(server, everything, "sha256")).decode()
        self.send(b"p", f"{end},p={proof}".encode())

    def until_ready(self):
        """Yields the messages up to "ready", then raises the error, if there was one."""
        problem = None
        while True:
            kind, body = self.read()
            if kind == b"E":
                problem = ServerError({part[:1].decode(): part[1:].decode()
                                       for part in body.split(b"\0") if part})
                if problem.severity == "FATAL":
                    raise problem
            elif kind == b"R" and body[:4] == b"\0\0\0\n":
                self.log_in()
            elif kind == b"S":
                name, value, _ = body.decode().split("\0")
                self.settings[name] = value
            elif kind == b"R" and body[:4] == b"\0\0\0\x0c" and body[4:].decode() != "v=" + self.proof:
                raise ConnectionError("this server does not know the password either. Do not trust it")
            elif kind == b"Z":
                self.state = body.decode()
                if problem:
                    raise problem
                return
            yield kind, body

    def ask(self, sql):
        """Send a query and return an Answer for each statement."""
        self.send(b"Q", sql.encode() + b"\0")
        return self.answers()

    def answers(self):
        done, answer = [], None
        for kind, body in self.until_ready():
            if kind == b"T":
                answer = Answer(*read_columns(body))
            elif kind == b"D":
                answer.rows.append(read_row(body))
            elif kind == b"C":
                answer = answer or Answer()
                answer.tag = body[:-1].decode()
                done.append(answer)
                answer = None
        return done

    def rows(self, sql):
        """The rows of a single query."""
        return self.ask(sql)[-1].rows

    def close(self):
        self.stream.close()
        self.sock.close()


def read_columns(body):
    names, types, at = [], [], 2
    for _ in range(struct.unpack("!h", body[:2])[0]):
        end = body.index(0, at)
        names.append(body[at:end].decode())
        types.append(struct.unpack("!ihihih", body[end + 1:end + 19])[2])
        at = end + 19
    return names, types


def read_row(body):
    row, at = [], 2
    for _ in range(struct.unpack("!h", body[:2])[0]):
        size, = struct.unpack("!i", body[at:at + 4])
        at += 4
        row.append(None if size < 0 else body[at:at + size].decode())
        at += max(size, 0)
    return row


def show(answer):
    """The answer as a table, in the style of psql."""
    if not answer.names:
        return answer.tag
    rows = [["" if v is None else v for v in row] for row in answer.rows]
    widths = [max([len(name)] + [len(row[i]) for row in rows]) for i, name in enumerate(answer.names)]
    right = [t in NUMBERS for t in answer.types]
    lines = [" | ".join(" " * ((w - len(n)) // 2) + n.ljust(w - (w - len(n)) // 2) for n, w in zip(answer.names, widths)),
             "-+-".join("-" * w for w in widths)]
    lines += [" | ".join(v.rjust(w) if r else v.ljust(w) for v, w, r in zip(row, widths, right)) for row in rows]
    lines = [lines[0], *lines[1:]]
    count = f"({len(rows)} row{'' if len(rows) == 1 else 's'})"
    return "\n".join((" " + line).rstrip() if i != 1 else f"-{line}-" for i, line in enumerate(lines)) + f"\n{count}\n"


def source(line):
    """The line itself, or what the file contains if the line is \\i file."""
    if not line.strip().startswith("\\i "):
        return line
    with open(line.strip()[3:].strip(), encoding="utf-8") as file:
        return file.read()


def run(client, sql):
    try:
        for answer in client.ask(sql):
            print(show(answer))
        return True
    except ServerError as problem:
        print(f"{problem.severity}:  {problem}")
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=5433)
    parser.add_argument("--user", default="nightowl")
    parser.add_argument("--database")
    parser.add_argument("-c", "--command", help="ask this and leave")
    options = parser.parse_args()
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8" if not stream.isatty() else None, errors="replace")
    try:
        ask = os.environ.get("PGPASSWORD") or (lambda: getpass.getpass(f"Password for user {options.user}: "))
        client = Client(options.port, options.user, options.database, password=ask)
    except ServerError as problem:
        raise SystemExit(f"{problem.severity}:  {problem}")
    except OSError:
        raise SystemExit(f"No server is listening on port {options.port}. Start yours first.")
    if options.command:
        raise SystemExit(0 if run(client, options.command) else 1)
    query = ""
    try:
        while True:
            line = input(f"{options.user}-> " if query.strip() else f"{options.user}=> ")
            if line.strip() in ("\\q", "exit", "quit") and not query.strip():
                break
            if line.startswith("\\i ") and not query.strip():
                try:
                    run(client, source(line))
                except OSError as problem:
                    print(problem)
                continue
            query += line + "\n"
            if line.rstrip().endswith(";"):
                run(client, query)
                query = ""
    except (KeyboardInterrupt, EOFError):
        print()
    except ConnectionError:
        raise SystemExit("The server closed the connection.")


if __name__ == "__main__":
    main()
