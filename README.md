# Build a database from an empty file

A free guide in seventeen chapters. You write a small database in the style of PostgreSQL, with vector search, in plain Python.

**Read it here: https://jeyavardhan-l.github.io/Make-your-own-Database/**

At the end, PostgreSQL's own client `psql` can connect to your database. It survives a crash, it keeps customers out of each other's way, and it answers a search by words and by meaning. You need Python 3.12 or newer and some practice with it. You need nothing else, and you do not have to know anything about databases.

## Begin

```
git clone https://github.com/JeyaVardhan-L/Make-your-own-Database.git
cd Make-your-own-Database
python check.py 1
```

The check fails, because there is no database yet. Chapter 1 changes that.

## The chapters

| | |
|---|---|
| 1 to 8 | Talk to `psql`, pages, buffer pool, SQL, running queries, B+tree, joins, planner |
| 9 to 12 | Transactions, crash recovery, locks and isolation levels, vacuum |
| 13 to 15 | Vectors, the HNSW graph, BM25 and hybrid search |
| 16 and 17 | Passwords, rights and row policies, then measuring against PostgreSQL |

## What is in the folders

| Folder or file | What it is for |
|---|---|
| `workspace/` | Your database. This is where you write |
| `lessons/`, `guide/` | The text of the website |
| `finished/` | The whole database after the last chapter, made from the lessons |
| `check.py`, `tests/` | Test your database, chapter by chapter |
| `checkpoint.py` | Writes out the code of any chapter |
| `talk.py` | A small client, for when you do not have `psql` |
| `shop/` | 200 invented events, and word vectors for about 30,000 words |
| `bench/` | The measurements that chapter 17 shows |
| `site/`, `docs/` | Makes the website, and the website |

## How it is tested

All code in the lessons is put together and tested by programs. After each chapter, the tests of that chapter run against the code that a reader has at that point, and the finished database has to pass all of them. Printed sessions are typed again and compared. The answers to more than 200 queries are compared with a real PostgreSQL 16.

```
python check.py --server "python finished/main.py"
python -m unittest tests.extra.test_walkthrough tests.extra.test_examples
```

## What it is not

It is a database to learn from, and not one for real customers. The page [What it cannot do](https://jeyavardhan-l.github.io/Make-your-own-Database/limits.html) says what is missing and what was not tested.

## Credits

The word vectors in `shop/words.bin` are made from the model potion-base-2M by MinishLab, which has the MIT license. [shop/words.md](shop/words.md) says how. The guide is not connected with the PostgreSQL project.

## License

Text, figures and code are under the [MIT license](LICENSE). You may use, change and share them, also in your own projects, as long as you keep the license text with them. The word vectors have their own MIT license from their authors, in [shop/words.md](shop/words.md).
