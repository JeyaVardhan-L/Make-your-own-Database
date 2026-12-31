"""Users: who they are, and what they may do."""
import base64
import hashlib
import hmac
import secrets

from errors import DatabaseError

ROUNDS = 4096                      # how much work one guess is
NOBODY = secrets.token_bytes(32)   # new at every start


def mix(key, message):
    return hmac.digest(key, message, "sha256")


def make_secret(password):
    """What the server writes down in place of the password."""
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    client = hashlib.sha256(mix(salted, b"Client Key")).digest()
    return {"salt": salt.hex(), "client": client.hex(),
            "server": mix(salted, b"Server Key").hex()}


def false_secret(name):
    """For a name that does not exist. It fits no password."""
    mixed = mix(NOBODY, name.encode()).hex()
    return {"salt": mixed[:32], "client": mixed, "server": mixed}


class Login:
    """The server's side of SCRAM-SHA-256."""

    def __init__(self, name, secret):
        self.name = name
        self.known = secret is not None
        self.secret = secret or false_secret(name)

    def first(self, message):
        """The client has sent its random text. Send ours."""
        self.header, _, self.asked = message.partition(",,")
        nonce = self.fields(self.asked)["r"] + secrets.token_urlsafe(18)
        salt = base64.b64encode(bytes.fromhex(self.secret["salt"])).decode()
        self.nonce = nonce
        self.answer = f"r={nonce},s={salt},i={ROUNDS}"
        return self.answer

    def final(self, message):
        """The client has sent its proof. Check it, and send ours."""
        start, _, proof = message.rpartition(",p=")
        fields = self.fields(start)
        everything = f"{self.asked},{self.answer},{start}".encode()
        stored = bytes.fromhex(self.secret["client"])
        mask = mix(stored, everything)
        proof = base64.b64decode(proof)
        key = bytes(a ^ b for a, b in zip(proof, mask))
        header = base64.b64encode(f"{self.header},,".encode()).decode()
        fine = hmac.compare_digest(hashlib.sha256(key).digest(), stored)
        if not (fine and self.known and len(proof) == 32
                and fields["r"] == self.nonce and fields["c"] == header):
            raise DatabaseError("28P01", "password authentication failed for "
                                f'user "{self.name}"')
        server = mix(bytes.fromhex(self.secret["server"]), everything)
        return "v=" + base64.b64encode(server).decode()

    def fields(self, message):
        """'a=1,b=2' as a dictionary."""
        try:
            return dict(part.split("=", 1) for part in message.split(","))
        except ValueError:
            raise DatabaseError("08P01", "malformed SCRAM message") from None


def needs(statement):
    """Pairs of a right and a table that a statement needs."""
    kind = type(statement).__name__.lower()
    if kind == "select":
        for source in statement.tables:
            if source.args is None:
                yield "select", source.table
                if statement.lock:
                    yield "update", source.table
    elif kind == "explain":
        yield from needs(statement.query)
    elif kind == "insert":
        yield "insert", statement.table
        if statement.query:
            yield from needs(statement.query)
    elif kind in ("update", "delete"):
        yield kind, statement.source.table
        yield "select", statement.source.table
    elif kind not in ("begin", "commit", "rollback", "set"):
        yield "own", kind
