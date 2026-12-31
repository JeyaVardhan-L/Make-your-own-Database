"""Measures a database: ours, or any other that talks like PostgreSQL."""
import argparse
import math
import os
import platform
import re
import sys
import threading
import time

sys.path.append(".")               # talk.py is in the guide's folder

from meaning import embed
from talk import Client, ServerError

MOODS = ["something calm", "something loud", "a sad story",
         "a cheerful evening", "nothing for children"]
KINDS = ["piano", "a big choir", "a silent film", "poems", "dancing"]
TIMES = ["on a Sunday", "after work", "with friends", "in winter"]


def percentile(times, share):
    """The time that this share of all queries did not exceed."""
    return sorted(times)[max(math.ceil(share * len(times)), 1) - 1]


def recall(found, goal, points):
    """Which share of the really nearest did the search find?"""
    best = sorted(math.dist(goal, point) for point in points)
    limit = best[len(found) - 1] + 1e-6
    return sum(math.dist(goal, points[n]) <= limit
               for n in found) / len(found)


def make_points(count):
    """Texts from the events of the shop, and their vectors."""
    with open("shop/events.sql", encoding="utf-8") as file:
        events = re.findall(r"^\(\d+, '(.*?)', .*'(.*)'\)[,;]$",
                            file.read().replace("''", "\u2019"), re.M)
    size = len(events)
    return [embed(f"{events[n % size][0]}. "
                  f"{events[(n + n // size) % size][1]}")
            for n in range(count)]


def literal(vector):
    return "'[" + ",".join(f"{x:.7g}" for x in vector) + "]'"


def clock(client, queries):
    """Ask each query, and give the answers and the times in ms."""
    answers, times = [], []
    for sql in queries:
        start = time.perf_counter()
        answers.append(client.rows(sql))
        times.append((time.perf_counter() - start) * 1000)
    return answers, times


def show(name, times, extra=""):
    print(f"{name:32}{percentile(times, 0.5):9.2f} ms"
          f"{percentile(times, 0.99):9.2f} ms   {extra}", flush=True)


def orders(connect, count, clients):
    """Everybody sells tickets at the same time. Each one is a commit."""
    times = []

    def sell(me):
        client = connect()
        times.extend(clock(client, [
            f"INSERT INTO sold VALUES ({me * count + n}, 'Ana')"
            for n in range(count)])[1])

    threads = [threading.Thread(target=sell, args=[me])
               for me in range(clients)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    took = time.perf_counter() - start
    show(f"INSERT, {clients} at a time", times,
         f"{len(times) / took:.0f} per second")


def search(client, points, limit, rounds):
    goals = [embed(f"{mood}, {kind}, {when}")
             for mood in MOODS for kind in KINDS for when in TIMES]
    queries = [f"SELECT id FROM bench ORDER BY meaning <=> {literal(goal)} "
               f"LIMIT {limit}" for goal in goals]

    def measure(name, rounds, every=1):
        clock(client, queries[:10])        # warm up
        times = []
        for _ in range(rounds):
            answers, some = clock(client, queries[::every])
            times += some
        good = [recall([int(n) for n, in rows], goal, points)
                for rows, goal in zip(answers, goals[::every])]
        show(name, times, f"recall {sum(good) / len(good):.3f}")

    measure("search, no index", 1, every=5)
    start = time.perf_counter()
    client.ask("CREATE INDEX ON bench USING hnsw (meaning vector_cosine_ops)")
    print(f"building the index took {time.perf_counter() - start:.1f} s")
    client.ask("ANALYZE bench")
    for width in (10, 20, 40, 80, 160):
        client.ask(f"SET hnsw.ef_search = {width}")
        measure(f"search, ef_search = {width}", rounds)


def make_tables(client):
    for table in ("bench", "sold"):
        try:
            client.ask(f"DROP TABLE {table}")
        except ServerError:
            pass                   # there was none
    client.ask("CREATE TABLE sold (id integer PRIMARY KEY, buyer text)")
    client.ask("CREATE TABLE bench (id integer PRIMARY KEY, "
               "meaning vector(64))")


def fill(client, points):
    for start in range(0, len(points), 500):
        client.ask("INSERT INTO bench VALUES " + ", ".join(
            f"({n}, {literal(points[n])})"
            for n in range(start, min(start + 500, len(points)))))
    client.ask("ANALYZE bench")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5433)
    parser.add_argument("--user", default="nightowl")
    parser.add_argument("--database")
    parser.add_argument("--rows", type=int, default=10_000)
    parser.add_argument("--rounds", type=int, default=3)
    options = parser.parse_args()

    def connect():
        return Client(options.port, options.user, options.database,
                      password=os.environ.get("PGPASSWORD"))

    client = connect()
    print(f"server version {client.settings['server_version']}, "
          f"{options.rows} rows, {platform.system()}, "
          f"{os.cpu_count()} processors")
    print(f"{'':32}{'half':>12}{'99 of 100':>12}")
    make_tables(client)
    for clients in (1, 8):
        client.ask("DELETE FROM sold")
        orders(connect, 200, clients)
    _, times = clock(client, [f"SELECT * FROM sold WHERE id = {n * 7 % 1600}"
                              for n in range(500)])
    show("SELECT by primary key", times)
    points = make_points(options.rows)
    fill(client, points)
    search(client, points, 10, options.rounds)


if __name__ == "__main__":
    main()
