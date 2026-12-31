# What it cannot do

An honest list of what is missing, and of what nobody has tested.

You have written a database to understand databases. It keeps its promises in the tests of this guide. It is not meant for real customers, and this page says why.

## Do not use it for a real shop

- **It is slow.** In the measurements of [chapter 17](../lessons/17_prove.md), PostgreSQL was about 3 to 42 times as fast.
- **One at a time.** Only one statement can run at any moment. A long report holds up everybody else. With `statement_timeout` you can at least limit how long.
- **No backups, no copies.** There is no second computer that takes over if the first one breaks. If the disk dies, the data is gone.
- **No encryption.** What goes over the line can be read. That is why the server only listens on your own computer.
- **It believes its disk.** A checksum protects the log, but not the pages. If a page gets damaged on the disk, you may read nonsense without a warning.

## SQL that is missing

- Queries inside queries, `WITH`, `UNION`, window functions, `CASE`
- `RIGHT JOIN`, `FULL JOIN`, and `USING` in a join
- `ALTER TABLE`, `TRUNCATE`, `DEFAULT`, `CHECK`, foreign keys, views, triggers
- `INSERT … ON CONFLICT` and `RETURNING`
- `IF EXISTS` and `IF NOT EXISTS`
- The types `numeric`, `timestamp`, `json` and arrays. For money, use whole cents
- `count(DISTINCT x)`, `SAVEPOINT`, `COPY`
- Prepared statements, with values that are sent apart from the query

The last one matters if you want to connect a program. Most PostgreSQL drivers use prepared statements at least some of the time, and these get an error. `psql` and `talk.py` send plain queries, and they work. In `psql`, commands such as `\d` do not work, because they ask tables that your database does not have.

## Limits inside

- A row has to fit into one page of 8 KB.
- Sorting and grouping happen in memory. A result has to fit in there, too.
- Text is sorted by character codes, so `Zoë` comes before `ana`. PostgreSQL calls this the `C` collation, and the comparison with it uses the same setting.
- Files never get smaller. The room of deleted rows is used again, but not given back.
- While an index is being built, everybody waits.
- The search by words compares whole words. It does not know that "songs" and "song" belong together.
- The word vectors come from a small model for English. In other languages the search by meaning finds little.

## What was tested, and what was not

These tests run with every chapter: more than 200 queries whose answers were compared with PostgreSQL 16, a server that is killed at random moments, a simulated disk that forgets what was not forced to it, and three isolation levels with several clients at once.

These things have **not** been tested:

- A real power cut on a real disk
- More than 20,000 rows in one table
- More than 32 clients at the same time
- Weeks of use without a restart
- An attack by somebody who knows what they are doing
