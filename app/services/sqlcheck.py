"""Auto-grading for SQL assignments.

The learner's query runs against a small synthetic shop database in a private in-memory SQLite
connection. An authorizer allows reading only (no writes, no ATTACH, no PRAGMA), a progress handler stops
runaway queries, and results are compared with the reference solution's result.
"""
from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass

MAX_ROWS = 500
MAX_STEPS = 2_000_000  # VM instructions before a query is stopped
SCHEMA = """
CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL);
CREATE TABLE products (product_id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, price REAL NOT NULL);
CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers,
                     order_date TEXT NOT NULL);
CREATE TABLE order_items (order_id INTEGER NOT NULL REFERENCES orders, product_id INTEGER NOT NULL REFERENCES products,
                          quantity INTEGER NOT NULL);
"""
SCHEMA_DOC = {
    "customers": "customer_id, name, city",
    "products": "product_id, name, category, price",
    "orders": "order_id, customer_id, order_date (YYYY-MM-DD)",
    "order_items": "order_id, product_id, quantity",
}


def _seed(conn: sqlite3.Connection) -> None:
    rng = random.Random(2024)  # synthetic, deterministic sample data
    customers = ["Amira", "Bassem", "Dalia", "Fady", "Hoda", "Karim", "Laila", "Mina", "Nada", "Omar"]
    cities = ["Cairo", "Alexandria", "Giza", "Mansoura"]
    conn.executemany("INSERT INTO customers VALUES (?, ?, ?)",
                     [(i + 1, n, cities[i % 4]) for i, n in enumerate(customers)])
    products = [("Rice 5kg", "Grocery", 210), ("Olive oil 1L", "Grocery", 380), ("Tea 250g", "Grocery", 95),
                ("Notebook", "Stationery", 45), ("Pen pack", "Stationery", 60), ("Backpack", "Stationery", 650),
                ("Phone charger", "Electronics", 320), ("Earbuds", "Electronics", 900), ("USB cable", "Electronics", 120)]
    conn.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", [(i + 1, *p) for i, p in enumerate(products)])
    buyers = list(range(1, 9))  # customers 9 and 10 never order
    oid = 0
    for month in range(1, 7):
        for _ in range(5):
            oid += 1
            conn.execute("INSERT INTO orders VALUES (?, ?, ?)",
                         (oid, rng.choice(buyers), f"2025-{month:02d}-{rng.randint(1, 28):02d}"))
            for pid in rng.sample(range(1, 10), rng.randint(1, 3)):
                conn.execute("INSERT INTO order_items VALUES (?, ?, ?)", (oid, pid, rng.randint(1, 4)))


_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
_RECURSIVE = getattr(sqlite3, "SQLITE_RECURSIVE", 33)


def _authorizer(action, arg1, arg2, dbname, source):
    if action in _ALLOWED or action == _RECURSIVE:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    _seed(conn)
    conn.commit()
    conn.set_authorizer(_authorizer)
    steps = {"n": 0}

    def guard():
        steps["n"] += 1
        return 1 if steps["n"] * 1000 > MAX_STEPS else 0  # non-zero aborts the query

    conn.set_progress_handler(guard, 1000)
    return conn


class QueryError(Exception):
    pass


def run(query: str) -> tuple[list[str], list[tuple]]:
    q = query.strip().rstrip(";").strip()
    if not q:
        raise QueryError("Write a query first.")
    if ";" in q:
        raise QueryError("Submit a single statement.")
    if not q.lower().startswith(("select", "with")):
        raise QueryError("Only SELECT queries (optionally starting with WITH) are allowed.")
    conn = _connect()
    try:
        cur = conn.execute(q)
        rows = cur.fetchmany(MAX_ROWS + 1)
        cols = [d[0] for d in cur.description or []]
    except sqlite3.DatabaseError as exc:
        msg = str(exc)
        if "interrupted" in msg:
            msg = "The query took too long and was stopped."
        elif "not authorized" in msg:
            msg = "That statement isn't allowed here; only reading data is."
        raise QueryError(msg) from None
    finally:
        conn.close()
    if len(rows) > MAX_ROWS:
        raise QueryError(f"The query returned more than {MAX_ROWS} rows; add a filter or aggregation.")
    return cols, rows


def _norm(rows: list[tuple]) -> list[tuple]:
    return [tuple(round(v, 2) if isinstance(v, float) else v for v in r) for r in rows]


@dataclass
class Result:
    passed: bool
    feedback: str
    columns: list[str]
    rows: list[tuple]


def grade(query: str, solution: str, ordered: bool) -> Result:
    try:
        cols, rows = run(query)
    except QueryError as exc:
        return Result(False, str(exc), [], [])
    exp_cols, expected = run(solution)
    got, want = _norm(rows), _norm(expected)
    if len(cols) != len(exp_cols):
        return Result(False, f"Your result has {len(cols)} column(s); the task needs {len(exp_cols)}: "
                             f"{', '.join(exp_cols)}.", cols, rows)
    if len(got) != len(want):
        return Result(False, f"Your result has {len(got)} row(s); the expected result has {len(want)}.", cols, rows)
    if not ordered:
        got, want = sorted(got, key=repr), sorted(want, key=repr)
    if got != want:
        if sorted(got, key=repr) == sorted(want, key=repr):
            return Result(False, "The right rows, in the wrong order. Check ORDER BY.", cols, rows)
        bad = next(i for i, (a, b) in enumerate(zip(got, want)) if a != b)
        return Result(False, f"Row {bad + 1} differs from the expected result.", cols, rows)
    return Result(True, "Correct! Your result matches the expected one exactly.", cols, rows)
