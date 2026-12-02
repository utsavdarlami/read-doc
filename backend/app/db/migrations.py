"""Upgrades for libraries made by older versions. Each step checks whether it is needed, so all run on every start."""

import re
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.db.chats import SessionRepo


def add_autoincrement(con: sqlite3.Connection, table: str) -> None:
    """Rebuilds `table` if it was made before its id had AUTOINCREMENT, keeping every row and id."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    if row is None or "AUTOINCREMENT" in row[0]:
        return
    ddl, renamed = re.subn(rf'^CREATE TABLE "?{table}"? \(', f"CREATE TABLE {table}_new (", row[0])
    ddl, keyed = re.subn(r"\bid INTEGER PRIMARY KEY\b", "id INTEGER PRIMARY KEY AUTOINCREMENT", ddl, count=1)
    if not (renamed and keyed):
        raise RuntimeError(f"can't add AUTOINCREMENT to {table}: unexpected schema {row[0]!r}")
    con.execute("PRAGMA foreign_keys = OFF")  # other tables point at this one while it is swapped
    try:
        with con:  # fixed table names only, never user input, in the SQL
            con.execute(ddl)
            con.execute(f"INSERT INTO {table}_new SELECT * FROM {table}")
            con.execute(f"DROP TABLE {table}")
            con.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError(f"rebuilding {table} broke a reference")
    finally:
        con.execute("PRAGMA foreign_keys = ON")


def add_created(con: sqlite3.Connection, pdf_path: Callable[[int], Path]) -> None:
    """Adds `created` to projects and pdfs made before it existed. Old PDFs take their file's modified time, old
    projects their first PDF's, so the home page's "last activity" is right for them too."""
    with con:
        for table in ("projects", "pdfs"):  # fixed names, never user input
            if "created" not in _columns(con, table):
                con.execute(f"ALTER TABLE {table} ADD COLUMN created TEXT")
        for (pdf_id,) in con.execute("SELECT id FROM pdfs WHERE created IS NULL").fetchall():
            path = pdf_path(pdf_id)
            if path.exists():
                when = datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%d %H:%M:%S")
                con.execute("UPDATE pdfs SET created = ? WHERE id = ?", (when, pdf_id))
        con.execute(
            "UPDATE projects SET created = (SELECT MIN(created) FROM pdfs WHERE project_id = projects.id)"
            " WHERE created IS NULL"
        )


def add_sessions(con: sqlite3.Connection) -> None:
    """Gives asks a session_id if they were made before chats existed, and puts each project's earlier questions in
    one chat, titled after its first question."""
    with con:
        if "session_id" not in _columns(con, "asks"):
            con.execute("ALTER TABLE asks ADD COLUMN session_id TEXT REFERENCES sessions(id)")
        orphaned = con.execute("SELECT DISTINCT project_id FROM asks WHERE session_id IS NULL").fetchall()
        for (project_id,) in orphaned:
            _gather_into_one_chat(con, project_id)
        con.execute("CREATE INDEX IF NOT EXISTS asks_session ON asks(session_id, created)")


def add_block_cells(con: sqlite3.Connection) -> None:
    """Gives blocks a `cells` column (table structure) if they were made before it existed. Old tables keep no
    cells and no text until their document is segmented again."""
    with con:
        if "cells" not in _columns(con, "blocks"):
            con.execute("ALTER TABLE blocks ADD COLUMN cells TEXT")


def add_block_lines(con: sqlite3.Connection) -> None:
    """Gives blocks a `lines` column (where each line or word of a block is) if they were made before it existed.
    Old blocks keep none until their document is segmented again; a value in them is shown as its whole block."""
    with con:
        if "lines" not in _columns(con, "blocks"):
            con.execute("ALTER TABLE blocks ADD COLUMN lines TEXT")


def _gather_into_one_chat(con: sqlite3.Connection, project_id: int) -> None:
    first, created, active = con.execute(
        "SELECT (SELECT q FROM asks WHERE project_id = ?1 AND session_id IS NULL ORDER BY created, rowid LIMIT 1),"
        " MIN(created), MAX(searched) FROM asks WHERE project_id = ?1 AND session_id IS NULL",
        (project_id,),
    ).fetchone()
    session_id = str(uuid.uuid4())
    con.execute(
        "INSERT INTO sessions (id, project_id, title, created, active) VALUES (?, ?, ?, ?, ?)",
        (session_id, project_id, SessionRepo.title_of(first), created, active),
    )
    con.execute("UPDATE asks SET session_id = ? WHERE project_id = ? AND session_id IS NULL", (session_id, project_id))


def _columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
