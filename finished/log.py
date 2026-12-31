"""The log: every change is written here before it reaches its file."""
import os
import struct
import traceback
import zlib

from pages import SIZE

HEAD = struct.Struct("!II")        # length of a record, and its checksum


def force(file):
    """Come back when the disk has everything."""
    file.flush()
    os.fsync(file.fileno())


def force_folder(folder):
    """The same for the names of new files. Windows has no such call."""
    if os.name == "posix":
        handle = os.open(folder, os.O_RDONLY)
        os.fsync(handle)
        os.close(handle)


class Log:
    """Positions count all bytes that were ever written to the log."""

    def __init__(self, folder):
        self.folder, self.file = folder, None
        names = sorted(name for name in os.listdir(folder)
                       if name.endswith(".log"))
        self.start = int(names[-1][:-4]) if names else 1
        self.end = self.flushed = self.start
        self.busy = False          # somebody waits for the disk

    def path(self):
        return os.path.join(self.folder, f"{self.start:020}.log")

    def append(self, body):
        self.file.write(HEAD.pack(len(body), zlib.crc32(body)) + body)
        self.end += HEAD.size + len(body)

    def flush(self):
        if self.flushed < self.end:
            try:
                force(self.file)
            except OSError:            # nobody knows what is on the disk
                traceback.print_exc()
                os._exit(1)
            self.flushed = self.end

    def records(self):
        """What the file says, up to its end or the first damage."""
        if not os.path.exists(self.path()):
            return
        with open(self.path(), "rb") as file:
            while len(head := file.read(HEAD.size)) == HEAD.size:
                size, checksum = HEAD.unpack(head)
                body = file.read(size)
                if not size or len(body) < size or (
                        zlib.crc32(body) != checksum):
                    return
                self.end += HEAD.size + size
                self.flushed = self.end
                yield body

    def restart(self):
        """Go on in a new file. The old one is not needed any more."""
        if self.file and not self.busy:
            self.file.close()
        self.start = self.end
        self.file = open(self.path(), "wb")
        force(self.file)
        force_folder(self.folder)
        for name in os.listdir(self.folder):
            path = os.path.join(self.folder, name)
            if name.endswith(".log") and path != self.path():
                try:
                    os.remove(path)
                except PermissionError:
                    pass           # still in use, so next time

    def flush_for_all(self, lock):
        """Like flush, but others may work while we wait for the disk."""
        file, end = self.file, self.end
        file.flush()
        self.busy = True
        lock.release()
        try:
            os.fsync(file.fileno())
        except OSError:
            traceback.print_exc()
            os._exit(1)
        finally:
            lock.acquire()
            self.busy = False
        if file is not self.file:      # meanwhile, a new log has begun
            file.close()
        self.flushed = max(self.flushed, end)


BLOCK = 64                         # compare pages in pieces of this size
PART = struct.Struct("!BIB")       # length of the name, page, blocks


def describe(name, n, before, after):
    """The difference between two versions of a page, as bytes."""
    after = bytes(after)
    blocks = [bytes([at // BLOCK]) + after[at:at + BLOCK]
              for at in range(0, SIZE, BLOCK)
              if after[at:at + BLOCK] != before[at:at + BLOCK]]
    return b"".join([PART.pack(len(name), n, len(blocks)), name.encode(),
                     *blocks])


def changes(body):
    """The opposite: file, page, position and new bytes of each block."""
    at = 0
    while at < len(body):
        size, n, count = PART.unpack_from(body, at)
        start = at + PART.size + size
        name = body[at + PART.size:start].decode()
        at = start + count * (BLOCK + 1)
        for i in range(start, at, BLOCK + 1):
            yield name, n, body[i] * BLOCK, body[i + 1:i + 1 + BLOCK]
