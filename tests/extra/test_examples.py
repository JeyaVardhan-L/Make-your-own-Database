"""Runs every session that is printed in a lesson and compares what comes back.

A session is a block of code whose first line starts with a prompt such as
nightowl=> . The name before the => says who is asking, so one chapter can
show two people working at the same time.

    python -m unittest tests.extra.test_examples
    python -m unittest tests.extra.test_examples.Examples.test_04
"""
import re
import sys
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

from course import LESSONS, files_after
from talk import Client, ServerError, show, source
from tests import harness

PROMPT = re.compile(r"^(\w+)(=|-|\()[*!]?(>|#) ?(.*)$")


def sessions(path):
    """Yields (who, sql, printed) for every statement in a lesson."""
    text = path.read_text(encoding="utf-8")
    for block in re.findall(r"^```\n(\w+=>.*?)^```", text, re.S | re.M):
        who = sql = None
        printed = []
        for line in block.splitlines():
            match = PROMPT.match(line)
            if match and match[2] == "=":
                if sql:
                    yield who, sql, printed
                who, sql, printed = match[1], match[4], []
            elif match and match[1] == who:
                sql += "\n" + match[4]
            else:
                printed.append(line.rstrip())
        yield who, sql, printed


def options(path):
    """What the lesson adds to the command that starts the server."""
    found = re.search(r"[Ss]tart (?:the|your) server with `python workspace/main\.py (.*?)`", path.read_text(encoding="utf-8"))
    return found[1].split() if found else []


def tidy(lines):
    """Leaves out what differs from run to run: times, and how wide they make a plan."""
    lines = [re.sub(r"\d+\.\d ms", "? ms", line).rstrip() for line in lines if line.strip()]
    if lines and lines[0].strip() == "QUERY PLAN":
        lines[:2] = []
    return lines


class Examples(unittest.TestCase):
    maxDiff = None

    def follow(self, number):
        with tempfile.TemporaryDirectory(prefix="nightowl-", ignore_cleanup_errors=True) as folder:
            code = Path(folder) / "code"
            code.mkdir()
            for name, text in files_after(number).items():
                (code / name).write_text(text, encoding="utf-8")
            with unittest.mock.patch.dict("os.environ", DATABASE_SERVER=f"{'python'} {(code / 'main.py').as_posix()}"):
                server = harness.Program(Path(folder) / "data", *options(LESSONS[number - 1]))
            clients, waiting, passwords = {}, {}, {}
            try:
                for who, sql, printed in sessions(LESSONS[number - 1]):
                    if who not in clients:
                        clients[who] = Client(server.port, user=who, password=passwords.get(who), timeout=60)
                    passwords |= re.findall(r"CREATE USER (\w+) PASSWORD '(.*?)'", sql)
                    # An answer that is printed under a later statement was still waiting.
                    got = []
                    worker = threading.Thread(target=self.ask, args=(clients[who], sql, got))
                    for other, (thread, out, wanted) in list(waiting.items()):
                        if other == who:
                            thread.join(20)
                            self.assertEqual(tidy(out), tidy(wanted), f"{other}, after waiting")
                            del waiting[other]
                    worker.start()
                    if printed and printed[0].startswith("(waits"):
                        worker.join(0.4)
                        self.assertTrue(worker.is_alive(), f"should wait: {sql}\n{got}")
                        waiting[who] = worker, got, printed[1:]
                        continue
                    worker.join(60)
                    self.assertEqual(tidy(got), tidy(printed), sql)
                for other, (thread, out, wanted) in waiting.items():
                    thread.join(20)
                    self.assertEqual(tidy(out), tidy(wanted), f"{other}, after waiting")
            finally:
                for client in clients.values():
                    client.close()
                server.kill()

    @staticmethod
    def ask(client, sql, out):
        try:
            for answer in client.ask(source(sql)):
                out += show(answer).splitlines()
        except ServerError as problem:
            out.append(f"{problem.severity}:  {problem}")


class Reference(harness.Lesson):
    def setUp(self):
        change = unittest.mock.patch.dict("os.environ", DATABASE_SERVER="python finished/main.py")
        change.start()
        self.addCleanup(change.stop)
        super().setUp()

    def test_every_statement_of_the_reference(self):
        text = (harness.ROOT / "guide" / "reference.md").read_text(encoding="utf-8")
        client = self.client(timeout=60)
        for block in re.findall(r"^```sql\n(.*?)^```", text, re.S | re.M):
            for sql in block.strip().split(";\n"):
                with self.subTest(sql):
                    self.assertTrue(client.ask(sql))


for number, path in enumerate(LESSONS, 1):
    if any(True for _ in sessions(path)):
        setattr(Examples, f"test_{number:02}", lambda self, n=number: self.follow(n))
