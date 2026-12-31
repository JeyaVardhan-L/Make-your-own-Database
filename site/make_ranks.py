"""Makes the data of the figures in chapter 15: site/figures/15_ranks.js. Run it from the folder of the course.

It runs the finished code of the guide on the shop's events, and writes down the first forty places of both rankings.
"""
import ast
import json
import math
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from course import files_after

QUERIES = ["a quiet evening with a saxophone", "rain trio", "loud guitars and drums"]
WORDS = ["the", "piano", "evening", "saxophone"]


def main():
    with tempfile.TemporaryDirectory() as folder:
        for name, text in files_after(15).items():
            (Path(folder) / name).write_text(text, encoding="utf-8")
        sys.path.insert(0, folder)
        from meaning import embed
        from words import points, rarity, split
    rows = re.findall(r"^(\(\d+, .*\))[,;]$", Path("shop/events.sql").read_text(encoding="utf-8"), re.M)
    events = [ast.literal_eval(re.sub(r"''", r"\\'", row)) for row in rows]
    places = [embed(f"{e[1]}. {e[6]}") for e in events]
    texts = [Counter(split(e[1], e[6])) for e in events]
    average = sum(t.total() for t in texts) / len(texts)
    count = {word: sum(word in t for t in texts) for word in WORDS}
    queries = []
    for text in QUERIES:
        goal = embed(text)
        near = sorted((1 - math.sumprod(p, goal) / math.sqrt(math.sumprod(p, p)), i) for i, p in enumerate(places))
        score = Counter()
        for word in dict.fromkeys(split(text)):
            rare = rarity(sum(word in t for t in texts), len(texts))
            for i, t in enumerate(texts):
                if word in t:
                    score[i] += rare * points(t[word], t.total(), average)
        best = sorted((-s, i) for i, s in score.items())
        queries.append({"text": text, "meaning": [i for _, i in near[:40]], "words": [i for _, i in best[:40]]})
    data = {"names": [e[1] for e in events], "queries": queries, "average": round(average, 1), "count": count}
    text = "  /* Made by site/make_ranks.py. Do not edit. */\n  const RANKS = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    Path("site/figures/15_ranks.js").write_text(text, encoding="utf-8", newline="\n")
    print(count, "average", average, "words,", len(text), "characters")


main()
