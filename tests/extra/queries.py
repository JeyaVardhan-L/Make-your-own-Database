"""Queries that must give the same result here and in PostgreSQL, by chapter.

A line that starts with "sorted" may come back in any order.
"""
QUERIES = {4: """
CREATE TABLE orders (id integer, buyer text NOT NULL, price integer, paid boolean, day date, share double precision)
INSERT INTO orders VALUES (1, 'Ana', 4500, true, '2027-05-14', 0.5), (2, 'Bo', 3200, false, '2027-05-14', 0.1), (3, 'Cy', NULL, false, NULL, NULL)
INSERT INTO orders (buyer, id) VALUES ('Zoë', 4), ('O''Hara', 5)
SELECT * FROM orders
SELECT id, buyer FROM orders WHERE price > 3200 OR price IS NULL
SELECT id + 1, buyer || '!' AS loud, upper('owl'), price::text, day - 1, share * 2 FROM orders
SELECT id FROM orders WHERE buyer LIKE '%a' AND NOT paid IS NULL
SELECT id FROM orders WHERE day = '2027-05-14' AND price BETWEEN 3200 AND '4000'
SELECT id FROM orders WHERE id IN (1, 3, NULL)
SELECT id FROM orders WHERE id NOT IN (1, 3, NULL)
SELECT id::text || buyer, length(buyer), coalesce(price, 0) FROM orders
SELECT 1/3, -7/2, -7%3, 7/-2, 2147483647::bigint*2, 1.5::double precision + 1
SELECT 0.1::double precision + 0.2::double precision, 1e20::double precision, 0.00001::double precision
SELECT 'a' < 'B', 'a' = 'a ', '' IS NULL, 'x' || NULL, NULL
SELECT '7'::integer, 7::text, true::text, '2027-02-28'::date + 1, 2.5::double precision::integer, 3.5::double precision::integer
SELECT true AND NULL, NULL OR true, NOT NULL::boolean
SELECT id AS "Nice Name", id number FROM orders
SELECT price + 1 AS a, lower(buyer), -id FROM orders
SELECT nope FROM orders
SELECT * FROM nope
SELECT 1/0
SELECT 'a' + 1
SELECT 2147483647 + 1
SELECT id FROM orders WHERE id
SELECT buyer + 1 FROM orders
SELECT id = buyer FROM orders
SELECT nothing(1)
INSERT INTO orders VALUES (1, NULL)
INSERT INTO orders (nope) VALUES (1)
INSERT INTO orders (id, buyer) VALUES ('x', 'y')
INSERT INTO orders VALUES (true, 'y')
CREATE TABLE orders (a integer)
DROP TABLE nope
SELECT FROM WHERE
INSERT INTO orders (id, buyer) VALUES (6, 77)
SELECT 1; SELECT 2
""", 5: """
CREATE TABLE orders (id integer, concert text, buyer text, seats integer, price integer, share double precision)
INSERT INTO orders VALUES (1, 'Rain Trio', 'Ana', 2, 4500, 0.5), (2, 'Low Tide', 'Bo', 1, 3200, 1.5), (3, 'Rain Trio', 'Cy', 4, NULL, 0.25), (4, 'Brass Night', 'Dee', NULL, 2800, NULL), (5, 'Low Tide', 'Ana', 3, 3200, 8), (6, NULL, 'Eli', 1, 100, 2)
SELECT concert, sum(seats), sum(seats * price) / 100 AS euros FROM orders GROUP BY concert ORDER BY euros DESC
SELECT concert, count(*), count(price), min(buyer), max(share), avg(share), sum(share) FROM orders GROUP BY concert ORDER BY concert
SELECT count(*), sum(id), min(concert) FROM orders WHERE id > 100
SELECT concert FROM orders GROUP BY concert HAVING count(*) > 1 ORDER BY 1
sorted SELECT DISTINCT concert FROM orders
SELECT DISTINCT concert, id > 3 AS late FROM orders ORDER BY late, concert DESC
SELECT buyer FROM orders ORDER BY price DESC, buyer LIMIT 3
SELECT buyer AS b FROM orders ORDER BY b DESC OFFSET 2
SELECT o.buyer FROM orders AS o ORDER BY length(o.buyer), 1
SELECT seats % 2 AS odd, count(*) FROM orders GROUP BY odd ORDER BY odd
SELECT seats % 2, count(*) + 1 FROM orders GROUP BY seats % 2 ORDER BY seats % 2
SELECT upper(concert) FROM orders GROUP BY concert ORDER BY upper(concert)
SELECT sum(seats) + max(price) FROM orders HAVING sum(seats) > 5
SELECT id FROM orders ORDER BY id LIMIT 2 OFFSET 5
SELECT id FROM orders LIMIT 0
SELECT concert, buyer FROM orders GROUP BY concert
SELECT concert, count(*) FROM orders
SELECT id FROM orders WHERE count(*) > 1
SELECT id FROM orders WHERE sum(id) > 1
SELECT id FROM orders ORDER BY 2
SELECT DISTINCT id FROM orders ORDER BY buyer
SELECT sum(buyer) FROM orders
SELECT *
SELECT 5 AS n ORDER BY n
SELECT count(*)
SELECT price FROM orders ORDER BY price
""", 6: """
CREATE TABLE orders (id integer PRIMARY KEY, concert text, code text UNIQUE, price double precision, UNIQUE (concert, price))
INSERT INTO orders SELECT n, 'Concert ' || n % 7, 'c' || n, n::double precision / 4 FROM generate_series(1, 300) AS n
CREATE INDEX ON orders (price)
CREATE INDEX by_concert ON orders (concert, id)
SELECT * FROM orders WHERE id = 77
sorted SELECT id FROM orders WHERE concert = 'Concert 3' AND id > 200
sorted SELECT id FROM orders WHERE price < 3 OR id = 9
sorted SELECT id FROM orders WHERE 5 >= price AND price > 2.5
sorted SELECT id FROM orders WHERE id > 290 AND id <> 295
SELECT count(*), sum(price) FROM orders WHERE concert > 'Concert 2' AND concert <= 'Concert 4'
INSERT INTO orders VALUES (77, 'x', 'y', 1)
INSERT INTO orders VALUES (NULL, 'x', 'y', 1)
INSERT INTO orders VALUES (301, 'x', 'c5', 1)
INSERT INTO orders VALUES (301, 'x', NULL, NULL), (302, 'x', NULL, NULL)
INSERT INTO orders VALUES (303, 'x', 'c303', 5), (304, 'x', 'c304', 5)
SELECT count(*) FROM orders WHERE code IS NULL
CREATE INDEX by_concert ON orders (id)
CREATE INDEX ON orders (nope)
CREATE INDEX ON nope (id)
CREATE UNIQUE INDEX ON orders (concert)
DROP INDEX by_concert
DROP INDEX by_concert
CREATE TABLE bad (a integer, PRIMARY KEY (b))
CREATE TABLE copy (n integer, t text)
INSERT INTO copy (t, n) SELECT code, id FROM orders WHERE id < 4
SELECT * FROM copy ORDER BY n
INSERT INTO copy SELECT code, id FROM orders
INSERT INTO copy SELECT 1, 'a', 2
SELECT n * 2 AS twice FROM generate_series(1, 3) n ORDER BY n DESC
DROP TABLE orders
""", 7: """
CREATE TABLE concerts (id integer PRIMARY KEY, band text, hall text)
CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer, buyer text, price integer)
INSERT INTO concerts VALUES (1, 'Rain Trio', 'Harbour Hall'), (2, 'Low Tide', 'Old Cinema'), (3, 'Brass Night', 'Harbour Hall'), (4, 'Quiet Hour', NULL)
INSERT INTO orders VALUES (1, 1, 'Ana', 4500), (2, 2, 'Bo', 3200), (3, 1, 'Cy', 4500), (4, 2, 'Ana', 3200), (5, NULL, 'Dee', 100), (6, 9, 'Eli', 200)
SELECT o.buyer, o.* FROM orders o WHERE o.id < 3 ORDER BY o.id
SELECT orders.id FROM orders o
SELECT * FROM orders o JOIN concerts c ON o.concert_id = c.id ORDER BY o.id
SELECT o.buyer, c.hall FROM orders o, concerts c WHERE o.concert_id = c.id AND c.hall = 'Harbour Hall' AND o.price > 4000 ORDER BY 1
SELECT c.band, count(o.id) AS sold, sum(o.price) FROM concerts c LEFT JOIN orders o ON o.concert_id = c.id GROUP BY c.band ORDER BY sold DESC, c.band
SELECT c.band, o.buyer FROM concerts c LEFT JOIN orders o ON o.concert_id = c.id AND o.price > 4000 ORDER BY c.id, o.id
SELECT c.band, o.buyer FROM concerts c LEFT JOIN orders o ON o.concert_id = c.id WHERE o.price > 4000 ORDER BY c.id, o.id
SELECT c.band FROM concerts c LEFT JOIN orders o ON o.concert_id = c.id WHERE o.id IS NULL ORDER BY c.id
SELECT a.buyer, b.buyer FROM orders a JOIN orders b ON a.buyer = b.buyer AND a.id < b.id
SELECT a.id, b.id FROM orders a JOIN orders b ON a.price < b.price AND a.id > b.id ORDER BY 1, 2
SELECT count(*) FROM orders CROSS JOIN concerts
SELECT count(*) FROM orders, concerts, orders AS third
SELECT DISTINCT c.hall FROM concerts c JOIN orders o ON c.id = o.concert_id ORDER BY c.hall
SELECT n, band FROM generate_series(1, 6) AS n LEFT JOIN concerts ON id = n ORDER BY n
SELECT c.*, o.buyer FROM concerts c JOIN orders o ON c.id = o.concert_id AND c.id = 2 ORDER BY buyer
SELECT id FROM orders, concerts
SELECT x.id FROM orders o JOIN concerts c ON x.id = c.id
SELECT 1 FROM orders, orders
SELECT o.nope FROM orders o
SELECT * FROM orders o JOIN concerts c ON o.id
SELECT * FROM orders JOIN concerts
SELECT * FROM orders WHERE false
""", 8: """
CREATE TABLE concerts (id integer PRIMARY KEY, band text, hall integer)
CREATE TABLE orders (id integer PRIMARY KEY, concert_id integer, price integer)
INSERT INTO concerts SELECT n, 'Band ' || n % 30, n % 7 FROM generate_series(1, 100) AS n
INSERT INTO orders SELECT n, n * 7 % 110, n * 7919 % 1000 FROM generate_series(1, 2000) AS n
CREATE INDEX ON orders (concert_id, price)
CREATE INDEX ON orders (price)
ANALYZE
sorted SELECT o.id, c.band FROM orders o JOIN concerts c ON o.concert_id = c.id WHERE c.id = 9
sorted SELECT o.id FROM concerts c JOIN orders o ON o.concert_id = c.id AND o.price > 990
SELECT c.hall, count(*), min(o.price) FROM orders o JOIN concerts c ON o.concert_id = c.id WHERE o.price BETWEEN 100 AND 300 GROUP BY c.hall ORDER BY 1
SELECT count(*) FROM orders o LEFT JOIN concerts c ON o.concert_id = c.id AND c.hall = 3 WHERE c.id IS NULL
SELECT count(*) FROM orders a JOIN orders b ON a.price = b.price JOIN concerts c ON c.id = b.concert_id WHERE c.hall = 2 AND a.id < 100
SELECT * FROM concerts c, orders o WHERE c.id = o.concert_id AND o.id = 77
ANALYZE orders
ANALYZE nope
""", 9: """
CREATE TABLE t (id integer PRIMARY KEY, x integer, note text NOT NULL)
INSERT INTO t SELECT n, n * 10, 'n' || n FROM generate_series(1, 6) AS n
UPDATE t SET x = x + 1, note = note || x WHERE id % 2 = 0
SELECT * FROM t ORDER BY id
UPDATE t SET note = NULL WHERE id = 1
UPDATE t SET id = 2 WHERE id = 1
UPDATE t SET nope = 2
UPDATE t SET x = 1, x = 2
UPDATE t SET x = 'a' || 'b'
UPDATE t SET x = '77' WHERE id = 6
UPDATE nope SET x = 1
UPDATE t AS a SET x = a.id * 2 WHERE a.id = 5
UPDATE t SET x = NULL WHERE id > 100
DELETE FROM t WHERE x = 77
DELETE FROM t a WHERE a.note = 'n1' OR a.x IS NULL
SELECT id, x, note FROM t ORDER BY id
BEGIN
DELETE FROM t
INSERT INTO t VALUES (2, 1, 'again')
SELECT * FROM t
ROLLBACK
SELECT count(*) FROM t
BEGIN ISOLATION LEVEL REPEATABLE READ
UPDATE t SET x = 0
SELECT 1 / 0
SELECT 1
COMMIT
COMMIT
ROLLBACK
SELECT sum(x) FROM t
BEGIN; UPDATE t SET x = 5; COMMIT
SELECT sum(x) FROM t
UPDATE t SET x = 6; SELECT 1 / 0
SELECT sum(x) FROM t
INSERT INTO t VALUES (50, 1, 'a'), (51, 1, 'b'), (50, 1, 'c')
SELECT count(*) FROM t
BEGIN; INSERT INTO t VALUES (60, 1, 'a'); END
BEGIN WORK; DELETE FROM t; ABORT
SELECT count(*) FROM t
BEGIN ISOLATION LEVEL NOPE
UPDATE t SET id = 3 WHERE id = 3
SELECT id FROM t WHERE id = 3
"""}

