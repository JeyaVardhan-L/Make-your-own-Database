"""Makes the data of the map in chapter 13: site/figures/13_map.js. Run it from the folder of the course.

It uses the finished code of the guide for the vectors, and squeezes them into two directions
with a principal component analysis (the two directions in which the events differ most).
"""
import ast
import json
import math
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from course import files_after

QUERIES = ["something calm for a Sunday evening", "dance all night", "I cannot sleep", "a sad love story", "loud and angry music", "not calm"]


def main():
    with tempfile.TemporaryDirectory() as folder:
        for name, text in files_after(13).items():
            (Path(folder) / name).write_text(text, encoding="utf-8")
        sys.path.insert(0, folder)
        from meaning import embed
        rows = re.findall(r"^(\(\d+, .*\))[,;]$", Path("shop/events.sql").read_text(encoding="utf-8"), re.M)
        events = [ast.literal_eval(re.sub(r"''", r"\\'", row)) for row in rows]
        places = [embed(f"{e[1]}. {e[6]}") for e in events]
        asked = [embed(q) for q in QUERIES]
    middle = [sum(c) / len(places) for c in zip(*places)]
    moved = [[x - m for x, m in zip(p, middle)] for p in places]
    axes = []
    for _ in range(2):
        axis = [1.0 + i % 3 for i in range(64)]
        for _ in range(300):                       # power iteration
            total = [0.0] * 64
            for p in moved:
                weight = math.sumprod(p, axis)
                total = [t + weight * x for t, x in zip(total, p)]
            for other in axes:
                off = math.sumprod(total, other)
                total = [t - off * o for t, o in zip(total, other)]
            axis = [t / math.hypot(*total) for t in total]
        axes.append(axis)

    def flat(p):
        p = [x - m for x, m in zip(p, middle)]
        return [round(math.sumprod(p, axis), 3) for axis in axes]

    queries = []
    for text, q in zip(QUERIES, asked):
        far = sorted((1 - math.sumprod(p, q), i) for i, p in enumerate(places))[:5]
        queries.append({"text": text, "at": flat(q), "best": [[i, round(d, 3)] for d, i in far]})
    data = {"events": [[e[1], e[6], *flat(p)] for e, p in zip(events, places)], "queries": queries}
    text = "  /* Made by site/make_map.py. Do not edit. */\n  const MAP = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    Path("site/figures/13_map.js").write_text(text, encoding="utf-8", newline="\n")
    print(len(events), "events,", len(text), "characters")


main()
