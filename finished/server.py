"""The server: looks after connections and leaves queries to the database."""
import socket
import threading
import traceback

import wire
from errors import DatabaseError, Disconnected
from values import to_text
from users import Login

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
        self.database = database.session()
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
            finally:
                self.database.leave()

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
        name = options.get("user", "")
        known = bool(self.database.catalog.users)
        if known:
            self.check_password(name)
        self.database.login(name, known)
        self.send(wire.welcome())
        for name, value in SETTINGS.items():
            self.send(wire.setting(name, value))
        return True

    def answer_queries(self):
        while True:
            self.send(wire.ready(self.database.state()))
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
            types = [type_ for _, type_ in result.columns]
            for row in result.rows:
                self.send(wire.data_row(
                    [None if value is None else to_text(type_, value)
                     for type_, value in zip(types, row)]))
        self.send(wire.complete(result.tag))

    def refuse(self):
        """Queries in several parts. We say no and skip to the end."""
        problem = DatabaseError(
            "0A000", "this server only supports simple queries")
        self.send(wire.error(problem))
        self.flush()
        while wire.read_message(self.stream)[0] != b"S":
            pass

    def check_password(self, name):
        user = self.database.catalog.users.get(name)
        login = Login(name, user)
        self.send(wire.login_step(10, "SCRAM-SHA-256\0\0"))
        self.flush()
        method, _, rest = wire.read_password(self.stream).partition(b"\0")
        if method != b"SCRAM-SHA-256":
            raise DatabaseError("08P01", "this server only knows "
                                "SCRAM-SHA-256")
        try:                       # skip 4 bytes with the length
            self.send(wire.login_step(11, login.first(rest[4:].decode())))
            self.flush()
            answer = wire.read_password(self.stream).decode()
            self.send(wire.login_step(12, login.final(answer)))
        except (ValueError, KeyError):
            raise DatabaseError("08P01", "malformed SCRAM message") from None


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
