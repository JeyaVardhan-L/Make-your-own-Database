# Words

The words of this guide, each in a sentence or two, with the chapter that explains it.

**ACID.** Four promises about transactions: all or nothing, rules stay true, others do not disturb, and what is confirmed stays. Chapters [9](../lessons/09_transactions.md), [10](../lessons/10_log.md) and [11](../lessons/11_locks.md).

**B+tree.** An index that keeps values in order, in a tree of pages. A few steps lead from the top to any value. [Chapter 6](../lessons/06_btree.md).

**BM25.** A way to give points to a text for the words that you search for. Rare words count more. [Chapter 15](../lessons/15_words.md).

**Buffer pool.** The part of memory that keeps the pages that were used lately. [Chapter 3](../lessons/03_pool.md).

**Checkpoint.** The moment when all changed pages are written to their files, so that the log can begin anew. [Chapter 10](../lessons/10_log.md).

**Commit.** The end of a transaction that makes its changes count. [Chapter 9](../lessons/09_transactions.md).

**Cost.** The planner's guess of how much work a plan is. It is a number for comparing, and not a time. [Chapter 8](../lessons/08_plan.md).

**Deadlock.** Two transactions wait for each other, so neither can go on. [Chapter 11](../lessons/11_locks.md).

**Embedding.** A list of numbers that stands for the meaning of a text. [Chapter 13](../lessons/13_meaning.md).

**fsync.** The call that waits until the disk really has what was written. [Chapter 10](../lessons/10_log.md).

**Group commit.** Several transactions share one fsync. [Chapter 17](../lessons/17_prove.md).

**Heap.** The file with the rows of a table, in no special order. [Chapter 2](../lessons/02_pages.md).

**HNSW.** A graph with several layers for finding near vectors without comparing all of them. [Chapter 14](../lessons/14_hnsw.md).

**Hybrid search.** A search by words and by meaning, merged into one result. [Chapter 15](../lessons/15_words.md).

**Index.** An extra structure that finds rows faster than reading all of them. [Chapter 6](../lessons/06_btree.md).

**Isolation level.** How much transactions may notice of each other. [Chapter 11](../lessons/11_locks.md).

**Join.** Putting the matching rows of two tables together. [Chapter 7](../lessons/07_join.md).

**Latency.** How long one request takes. Half of the requests are faster than the p50, and 99 of 100 are faster than the p99. [Chapter 17](../lessons/17_prove.md).

**Log.** The file in which every change is written first. After a crash it brings the other files up to date. Also called WAL, for *write-ahead log*. [Chapter 10](../lessons/10_log.md).

**MVCC.** Keeping several versions of a row, so that readers and writers do not get in each other's way. Chapters [9](../lessons/09_transactions.md) and [11](../lessons/11_locks.md).

**NULL.** The sign for "not known". It is not equal to anything, not even to itself. [Chapter 4](../lessons/04_sql.md).

**Page.** A piece of 8 KB. Files are read and written in pages. [Chapter 2](../lessons/02_pages.md).

**Plan.** The steps in which a query is answered. `EXPLAIN` shows them. Chapters [5](../lessons/05_run.md) and [8](../lessons/08_plan.md).

**Policy.** A condition that is added to every query of a user, so that some rows stay hidden. [Chapter 16](../lessons/16_guard.md).

**Protocol.** The agreement about which bytes mean what between client and server. [Chapter 1](../lessons/01_wire.md).

**Recall.** The share of the right answers that a search has found. Chapters [14](../lessons/14_hnsw.md) and [17](../lessons/17_prove.md).

**RRF.** A way to merge two rankings that only looks at the places. [Chapter 15](../lessons/15_words.md).

**SCRAM.** A login in which the password is never sent. [Chapter 16](../lessons/16_guard.md).

**Snapshot.** What had been committed at one moment. A query sees this state and nothing later. Chapters [9](../lessons/09_transactions.md) and [11](../lessons/11_locks.md).

**Transaction.** Several changes that count together or not at all. [Chapter 9](../lessons/09_transactions.md).

**Vacuum.** Cleaning up versions of rows that nobody can see any more. [Chapter 12](../lessons/12_vacuum.md).

**Vector.** A list of numbers. It can be seen as a point or as an arrow. [Chapter 13](../lessons/13_meaning.md).
