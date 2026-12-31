# 17. Prove it

Measure your database, find what holds it up, repair it, and put it next to PostgreSQL.

Nightowl's shop runs on your database now. Then the owner of the concert hall comes by and asks: "Is it any good?"

"It is quite fast," you say. How fast? Compared with what? Does it still find the right events? You do not know. You have a feeling, and a feeling is not an answer.

In this last chapter you measure. There are four rules, and they are worth more than any trick:

- **The same for everybody.** If you compare two databases, use the same computer, the same data and the same questions.
- **Fast and right belong together.** A search that finds nothing is very fast. So next to each time, write down how much of the right answer was found.
- **Look at the slow ones, too.** One number for all orders hides those that made customers angry.
- **Say what you did not measure.** Otherwise somebody will believe that you did.

The third rule needs an example. Here are 100 orders from a real measurement. Meanwhile, the office asked for a report again and again.

[Figure: The average hides something](https://jeyavardhan-l.github.io/Make-your-own-Database/prove.html#times) Choose how many of the orders you want to look at, starting with the fastest.

The average is 32.7 ms. But most orders took about 4 ms, and a third of them took more than 80 ms, because they had to wait for the report. Almost none took as long as the average. So we write down two other numbers. *Half* of the orders are done after 4.1 ms. This is called the median, or p50. And *99 of 100* are done after 94.8 ms, the p99.

## Step 1: a program that measures

The program is a client, like `psql`. It does not look inside the database, so it can measure any database that speaks this language. It uses the class `Client` from `talk.py` in the guide's folder.

`recall` is the share of the really nearest points among those that were found, as in chapter 14. It compares distances and not numbers of rows, because two texts may be equally close.

```python new bench.py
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
```

The first test sells tickets. Each `INSERT` is a transaction of its own. With one customer you see how long an order takes, and with eight you see if the database can do several at once.

```python add bench.py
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
```

The second test searches. It asks 100 questions, such as "a sad story, a silent film, in winter". First without an index, where recall has to be 1, and then with longer and longer lists. Ten questions come first and do not count, so that the needed pages are in memory.

```python add bench.py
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
```

Now the rest: the tables, the data and the options. The 10,000 texts are made from the 200 events of the shop, each time the name of one and the description of another.

```python add bench.py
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
```

## Step 2: the first result

Start your server with a fresh folder, so that nothing else is going on: `python workspace/main.py --dir bench-data`. Then, in a second terminal:

```
python workspace/bench.py --rows 500
```

This is the beginning of what it printed on my laptop:

```text
server version 14.0, 500 rows, Windows, 12 processors
                                        half   99 of 100
INSERT, 1 at a time                  1.83 ms     3.01 ms   515 per second
INSERT, 8 at a time                 15.16 ms    19.33 ms   525 per second
SELECT by primary key                0.74 ms     1.42 ms
```

Your numbers will be different, because your computer is. Look at how they relate to each other. Eight customers together get no more tickets per second than one alone. Each of them just waits eight times as long.

## Step 3: where does the time go?

It is tempting to start repairing now. First find out where the time is spent. Python has a tool for this, called `cProfile`. This try-out sells 200 tickets without a server and shows the three functions that took the most time by themselves:

```python try
import cProfile
import pstats
import tempfile

from database import Database

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    database = Database(folder, 1024)
    session = database.session()
    list(session.run("CREATE TABLE sold (id integer, buyer text)"))
    with cProfile.Profile() as profile:
        for n in range(200):
            list(session.run(f"INSERT INTO sold VALUES ({n}, 'Ana')"))
    pstats.Stats(profile).sort_stats("tottime").print_stats(3)
    database.close()
```

The first line belongs to `fsync`, by far. It is the call from chapter 10 that waits until the disk really has the log. On my laptop, it takes about one millisecond. There is no way around it, because an order that is confirmed has to survive a power cut.

But look at who else is waiting. The one who waits for the disk keeps the lock of the whole database. During this millisecond, seven others could prepare their orders, and nobody lets them.

[Figure: One trip for many](https://jeyavardhan-l.github.io/Make-your-own-Database/prove.html#together) Let several customers buy at the same moment, one by one or together. The figure uses round numbers: 0.8 ms of work, and 1 or 8 ms for the disk.

An `fsync` writes *everything* that is in the log so far. So if five orders are in the log, one trip to the disk is enough for all five. This is called *group commit*.

## Step 4: one trip for everybody

Whoever wants to commit writes the record into the log, as before. Then there are two cases. If nobody is on the way to the disk, you go yourself, and let go of the lock while you wait. If somebody is on the way, you sleep until they are back. They may have left before your record was in the log. Then the next trip is yours, or that of somebody who waits with you.


```python inside log.py Log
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
```

The order of the lines is important. `end` is noted *before* the trip. What others write into the log meanwhile may or may not reach the disk, so it is not promised to anybody.

While somebody is on the way, a checkpoint can start a new log. Then the old file has to stay open a little longer. Windows does not delete open files, so in this case the old file is deleted the next time.

```python extend log.py Log.__init__
        self.busy = False          # somebody waits for the disk
```

```python replace log.py Log.restart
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
```

Now the commit. When does a transaction begin to count for others? Only after the trip. Until then it stays in `running`, so nobody sees its changes, and whoever wants to change the same row waits. Otherwise somebody could read an order that is gone after a power cut.

```python replace transactions.py Transactions.commit
    def commit(self, transaction):
        try:
            if transaction.number:
                self.check_reads(transaction)
                n, at = divmod(transaction.number, ROOM)
                with self.file.change(n) as page:
                    page.data[START + at] = 1
                self.recent.append((transaction.number, transaction.writes))
            self.file.pool.write_record()
            if transaction.changes:
                self.wait_for_disk()   # rule 2: only now is it a promise
        finally:
            self.end(transaction)

    def wait_for_disk(self):
        """One of us goes to the disk, for all who are waiting."""
        log = self.file.pool.log
        goal = log.end
        while log.flushed < goal:
            if log.busy:
                self.ended.wait()
            else:
                log.flush_for_all(self.lock)
                self.ended.notify_all()
```

```python extend transactions.py Transactions.__init__
        self.lock = lock
```

A `SELECT` has nothing to keep, so it need not wait for the disk at all. That is what `changes` is for:

```python extend transactions.py Transaction.__init__
        self.changes = False       # nothing yet that has to be kept
```

One place needs care. At the level serializable, `recent` remembers who has committed lately and what they changed. `forget` throws out what nobody will ask for. But a transaction that is on its way to the disk is a special case. Somebody can still begin now and not see its changes. So it has to stay on the list until it has arrived:

```python replace transactions.py Transactions.forget
    def forget(self):
        """Keep only what some serializable transaction may ask for."""
        watching = [t.snapshot for t in self.active
                    if t.level == "serializable"]
        self.recent = [(number, writes) for number, writes in self.recent
                       if number in self.running or
                       not all(s.sees(number) for s in watching)]
```

The last change is one condition in `execute`:

```python replace database.py Database.execute
    def execute(self, statement):
        kind = type(statement).__name__.lower()
        run = getattr(self, "run_" + kind)
        ending = kind in ("commit", "rollback")
        if self.transaction and self.transaction.failed and not ending:
            raise DatabaseError("25P02", "current transaction is aborted, "
                                "commands ignored until end of transaction "
                                "block")
        if ending or kind == "begin":
            return run(statement)
        self.allow(statement)
        if kind in ALONE:
            self.stand_alone(ALONE[kind])
        if not self.transaction:
            self.transaction = Transaction(self.transactions)
        self.transaction.look()
        self.transaction.allows = self.allows
        if kind != "select":
            self.transaction.changes = True
        limit = self.settings["statement_timeout"]
        self.transaction.deadline = limit and time.perf_counter() + limit / 1000
        return run(statement)
```

## Step 5: measure again

Without a second measurement, you only believe that it is faster. Delete the folder `bench-data`, start the server again, and run the same program:

```text
INSERT, 1 at a time                  1.83 ms     2.78 ms   498 per second
INSERT, 8 at a time                  6.52 ms    11.16 ms   1190 per second
SELECT by primary key                0.78 ms     1.31 ms
```

For one customer nothing has changed, and that is what we expected. Eight customers now buy 1190 tickets per second instead of 525. In a separate run I also counted the trips: 452 for 1600 orders. With 32 customers, there were 561 trips for 6400 orders. I ran each version twice. The tickets per second in the second round differed from these by less than three percent.

What limits it now? The lock again, this time because of the work itself. Only one statement at a time can run, and the usual Python would not use more than one processor for it anyway.

## Step 6: next to PostgreSQL

The same program can ask a real PostgreSQL with the extension pgvector. If you have both, create a database for it, run `CREATE EXTENSION vector` in it, and start the program with other options:

```
python workspace/bench.py --port 5432 --user postgres --database bench
```

You do not need this to finish the guide. Here are my results for 10,000 rows, both on the same laptop, one after the other:

| | Yours | PostgreSQL 16 |
|---|---|---|
| Orders, one customer | 524 per second | 1469 per second |
| Orders, eight customers | 1171 per second | 4914 per second |
| One row by its key, half | 0.74 ms | 0.17 ms |
| Search without an index, half | 168 ms | 4.0 ms |
| Building the graph | 15.4 s | 3.8 s |

[Figure: Fast or right](https://jeyavardhan-l.github.io/Make-your-own-Database/prove.html#tradeoff) Choose the length of the list, and compare time and recall.

PostgreSQL is faster in every single test. That is no surprise. It is written in C, and people have been improving it for decades. The more a query calculates, the greater the difference: without an index, 10,000 distances take 42 times as long in yours.

But look at the search with the index. Yours needs about 6 ms for a recall of 0.93. Without the index it needs 168 ms. The right idea has made your database 28 times as fast, in the same slow language. And a customer does not notice 6 ms.

This is how it was measured, so that you can judge it:

- **Computer:** a laptop with an Intel Core i5-13420H, 16 GB of memory and an SSD, Windows 11, Python 3.14.
- **PostgreSQL:** version 16.15 with pgvector 0.8.6, all settings as they come. Its graph has up to 16 links per node, and yours has 12.
- **Data:** 10,000 vectors with 64 numbers each, made from only 200 events. Everything fits into memory.
- **Search:** the ten nearest rows for 100 questions, each asked three times by one client.

And this was not measured: more than 10,000 rows, data that does not fit into memory, many searches at the same time, the search by words, Linux and macOS, and a real power cut. For the power cut there is only the simulated disk in the tests.

## See it work

The last check goes the whole way once more. It starts with an empty folder, loads the events of the shop, and builds both indexes. Then five customers buy tickets as fast as they can, and in the middle of it the server is killed. After the restart, every confirmed order has to be there, and the search by words and meaning has to give the same answer as before.

```
python check.py 17
```

If you like, do it by hand, too. Start the server, let `bench.py` sell tickets, and close the terminal of the server while it is busy. Start it again and count the rows in `sold`.

## Common traps

> **Repairing before measuring.** In Step 3, you might have guessed that the parser is slow, or the B+tree. Making the parser twice as fast would have saved about 0.06 ms of 1.8. Ask the profile first.

> **Measuring once.** Another program, the first run or a cleaning round in the background can change a number a lot. My first measurement said 10 ms for an order, because the server was cleaning up after a big load at that moment. Repeat it, and find out why if the results differ.

> **Comparing speed without recall.** "Our vector search takes 1 ms" means nothing by itself. With a list of 10, both databases are at their fastest, and both miss more than a fifth of the right answers.

> **Testing with friendly questions.** If you search for texts that are in the table word for word, almost every index looks perfect. Use questions that people would ask.

## How PostgreSQL does it

- **Group commit** works in the same way: one process writes the log, and all who have a record in it benefit. With the setting `commit_delay`, PostgreSQL can even wait a moment for others to join.
- **Many at once.** PostgreSQL has no single lock around everything. It locks single pages for a very short time, and each client has its own process. That is why a report does not hold up the orders there, as it does in yours.
- **Not every order needs a trip.** With `synchronous_commit = off`, PostgreSQL answers before the disk is done. This is faster, and a crash may cost the last moments. Yours has no such setting, because this shop would not use it.
- **Its own tools.** `pgbench` measures orders per second, and `pg_stat_statements` counts which queries take the most time in daily use.

## Say it out loud

**In:** A vendor tells you that their vector database answers in two milliseconds. What do you ask?

**Out:** First, at which recall, because an approximate index can always be faster by finding less. Then what was measured: how many vectors with how many dimensions, how many clients at once, and with filters or without. I would ask for the p99 and not only the average, and if the data fitted into memory. In the end I would run it myself with our own data and our own queries, against an exact search as the truth.

## Test yourself

<details><summary>Ten orders take 1 ms each, and one takes 90 ms. What are the average and the median?</summary>

The average is 100 divided by 11, so about 9.1 ms. The median is 1 ms. Neither of them shows that one customer waited for 90 ms. For that, you need the slowest ones.
</details>

<details><summary>Why does group commit not help a single customer?</summary>

This customer waits for each answer before the next order. So there is never a second order in the log that could ride along.
</details>

<details><summary>Somebody reads an order while its commit is on the way to the disk. What should they see?</summary>

The state before the order. If they saw it already and the power failed, they would know something that never happened.
</details>

## What you have built

You began with an empty file. Now you have a database with which `psql` can talk. It keeps its rows in pages and more data than fits into memory. It understands SQL and looks for the cheapest way to an answer. It survives a crash, keeps customers apart and cleans up behind them. It finds events by meaning, by words and by both, and it only shows people what they may see. All of it is about 5,000 lines of Python that you can read, change and explain.

It is a database to learn from, not one for a real shop. The page [What it cannot do](../guide/limits.md) lists what is missing. When you use PostgreSQL the next time, you will recognize a lot of it: in the output of `EXPLAIN`, in the settings, and in the error messages.
