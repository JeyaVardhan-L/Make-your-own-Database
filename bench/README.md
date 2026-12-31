# Measurements

What `bench.py` from chapter 17 printed. The website shows these numbers.

| File | What was measured |
|---|---|
| `before.txt` | The database before group commit, 500 rows |
| `after.txt` | The same with group commit |
| `ours.txt` | The finished database, 10,000 rows |
| `postgresql.txt` | PostgreSQL 16.15 with pgvector 0.8.6, 10,000 rows, all settings as they come |

All of them were made on 31 December 2026, on the same laptop: Intel Core i5-13420H, 16 GB of memory, an SSD, Windows 11 and Python 3.14. Every search was asked by one client, 100 questions three times each.

```
python finished/main.py --dir bench-data
python finished/bench.py
python finished/bench.py --port 5432 --user postgres --database bench
```

`python site/make_runs.py 5433` turns the two larger results into the figures of the website, and measures 100 orders while a report is running.
