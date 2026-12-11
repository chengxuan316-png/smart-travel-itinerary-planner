"""Shared trips on disk: one SQLite file, every version kept.

Two tables. `trips` holds each trip's current version number and its two
keys; `versions` holds every saved version's plan, who saved it and what
they changed. Old versions are kept because merging an edit made on an old
version needs that version as its base, and because "what changed since
version 7" is how the others find out.

Saving takes the database's write lock first (`write_lock`), then reads the
current version, merges and writes, all in that one transaction. Writers
queue for the lock instead of racing: an earlier version of this was
optimistic (read, merge, compare-and-set, retry up to five times), and with
six people saving at once one of them could lose every retry and get a 409
for edits that merged cleanly. The lock is SQLite's own, on the file, so it
holds across workers too. Readers are not blocked (WAL).

Python's own sqlite3: one file, no server, no new dependency.
"""

import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
    id          TEXT PRIMARY KEY,
    edit_key    TEXT NOT NULL,
    view_key    TEXT NOT NULL,
    version     INTEGER NOT NULL,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    trip_id     TEXT NOT NULL REFERENCES trips(id),
    version     INTEGER NOT NULL,
    plan        TEXT NOT NULL,
    author      TEXT NOT NULL,
    changes     TEXT NOT NULL,
    created_at  REAL NOT NULL,
    PRIMARY KEY (trip_id, version)
);
"""


@dataclass
class Trip:
    id: str
    edit_key: str
    view_key: str
    version: int
    updated_at: float


@dataclass
class Version:
    version: int
    plan: dict
    author: str
    changes: List[str]
    created_at: float


_held = threading.local()


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    held = getattr(_held, "connection", None)
    if held is not None:
        # inside write_lock: every read and write goes through its transaction
        yield held
        return
    with _open() as connection:
        yield connection


@contextmanager
def _open() -> Iterator[sqlite3.Connection]:
    path = Path(settings.trips_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: transactions are begun explicitly, so a save's
    # read and write sit in one BEGIN IMMEDIATE.
    connection = sqlite3.connect(path, timeout=5.0, isolation_level=None)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA)
        yield connection
    finally:
        connection.close()


@contextmanager
def write_lock() -> Iterator[None]:
    """Hold the database's write lock for the block: reads inside see the latest
    committed state and nobody else can write until the block ends. Waits up to
    the connection timeout for the lock; raises sqlite3.OperationalError after."""
    with _open() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _held.connection = connection
        try:
            yield
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        finally:
            _held.connection = None


def create(plan: dict, author: str, changes: List[str]) -> Trip:
    now = time.time()
    trip = Trip(
        id=secrets.token_urlsafe(9),
        edit_key=secrets.token_urlsafe(18),
        view_key=secrets.token_urlsafe(18),
        version=1,
        updated_at=now,
    )
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO trips VALUES (?, ?, ?, 1, ?, ?)",
            (trip.id, trip.edit_key, trip.view_key, now, now),
        )
        db.execute(
            "INSERT INTO versions VALUES (?, 1, ?, ?, ?, ?)",
            (trip.id, json.dumps(plan), author, json.dumps(changes), now),
        )
        db.execute("COMMIT")
    return trip


def get(trip_id: str) -> Optional[Trip]:
    with _connect() as db:
        row = db.execute(
            "SELECT id, edit_key, view_key, version, updated_at FROM trips WHERE id = ?", (trip_id,)
        ).fetchone()
    return Trip(*row) if row else None


def version(trip_id: str, number: int) -> Optional[Version]:
    with _connect() as db:
        row = db.execute(
            "SELECT version, plan, author, changes, created_at FROM versions WHERE trip_id = ? AND version = ?",
            (trip_id, number),
        ).fetchone()
    return _version(row) if row else None


def since(trip_id: str, number: int) -> List[Version]:
    """Every version saved after `number`, oldest first."""
    with _connect() as db:
        rows = db.execute(
            "SELECT version, plan, author, changes, created_at FROM versions "
            "WHERE trip_id = ? AND version > ? ORDER BY version",
            (trip_id, number),
        ).fetchall()
    return [_version(row) for row in rows]


def save_if_current(trip_id: str, expected: int, plan: dict, author: str, changes: List[str]) -> Optional[int]:
    """Write the next version only if the trip is still at `expected`.

    Returns the new version number, or None if someone saved first.
    """
    now = time.time()
    locked = getattr(_held, "connection", None) is not None
    with _connect() as db:
        if not locked:
            db.execute("BEGIN IMMEDIATE")  # takes the write lock before reading
        row = db.execute("SELECT version FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if row is None or row[0] != expected:
            if not locked:
                db.execute("ROLLBACK")
            return None
        new = expected + 1
        db.execute(
            "INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?)",
            (trip_id, new, json.dumps(plan), author, json.dumps(changes), now),
        )
        db.execute("UPDATE trips SET version = ?, updated_at = ? WHERE id = ?", (new, now, trip_id))
        if not locked:
            db.execute("COMMIT")
    return new


def _version(row) -> Version:
    number, plan, author, changes, created_at = row
    return Version(number, json.loads(plan), author, json.loads(changes), created_at)
