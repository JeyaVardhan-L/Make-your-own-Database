# All the SQL it knows

Every statement that the finished database understands, with an example for each.

The examples belong together. You can type them from top to bottom, into an empty database. If a statement is not on this page, your database will most likely answer with a syntax error. The page [What it cannot do](limits.md) names the most important ones that are missing.

## Tables

```sql
CREATE TABLE halls (id integer PRIMARY KEY, name text NOT NULL,
    seats integer);
CREATE TABLE concerts (id integer PRIMARY KEY, hall_id integer,
    name text UNIQUE, day date, price double precision,
    sold_out boolean, meaning vector(64));
CREATE TABLE seats (concert_id integer, seat text, buyer text,
    PRIMARY KEY (concert_id, seat));
```

| Type | Also written as | Holds |
|---|---|---|
| `integer` | `int` | Whole numbers up to 2,147,483,647 |
| `bigint` | | Whole numbers up to 9,223,372,036,854,775,807 |
| `double precision` | `float` | Numbers with a decimal point, rounded to about 15 digits |
| `text` | `varchar` | Text. A length such as `varchar(10)` is not possible |
| `boolean` | `bool` | `true` or `false` |
| `date` | | A day, such as `'2027-01-23'` |
| `vector(n)` | | A list of `n` numbers, such as `'[0.5,1,-2]'` for `n` = 3 |

## Adding and changing rows

```sql
INSERT INTO halls VALUES (1, 'Harbour Hall', 400),
    (2, 'The Attic', 60);
INSERT INTO concerts (id, hall_id, name, day, price)
    VALUES (1, 1, 'Low Tide', '2027-01-23', 24.5),
    (2, 2, 'Rain Trio', '2027-02-14', 12);
INSERT INTO seats (concert_id, seat) SELECT 2, 'A' || n::text
    FROM generate_series(1, 60) AS n;
UPDATE seats SET buyer = 'Ana'
    WHERE concert_id = 2 AND seat = 'A12';
UPDATE concerts SET meaning = embed(name), sold_out = false;
DELETE FROM seats WHERE seat = 'A60';
```

## Asking

```sql
SELECT * FROM concerts;
SELECT name, price * 2 AS for_two FROM concerts
    WHERE price < 20 OR day > '2027-03-01'
    ORDER BY price DESC LIMIT 10 OFFSET 0;
SELECT DISTINCT hall_id FROM concerts;
SELECT c.name, h.name FROM concerts AS c
    JOIN halls AS h ON h.id = c.hall_id;
SELECT h.name, c.name FROM halls AS h
    LEFT JOIN concerts AS c ON c.hall_id = h.id AND c.price < 20;
SELECT hall_id, count(*), avg(price) FROM concerts
    GROUP BY hall_id HAVING count(*) > 0 ORDER BY hall_id;
SELECT seat FROM seats
    WHERE concert_id = 2 AND buyer IS NULL LIMIT 1;
```

| What | How |
|---|---|
| Calculate | `+ - * / %`. Whole numbers stay whole, so `7 / 2` is 3 |
| Compare | `= <> != < <= > >=` |
| Logic | `AND OR NOT`, `IS NULL`, `IS NOT NULL` |
| Several values | `price IN (10, 12)`, `price BETWEEN 10 AND 20` |
| Text | `name LIKE 'R%'`, where `%` is any text and `_` is any letter. `a \|\| b` joins two texts |
| Another type | `'12'::integer` |
| Functions | `lower(text)`, `upper(text)`, `length(text)`, `coalesce(a, b)`, `embed(text)` |
| Over many rows | `count(*)`, `count(x)`, `sum(x)`, `avg(x)`, `min(x)`, `max(x)` |
| Many numbers | `generate_series(1, 10)` after `FROM` |
| Hidden columns | `ctid`, `xmin`, `xmax` |

## Indexes and plans

```sql
CREATE INDEX ON concerts (day);
CREATE UNIQUE INDEX by_hall ON concerts (hall_id, day);
ANALYZE concerts;
EXPLAIN SELECT * FROM concerts WHERE id = 1;
EXPLAIN ANALYZE SELECT * FROM concerts WHERE id = 1;
VACUUM concerts;
VACUUM ANALYZE;
DROP INDEX by_hall;
```

Without a table name, `ANALYZE` and `VACUUM` are about all tables.

## Transactions

```sql
BEGIN;
SELECT buyer FROM seats
    WHERE concert_id = 2 AND seat = 'A13' FOR UPDATE;
UPDATE seats SET buyer = 'Bo'
    WHERE concert_id = 2 AND seat = 'A13';
COMMIT;
BEGIN ISOLATION LEVEL SERIALIZABLE;
ROLLBACK;
```

The levels are `READ COMMITTED`, which is the normal one, `REPEATABLE READ` and `SERIALIZABLE`. Commands that create or remove something, and `VACUUM`, cannot be part of a transaction.

## Search

```sql
CREATE INDEX ON concerts USING hnsw (meaning vector_cosine_ops);
CREATE INDEX ON concerts USING bm25 (name);
SET hnsw.ef_search = 80;
SELECT name FROM concerts
    ORDER BY meaning <=> embed('a calm evening') LIMIT 5;
SELECT name FROM concerts ORDER BY name <@> 'rain trio' LIMIT 5;
SELECT name FROM concerts
    ORDER BY rrf(meaning <=> embed('rain trio'),
    name <@> 'rain trio') LIMIT 5;
```

| Sign | Measures | Index |
|---|---|---|
| `<->` | The distance in a straight line | `hnsw` with `vector_l2_ops` |
| `<=>` | The angle between two vectors | `hnsw` with `vector_cosine_ops` |
| `<#>` | The inner product, negative | None |
| `<@>` | How well the words fit, negative | `bm25`, required |

`rrf` merges two orders into one. It only works after `ORDER BY`, together with `LIMIT`.

## Users and limits

```sql
CREATE USER nightowl PASSWORD 'round stone';
CREATE USER mira PASSWORD 'blue door';
GRANT SELECT, INSERT ON seats TO mira;
REVOKE INSERT ON seats FROM mira;
CREATE POLICY own ON seats TO mira USING (buyer = current_user);
ALTER USER mira SET statement_timeout = 2000;
ALTER USER mira SET max_rows = 100;
DROP POLICY own ON seats;
DROP USER mira;
```

The first user is the owner and may do everything. From then on, everybody needs a password. For your own session, use `SET statement_timeout = 2000`. The number is in milliseconds, and 0 means no limit.

## Removing it all

```sql
DROP TABLE seats;
DROP TABLE concerts;
DROP TABLE halls;
```

## Options for the server

| Option | Meaning | If you leave it out |
|---|---|---|
| `--port` | Where it listens, on your own computer only | 5433 |
| `--dir` | The folder for the data | `data` |
| `--pages` | How many pages of 8 KB stay in memory | 1024 |
| `--nap` | Seconds between two rounds of cleaning | 10 |
