"""
Database access helpers (Psycopg 3).

* One connection per request, stored on Flask's `g`, closed at teardown.
* Every query uses parameters (%s / %(name)s) - never string formatting.
* Write operations run inside `transaction()`, which commits on success and
  rolls back if anything raises, so multi-table changes are all-or-nothing.
"""
from contextlib import contextmanager

import psycopg
from flask import current_app, g
from psycopg.rows import dict_row

from config import connection_kwargs


class DatabaseUnavailable(Exception):
    """PostgreSQL could not be reached or rejected the login."""


def connect(config=None):
    cfg = config or current_app.config
    try:
        # host, port, database, user, password and the optional SSL settings all come from the environment
        return psycopg.connect(**connection_kwargs(dict(cfg)), row_factory=dict_row)
    except psycopg.OperationalError as exc:
        raise DatabaseUnavailable(str(exc)) from exc


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None and not conn.closed:
        # Anything not explicitly committed is rolled back when the connection closes.
        conn.close()


def query_one(sql, params=None):
    return get_db().execute(sql, params).fetchone()


def query_all(sql, params=None):
    return get_db().execute(sql, params).fetchall()


@contextmanager
def transaction():
    """Run a block of SQL as one atomic unit of work."""
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_app(app):
    app.teardown_appcontext(close_db)
