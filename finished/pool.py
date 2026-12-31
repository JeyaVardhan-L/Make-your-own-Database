"""The buffer pool: a fixed number of pages, kept in memory."""
import os
from collections import deque
from contextlib import contextmanager

from errors import DatabaseError
from pages import Page, PageFile
import traceback

from log import Log, changes, describe
from pages import SIZE


class Frame:
    """One page in memory, and what we know about it."""

    def __init__(self, file, number, page):
        self.file, self.number, self.page = file, number, page
        self.dirty = False         # changed since it was read
        self.pins = 0              # how many are working on it
        self.recent = True         # used since the hand came by


class Pool:
    def __init__(self, folder, size=1024):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.size = folder, size
        self.files = {}            # name -> File
        self.frames = {}           # (name, page number) -> Frame
        self.clock = deque()       # the same keys, in a circle
        self.hits = self.misses = 0
        self.changed = {}          # not in the log yet: frame, old bytes
        self.depth = 0             # how many steps we are inside of
        self.log = Log(folder)
        self.recover()

    def fetch(self, file, number):
        """The frame with this page. Reads the page if it is not here."""
        frame = self.frames.get((file.name, number))
        if frame:
            self.hits += 1
            frame.recent = True
            return frame
        self.misses += 1
        return self.put(file, number, file.disk.load(number))

    def put(self, file, number, page):
        self.make_room()
        frame = Frame(file, number, page)
        self.frames[file.name, number] = frame
        self.clock.append((file.name, number))
        return frame

    def make_room(self):
        """Let one page go, if the pool is full."""
        for _ in range(2 * len(self.clock) + 1):
            if len(self.frames) < self.size:
                return
            key = self.clock.popleft()
            frame = self.frames[key]
            if frame.pins or frame.recent:
                frame.recent = False       # a second chance
                self.clock.append(key)
            else:
                self.write_back(frame)
                del self.frames[key]
        raise DatabaseError("53000", "every page in the pool is in use")

    def write_back(self, frame):
        if frame.dirty:
            if frame.page.version >= self.log.flushed:
                self.log.flush()       # rule 1: the log goes first
            frame.file.disk.save(frame.number, frame.page)
            frame.dirty = False

    def flush(self):
        """Write every changed page to its file."""
        self.write_record()
        for frame in list(self.frames.values()):
            self.write_back(frame)

    def open(self, name):
        if name not in self.files:
            self.files[name] = File(self, name)
        return self.files[name]

    def close(self):
        """Save everything and let go of the files."""
        self.checkpoint()
        for file in self.files.values():
            file.disk.close()
        self.log.file.close()
        self.files.clear()
        self.frames.clear()
        self.clock.clear()

    def drop(self, name):
        """Forget a file and delete it."""
        self.save()
        for key in [key for key in self.frames if key[0] == name]:
            del self.frames[key]
        self.clock = deque(key for key in self.clock if key[0] != name)
        self.files.pop(name).disk.close()
        os.remove(os.path.join(self.folder, name))

    @contextmanager
    def step(self):
        """These changes reach the log together or not at all."""
        self.depth += 1
        try:
            yield
        except DatabaseError:      # found before anything was changed
            raise
        except BaseException:      # half a step: memory is wrong now
            traceback.print_exc()
            os._exit(1)            # and the log is right
        finally:
            self.depth -= 1
            if self.depth == 0 and len(self.changed) > self.size // 4:
                self.write_record()

    def write_record(self):
        """Put everything that changed since the last record into one."""
        if not self.changed:
            return
        parts = []
        for (name, n), (frame, before) in self.changed.items():
            frame.page.version = self.log.end
            frame.pins -= 1
            parts.append(describe(name, n, before, frame.page.data))
        self.changed.clear()
        self.log.append(b"".join(parts))
        if self.log.end - self.log.start > max(2 * self.size, 64) * SIZE:
            self.checkpoint()

    def save(self):
        """After this, nothing that was changed so far can get lost."""
        self.write_record()
        self.log.flush()

    def recover(self):
        """Do everything again that the log says."""
        count = 0
        for count, body in enumerate(self.log.records(), 1):
            for name, n, at, data in changes(body):
                file = self.open(name)
                file.count = max(file.count, n + 1)
                frame = self.fetch(file, n)
                frame.page.data[at:at + len(data)] = data
                frame.dirty = True
        if count:
            print(f"Repeated {count} records from the log", flush=True)
        self.checkpoint()

    def checkpoint(self):
        """Bring all files up to date. Then the log can begin anew."""
        self.flush()
        for file in self.files.values():
            file.disk.sync()
        self.log.restart()


class File:
    """Pages of one file, seen through the pool."""

    def __init__(self, pool, name):
        self.pool, self.name = pool, name
        self.disk = PageFile(os.path.join(pool.folder, name))
        self.count = self.disk.count

    def read(self, n):
        """A page to look at now. Do not change it and do not keep it."""
        return self.pool.fetch(self, n).page

    @contextmanager
    def change(self, n):
        pool, frame = self.pool, self.pool.fetch(self, n)
        if (self.name, n) not in pool.changed:
            pool.changed[self.name, n] = frame, bytes(frame.page.data)
            frame.pins += 1
        frame.dirty = True
        with pool.step():
            yield frame.page

    def add(self):
        n, self.count = self.count, self.count + 1
        self.pool.put(self, n, Page())
        with self.change(n):
            pass                   # so that the log knows about it
        return n
