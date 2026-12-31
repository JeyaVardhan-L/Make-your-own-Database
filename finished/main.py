"""Starts the database: python main.py --port 5433 --dir data"""
import argparse
import signal
import threading

from database import Database
from server import serve


def add_options(parser):
    parser.add_argument("--port", type=int, default=5433)
    parser.add_argument("--dir", default="data",
                        help="the folder that holds the data")
    parser.add_argument("--pages", type=int, default=1024,
                        help="pages of 8 KB to keep in memory")
    parser.add_argument("--nap", type=float, default=10,
                        help="seconds between two rounds of cleaning")


def stop(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    add_options(parser)
    options = parser.parse_args()
    for name in ("SIGTERM", "SIGBREAK"):       # other ways to say stop
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    database = Database(options.dir, options.pages)
    threading.Thread(target=database.keep_clean, args=[options.nap],
                     daemon=True).start()
    try:
        serve(database, options.port)
    except KeyboardInterrupt:
        pass
    finally:
        database.close()