QUERIES[13] = """
CREATE TABLE v (id integer PRIMARY KEY, name text, place vector(3))
INSERT INTO v VALUES (1, 'a', '[1,2,3]'), (2, 'b', '[4, 6.5 ,3]'), (3, 'c', '[-1,0,0.1]'), (4, 'd', NULL), (5, 'e', '[1e-5,123456.789,-7]')
SELECT * FROM v ORDER BY id
SELECT id, place <-> '[1,2,3]' AS d FROM v WHERE id = 1
SELECT id FROM v ORDER BY place <-> '[1,1,1]', id
SELECT id FROM v ORDER BY place <=> '[1,1,1]' LIMIT 3
SELECT id FROM v ORDER BY place <#> '[1,1,1]' LIMIT 3
SELECT id FROM v WHERE place <-> '[1,2,3]' < 5 ORDER BY id
SELECT id FROM v WHERE place = '[1,2,3]'
SELECT id, place FROM v WHERE place IS NOT NULL ORDER BY place
SELECT '[1,2,3]'::vector(3) <-> '[4,6,3]' AS a, '[1,0]'::vector(2) <=> '[0,2]' AS b, '[1,2]'::vector(2) <#> '[3,4]' AS c
SELECT '[1,2,3]'::vector(3) <-> NULL AS a
SELECT '[0,0]'::vector(2) <=> '[0,2]' AS a
SELECT '[1,2]'::vector(2) <-> '[1,2,3]'::vector(3) AS a
SELECT '1,2'::vector(2) AS a
SELECT '[1,x]'::vector(2) AS a
SELECT 1 <-> 2 AS a
INSERT INTO v VALUES (6, 'f', '[1,2]')
CREATE TABLE w (x vector(0))
UPDATE v SET place = '[0.25,0.5,0.125]' WHERE id < 3
SELECT count(*), min(name) FROM v GROUP BY place HAVING count(*) > 1
DELETE FROM v WHERE place <-> '[0,0,0]' > 100
SELECT id FROM v ORDER BY id
"""

