# When something goes wrong

What the most common messages mean, and what to do about them.

## The checker

**"Nothing is listening on port …"** Your server has not started, or it stopped again at once. The lines under the message are what it printed. If there is a `Traceback`, its last line names the mistake. Start the server by hand with `python workspace/main.py`, and you will see the same.

**"The server closed the connection."** Your code has probably raised an exception in the wrong place. Look into the terminal of the server.

**It passed yesterday, and now an old chapter fails.** The later chapters replace functions of earlier ones. Compare your files with a fresh copy:

```
python checkpoint.py 9
```

This writes the code of chapter 9 to `checkpoints/09`. Any editor that can compare two files will show you the difference. On macOS and Linux there is also `diff -r workspace checkpoints/09`.

**A test takes very long.** The tests for crashes and for many customers take up to a minute on a slow computer. If a test hangs for much longer, a transaction may be waiting for one that never ends.

## The server

**"Address already in use", or on Windows "Only one usage of each socket address".** Another server is already using this port. Often it is your own, in a forgotten terminal. Stop it, or use another port: `python workspace/main.py --port 5434`.

**`ModuleNotFoundError` or `ImportError`.** A file or a line with `import` is missing. Look for the block with the label "Add to the imports" in the chapter.

**`IndentationError`.** Python wants the same number of spaces for lines that belong together. When you copy a method, its first line needs four spaces.

**It complains about the data, or shows nonsense, after you have changed the code.** Some chapters change how data is written to the files. The chapter then tells you to delete the folder `data`. Everything in it is only practice data.

**You have forgotten the password of the owner.** There is no way back in. Delete the folder `data` and start again.

## The client

**`psql` asks for a password that you never set.** You have reached another PostgreSQL on your computer. Check the port: yours is 5433, and PostgreSQL normally has 5432.

**`python` is not found.** On macOS and Linux the command is often `python3`. On Windows, try `py`.

**"syntax error at or near …"** Either there is a mistake in the query, or your database does not know this part of SQL. Compare it with [all the SQL it knows](reference.md).

**The search by meaning finds nothing sensible.** Has every row a vector? A new row has none until you `UPDATE` it with `embed(…)`. Count them with `SELECT count(*), count(meaning) FROM events`.

## Still stuck

Read the text of the step once more, slowly, and look at the gray lines above the code. They say where it belongs. If you think that the guide is wrong, open an issue on [GitHub](https://github.com/JeyaVardhan-L/Make-your-own-Database/issues) with the chapter, the message and your version of Python.
