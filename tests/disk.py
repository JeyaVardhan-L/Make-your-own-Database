"""A disk that can lose its power.

While a `Disk` is open, it watches everything that is written to one folder.
At random moments it builds a second folder with what a real disk might hold
if the power had failed right then: everything up to the last fsync of each
file, and only some pieces of what was written after it.
"""
import builtins
import os
import shutil
import threading
from pathlib import Path
from unittest import mock

SECTOR = 512                       # what a disk writes in one piece


class Watched:
    """An open file. Writes are passed on, and the disk takes a note."""

    def __init__(self, disk, path, file):
        self.disk, self.path, self.file = disk, path, file

    def write(self, data):
        with self.disk.lock:
            at = self.file.tell()
            done = self.file.write(data)
            self.disk.late[self.path].append((at, bytes(data)))
            self.disk.tick()
        return done

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __getattr__(self, name):
        return getattr(self.file, name)


class Disk:
    def __init__(self, folder, rng, note=lambda: None):
        self.folder, self.rng, self.note = os.path.abspath(folder), rng, note
        self.wanted = self.seen = 0
        self.safe, self.late, self.gone = {}, {}, {}
        self.files = []
        self.lock = threading.RLock()                  # several threads may write
        self.photos = []           # pairs: a folder, and what note() said

    def __enter__(self):
        self.open, self.remove = builtins.open, os.remove
        self.patches = [mock.patch("builtins.open", self.opened), mock.patch("os.fsync", self.synced),
                        mock.patch("os.remove", self.removed)]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *_):
        for patch in self.patches:
            patch.stop()

    def opened(self, path, mode="r", *args, **kwargs):
        name = os.path.abspath(path) if isinstance(path, (str, os.PathLike)) else ""
        file = self.open(path, mode, *args, **kwargs)
        if os.path.dirname(name) != self.folder or "b" not in mode or mode == "rb":
            return file
        if "w" in mode or "x" in mode or name not in self.safe:
            with self.open(name, "rb") as old:
                self.safe[name] = bytearray(old.read())
            self.late[name] = []
        file = Watched(self, name, file)
        self.files.append(file)
        return file

    def synced(self, number):
        with self.lock:
            for file in self.files:
                if not file.closed and file.fileno() == number:
                    self.settle(self.safe[file.path], self.late[file.path])
                    self.late[file.path] = []
            self.tick()

    def removed(self, path):
        name = os.path.abspath(path)
        with self.lock:
            self.remove(path)
            self.gone[name] = self.safe.pop(name, None)
            self.late.pop(name, None)

    @staticmethod
    def settle(data, writes):
        for at, piece in writes:
            if len(data) < at + len(piece):
                data.extend(bytes(at + len(piece) - len(data)))
            data[at:at + len(piece)] = piece

    def tick(self):
        """Keep `wanted` photos, any moment being as likely as any other."""
        self.seen += self.wanted > 0
        if self.wanted and self.rng.random() < self.wanted / self.seen:
            self.photo()

    def photo(self):
        """What would be left if the power failed now?"""
        full = len(self.photos) == self.wanted
        target = self.photos.pop(self.rng.randrange(self.wanted))[0] if full else Path(f"{self.folder}-{len(self.photos)}")
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        luck = self.rng.choice([0, 0.5, 0.9, 1])
        for name in os.listdir(self.folder):
            path = os.path.join(self.folder, name)
            if path not in self.safe:
                shutil.copy(path, target / name)
                continue
            data, pieces = bytearray(self.safe[path]), []
            for at, piece in self.late[path]:
                pieces += [(at + i, piece[i:i + SECTOR]) for i in range(0, len(piece), SECTOR)
                           if self.rng.random() < luck]
            self.settle(data, pieces)
            with self.open(target / name, "wb") as file:
                file.write(data)
        for path, data in self.gone.items():
            back = target / os.path.basename(path)
            if data is not None and not back.exists() and self.rng.random() < 0.3:
                with self.open(back, "wb") as file:      # the deletion had not arrived
                    file.write(data)
        self.photos.append((target, self.note()))