QUERIES[14] = """
CREATE TABLE v (id integer PRIMARY KEY, other text, place vector(3))
INSERT INTO v SELECT n, 'x', '[1,2,3]'::vector(3) FROM generate_series(1, 5) AS n
INSERT INTO v VALUES (6, 'y', '[4,1,1]'), (7, 'z', '[0,0,0]'), (8, 'z', NULL), (9, 'z', '[-1,2,0]')
CREATE INDEX ON v USING hnsw (place)
CREATE INDEX ON v USING hnsw (place nice_ops)
CREATE INDEX ON v USING tree (place)
CREATE INDEX ON v USING hnsw (id vector_l2_ops)
CREATE INDEX ON v USING hnsw (nope vector_l2_ops)
CREATE UNIQUE INDEX ON v USING hnsw (place vector_l2_ops)
CREATE INDEX near ON v USING hnsw (place vector_l2_ops)
CREATE INDEX near ON v USING hnsw (place vector_cosine_ops)
SELECT id FROM v WHERE id > 5 ORDER BY place <-> '[4,1,2]' LIMIT 3
SELECT id, place <-> '[0,0,1]' AS far FROM v WHERE id > 4 ORDER BY far LIMIT 2
SET hnsw.ef_search = 100
SET hnsw.ef_search TO 5
SET hnsw.ef_search = 0
SET hnsw.ef_search = 1001
SET speed = 11
DROP INDEX near
DROP INDEX near
"""
