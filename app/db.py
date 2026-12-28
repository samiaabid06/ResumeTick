"""SQLite for local development and PostgreSQL for persistent cloud hosting."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import DATABASE_URL, DB_PATH

IS_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))

SQLITE_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS resumes (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        filename TEXT NOT NULL, role TEXT NOT NULL, job_post TEXT NOT NULL, lines TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        who TEXT NOT NULL, text TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS saved (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        listing TEXT NOT NULL, PRIMARY KEY (user_id, listing)
    )""",
    """CREATE TABLE IF NOT EXISTS ai_reviews (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        request TEXT NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL, result TEXT NOT NULL, started REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        filename TEXT NOT NULL, role TEXT NOT NULL, score INTEGER NOT NULL, created TEXT NOT NULL
    )""",
)

POSTGRES_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (
        id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS resumes (
        user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        filename TEXT NOT NULL, role TEXT NOT NULL, job_post TEXT NOT NULL, lines TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        who TEXT NOT NULL, text TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS saved (
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        listing TEXT NOT NULL, PRIMARY KEY (user_id, listing)
    )""",
    """CREATE TABLE IF NOT EXISTS ai_reviews (
        user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        request TEXT NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL, result TEXT NOT NULL, started DOUBLE PRECISION NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS history (
        id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        filename TEXT NOT NULL, role TEXT NOT NULL, score INTEGER NOT NULL, created TEXT NOT NULL
    )""",
)


def _postgres_sql(sql: str) -> str:
    """The app uses SQLite-style placeholders internally; translate for psycopg."""
    return sql.replace("?", "%s")


@contextmanager
def connect():
    if IS_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row

        con = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        try:
            with con:
                yield con
        finally:
            con.close()
        return

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    with connect() as con:
        for statement in (POSTGRES_SCHEMA if IS_POSTGRES else SQLITE_SCHEMA):
            con.execute(statement)


def _execute(con, sql, args=()):
    return con.execute(_postgres_sql(sql) if IS_POSTGRES else sql, args)


def one(sql, *args):
    with connect() as con:
        return _execute(con, sql, args).fetchone()


def many(sql, *args):
    with connect() as con:
        return _execute(con, sql, args).fetchall()


def run(sql, *args):
    with connect() as con:
        cursor = _execute(con, sql, args)
        return cursor.rowcount if IS_POSTGRES else cursor.lastrowid


def create_user(name, email, password):
    with connect() as con:
        if IS_POSTGRES:
            row = _execute(
                con,
                "INSERT INTO users (name, email, password) VALUES (?, ?, ?) RETURNING id",
                (name, email, password),
            ).fetchone()
            return row["id"]
        return _execute(
            con, "INSERT INTO users (name, email, password) VALUES (?, ?, ?)", (name, email, password)
        ).lastrowid


def is_integrity_error(error):
    return isinstance(error, sqlite3.IntegrityError) or error.__class__.__name__ in {
        "UniqueViolation", "IntegrityError"
    }


def get_resume(user_id):
    row = one("SELECT * FROM resumes WHERE user_id = ?", user_id)
    if not row:
        return None
    resume = dict(row)
    resume["lines"] = json.loads(resume["lines"])
    return resume


def save_resume(user_id, filename, role, job_post, lines, score=0):
    """Each person has one current resume. A new upload replaces it, clears the chat and adds to the history."""
    with connect() as con:
        _execute(con, "DELETE FROM messages WHERE user_id = ?", (user_id,))
        _execute(con, "DELETE FROM resumes WHERE user_id = ?", (user_id,))
        _execute(
            con,
            "INSERT INTO resumes (user_id, filename, role, job_post, lines) VALUES (?, ?, ?, ?, ?)",
            (user_id, filename, role, job_post, json.dumps(lines)),
        )
        _execute(
            con,
            "INSERT INTO history (user_id, filename, role, score, created) VALUES (?, ?, ?, ?, ?)",
            (user_id, filename, role, score, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )


def change_lines(user_id, change, score=None):
    """Read, change and save the lines in one step, so an edit and a background job cannot undo each other.

    With score, the new score is saved with the latest entry in the history.
    """
    with connect() as con:
        if not IS_POSTGRES:
            con.execute("BEGIN IMMEDIATE")
        _change_lines(con, user_id, change, score)


def _change_lines(con, user_id, change, score=None):
    lock = " FOR UPDATE" if IS_POSTGRES else ""
    row = _execute(con, "SELECT lines FROM resumes WHERE user_id = ?" + lock, (user_id,)).fetchone()
    if not row:
        return
    lines = change(json.loads(row["lines"]))
    _execute(con, "UPDATE resumes SET lines = ? WHERE user_id = ?", (json.dumps(lines), user_id))
    if score:
        _execute(
            con,
            "UPDATE history SET score = ? WHERE id = (SELECT MAX(id) FROM history WHERE user_id = ?)",
            (score(lines), user_id),
        )


def delete_resume(user_id):
    """Removes the resume and everything made from it."""
    with connect() as con:
        for table in ("messages", "resumes", "ai_reviews", "history"):
            _execute(con, f"DELETE FROM {table} WHERE user_id = ?", (user_id,))


def get_history(user_id):
    return many("SELECT * FROM history WHERE user_id = ? ORDER BY id DESC LIMIT 10", user_id)


def get_review(user_id):
    return one("SELECT * FROM ai_reviews WHERE user_id = ?", user_id)


def start_review(user_id, request, started):
    run(
        "INSERT INTO ai_reviews (user_id, request, state, message, result, started) VALUES (?, ?, 'running', '', '', ?) "
        "ON CONFLICT (user_id) DO UPDATE SET request = excluded.request, state = 'running', message = '', result = '', "
        "started = excluded.started",
        user_id,
        request,
        started,
    )


def finish_review(user_id, request, state, message, result="", change=None):
    """Saves how a review ended and, in the same step, its notes: both are kept or neither.

    False when this review was replaced by a newer one while it was running.
    """
    with connect() as con:
        if not IS_POSTGRES:
            con.execute("BEGIN IMMEDIATE")
        done = _execute(
            con,
            "UPDATE ai_reviews SET state = ?, message = ?, result = ? WHERE user_id = ? AND request = ?",
            (state, message, result, user_id, request),
        ).rowcount > 0
        if done and change:
            _change_lines(con, user_id, change)
        return done


def delete_review(user_id):
    run("DELETE FROM ai_reviews WHERE user_id = ?", user_id)
