"""The two ways in which things go wrong."""


class DatabaseError(Exception):
    """Something to tell the client. The code is one that PostgreSQL uses."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Disconnected(Exception):
    """The client has gone. There is nobody left to tell."""
