"""Makes site/figures/17_runs.js, the measurements that chapter 17 shows.

    python site/make_runs.py 5433      a server with the finished code is running there

It reads the two results in bench/, and measures 100 orders while somebody
else asks for a report again and again.
"""
import json
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from talk import Client  # noqa: E402


def searches(name):
    text = (ROOT / "bench" / name).read_text(encoding="utf-8")
    return [[int(width), float(half), float(recall)] for width, half, recall
            in re.findall(r"ef_search = (\d+) +([\d.]+) ms.*recall ([\d.]+)", text)]


def orders(port):
    seller, office = Client(port, timeout=60), Client(port, timeout=60)
    seller.ask("CREATE TABLE sales (id integer PRIMARY KEY, price integer); INSERT INTO sales SELECT n, n % 50 FROM generate_series(1, 20000) AS n; VACUUM ANALYZE sales")
    done, times = threading.Event(), []

    def report():
        while not done.wait(0.03):
            office.ask("SELECT price, count(*) FROM sales WHERE price > 40 GROUP BY price")
    thread = threading.Thread(target=report)
    thread.start()
    time.sleep(1)
    for n in range(100):
        start = time.perf_counter()
        seller.ask(f"INSERT INTO sales VALUES ({n + 30000}, 20)")
        times.append(round((time.perf_counter() - start) * 1000, 2))
        time.sleep(0.01)
    done.set()
    thread.join()
    return sorted(times)


if __name__ == "__main__":
    data = {"times": orders(int(sys.argv[1])), "ours": searches("ours.txt"), "real": searches("postgresql.txt")}
    (ROOT / "site" / "figures" / "17_runs.js").write_text(
        f"  /* Measured. Made by site/make_runs.py. */\n  const RUNS = {json.dumps(data)};\n", encoding="utf-8", newline="\n")
    print(data)
