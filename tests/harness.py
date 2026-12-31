"""Starts the database under test and talks to it over a real connection.

Nothing here imports the database, so any program in any language that accepts
the same options can be checked.
"""
import importlib
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from talk import Client, ServerError

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def server_command():
    command = shlex.split(os.environ.get("DATABASE_SERVER", "python workspace/main.py"),
                          posix=os.name != "nt")
    if command[0] == "python":         # some systems only have python3
        command[0] = sys.executable
    command[0] = shutil.which(command[0]) or command[0]
    return command


class Program:
    """One running server."""

    def __init__(self, folder, *options, port=None):
        self.port = port or free_port()
        self.printed = ""
        self.output = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [*server_command(), "--port", str(self.port), "--dir", str(folder), *map(str, options)],
            cwd=ROOT, stdout=self.output, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        deadline = time.monotonic() + 20
        while True:
            try:
                # Windows takes long to report a closed port, so do not wait for it.
                socket.create_connection(("127.0.0.1", self.port), timeout=0.1).close()
                return
            except OSError:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    self.kill()
                    raise AssertionError(
                        f"Nothing is listening on port {self.port}. The server printed:\n"
                        + self.printed) from None
                time.sleep(0.03)

    def stop(self):
        """A polite stop: the server may finish its work."""
        self.process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            raise AssertionError("the server did not stop when it was asked to") from None
        finally:
            self.kill()

    def kill(self):
        """A hard stop, like a crash."""
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        if not self.output.closed:
            self.output.seek(0)
            self.printed = self.output.read().decode(errors="replace")[-3000:] or "(nothing)"
            self.output.close()


class Lesson(unittest.TestCase):
    options = ()

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="nightowl-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.server = self.start(*self.options)

    def start(self, *options, folder=None, port=None):
        program = Program(folder or self.folder, *options, port=port)
        self.addCleanup(program.kill)
        return program

    def stop_nicely(self, server=None):
        (server or self.server).stop()

    def client(self, server=None, **options):
        options = {"timeout": 10} | options
        c = Client((server or self.server).port, **options)
        self.addCleanup(c.close)
        return c

    def fails(self, code, client, sql):
        """The query must give this error code, and the connection must stay usable."""
        with self.assertRaises(ServerError) as caught:
            client.ask(sql)
        self.assertEqual(caught.exception.code, code, f"{sql!r} said: {caught.exception}")
        return str(caught.exception)

    def eventually(self, check, seconds=5):
        deadline = time.monotonic() + seconds
        while not (result := check()):
            if time.monotonic() > deadline:
                self.fail("this did not happen in time")
            time.sleep(0.03)
        return result


class Parts(unittest.TestCase):
    """For chapters that are not visible through SQL yet: loads the reader's own modules."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="nightowl-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        main = next((Path(p) for p in server_command() if p.endswith("main.py")), None)
        if main is None:
            self.skipTest("this chapter's parts can only be checked in Python")
        folder = str((ROOT / main).resolve().parent)
        if folder not in sys.path:
            sys.path.insert(0, folder)

    def load(self, name):
        return importlib.import_module(name)
