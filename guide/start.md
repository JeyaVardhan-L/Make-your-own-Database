# Before you begin

Seven words, one download, and a first check that fails on purpose.

You do not need to know anything about databases or networks. You should have written small Python programs before, and know what a function, a dictionary and a class are.

## Seven words that make the rest easy

**Database.** A program that looks after data for other programs. They ask it questions and tell it what to change, and it takes care that nothing gets lost or mixed up.

**Table, row, column.** A database keeps data in tables, like a spreadsheet does. A row is one thing, such as one order. A column is one fact about every row, such as the price.

**Query.** A question to a database, written as text.

**SQL.** The language of those questions. `SELECT name FROM concerts` asks for the names of all concerts.

**Server and client.** The server waits for questions and answers them. The client asks. In this guide you write the server.

**Byte.** A number from 0 to 255. Everything in a file or on a network is a row of bytes. Letters are too: `A` is 65.

**PostgreSQL.** A database that is free, more than thirty years old and used all over the world. Yours will be much smaller. It speaks the same language, so PostgreSQL's own client can talk to it.

## What you need

- Python 3.12 or newer
- Git, to download the course
- Any text editor

The database uses nothing except what comes with Python. Check your version:

```
python --version
```

On macOS and Linux the command may be `python3`. In that case use `python3` wherever this guide says `python`.

It is nice to have `psql` too, PostgreSQL's client. You can do without it, because the course has a small client of its own.

| System | How to get `psql` |
|---|---|
| Windows | The installer on postgresql.org. You can untick everything except the command line tools |
| macOS | `brew install libpq`, then follow the note it prints about your path |
| Ubuntu, Debian | `sudo apt install postgresql-client` |

## Get the course

```
git clone https://github.com/JeyaVardhan-L/Make-your-own-Database.git
cd Make-your-own-Database
```

| Folder or file | What it is for |
|---|---|
| `workspace/` | Your database. This is where you write |
| `check.py` | Tests your database and says what is wrong |
| `talk.py` | A small client, for when you do not have `psql` |
| `checkpoint.py` | Writes out the code of any chapter, to compare with yours |
| `shop/` | The events of Nightowl and a list of words with their meaning, from chapter 13 on |
| `finished/` | The whole database, as it is after the last chapter |

## Run the first check

```
python check.py 1
```

It fails, because there is no database yet:

```
Nothing is listening on port 64421. The server printed:
TODO: listen on 127.0.0.1:64421
```

That is your starting point. At the end of chapter 1 the same command says `All passed.`

## How a chapter works

Each chapter begins with something that goes wrong at Nightowl, a small ticket shop. Then come the idea, the figures and the steps.

1. Read until the first step, and play with the figures. They show things that are hard to say in words.
2. Work through the steps in order. Every code block says where it goes.
3. Try your database by hand under "See it work".
4. Run the check. Fix the first failure, then run it again.
5. Answer the question under "Say it out loud" before you read the answer.

If you want more of a challenge, read only the text of a step, write the code yourself, and compare afterwards. The check does not care how you did it.

## What the labels on the code mean

| Label | What to do |
|---|---|
| New file | Create this file in `workspace/` |
| Replace the whole file | Delete what is in the file and put this there |
| Add to the imports | Put these lines near the other imports at the top |
| Add to the end | Put this at the end of the file |
| Add to the class | Put these methods at the end of that class |
| Add to the function | Put these lines at the end of that function, with the same indentation |
| Replace | This takes the place of the function with the same name |
| Try it | An experiment. Save it as `try.py` in `workspace/` and run it. It is not part of the database |

Gray lines above the code show where it belongs. Do not copy them. The Copy button leaves them out.

## When you are stuck

Write out the finished code of a chapter and compare it with yours:

```
python checkpoint.py 1
```

This creates `checkpoints/01` and never touches your own files. The page [When something goes wrong](trouble.md) explains the most common messages, and [Words](glossary.md) the terms.

## Another language

The checker talks to your database over the network, so it does not matter what it is written in. Tell it how to start your program:

```
python check.py 1 --server "node workspace/main.js"
```

Your program has to accept `--port` and `--dir`, and later the other options, with the same names. The explanations apply to any language. Only the code is Python.
