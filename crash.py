"""Sells tickets, kills your server at a random moment, starts it again and counts.

    python crash.py                three rounds with workspace/main.py
    python crash.py --rounds 10
    python crash.py --server "node workspace/main.js"

The data is in a temporary folder, so your own data is not touched.
"""
import argparse
import os
import random
import tempfile
import threading
import time

from talk import ServerError
from tests.harness import Client, Program

SEATS = 1_000_000


def play(folder, number, before):
    """One round. Gives the orders that were confirmed so far."""
    server, confirmed = Program(folder), set(before)
    client = Client(server.port, timeout=30)
    if number == 1:
        client.ask("CREATE TABLE concerts (id integer PRIMARY KEY, free integer);"
                   "CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer);"
                   f"INSERT INTO concerts SELECT n, {SEATS} FROM generate_series(1, 3) AS n")
    start = time.perf_counter()
    threads = [threading.Thread(target=buy, args=(server.port, who, number, confirmed)) for who in (1, 2, 3)]
    for thread in threads:
        thread.start()
    time.sleep(random.uniform(0.3, 1.5))
    server.kill()
    took = time.perf_counter() - start
    for thread in threads:
        thread.join()

    server = Program(folder)
    client = Client(server.port, timeout=30)
    try:
        there = {int(n) for n, in client.rows("SELECT id FROM orders")}
        sold = 3 * SEATS - int(client.rows("SELECT sum(free) FROM concerts")[0][0])
    except (ServerError, TypeError):   # even the tables are gone
        there, sold = set(), 0
    server.kill()
    fine = confirmed <= there and sold == len(there) and len(there - confirmed) <= 3
    print(f"Round {number}: killed after {took:.2f} s. {len(confirmed)} orders confirmed, {len(there)} in the table, "
          f"{sold} seats sold. {'Good.' if fine else 'THIS IS WRONG.'}", flush=True)
    return there, fine


def buy(port, who, number, confirmed):
    """Buyer `who` takes numbers that nobody else uses."""
    client, order = Client(port, timeout=10), number * 1_000_000 + who
    try:
        while True:
            client.ask(f"BEGIN; UPDATE concerts SET free = free - 1 WHERE id = {who}; "
                       f"INSERT INTO orders VALUES ({order}, {who}); COMMIT")
            confirmed.add(order)
            order += 10
    except (OSError, ServerError):
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--server", default="python workspace/main.py")
    options = parser.parse_args()
    os.environ["DATABASE_SERVER"] = options.server
    with tempfile.TemporaryDirectory(prefix="nightowl-", ignore_cleanup_errors=True) as folder:
        orders, good = set(), True
        for number in range(1, options.rounds + 1):
            orders, fine = play(os.path.join(folder, "data"), number, orders)
            good = good and fine
    raise SystemExit(0 if good else 1)


if __name__ == "__main__":
    main()
