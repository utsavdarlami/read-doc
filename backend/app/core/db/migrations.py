"""Upgrades for libraries made by older versions. Each step checks whether it is needed, so all run on every start."""

import json
import logging
import os
import re
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.core.db.schema import SCHEMA
from app.core.ids import new_id
from app.limits import GUEST_STORAGE_MB, PAGES_MONTH, STORAGE_MB

log = logging.getLogger(__name__)


def _chat_title(q: str, limit: int = 80) -> str:
    """A chat's title as chats_from_asks made them: the first question on one line, cut at a word near `limit`.
    A copy, not features/ask's, so this step stays as it ran whatever the app does later."""
    q = " ".join(q.split())
    return q if len(q) <= limit else q[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def add_autoincrement(con: sqlite3.Connection, table: str) -> None:
    """Rebuilds `table` if it was made before its id had AUTOINCREMENT, keeping every row and id."""
    row = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    if row is None or "AUTOINCREMENT" in row[0] or "id INTEGER PRIMARY KEY" not in row[0]:
        return  # already done, or the table has random ids (random_ids)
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


def add_user_status(con: sqlite3.Connection) -> None:
    """Gives users `suspended` and `seen` if they were made before those existed."""
    with con:
        for column in ("suspended", "seen"):  # fixed names, never user input
            if column not in _columns(con, "users"):
                con.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT")


def add_page_limit(con: sqlite3.Connection) -> None:
    """Gives users made before `page_limit` existed what new ones get: admins no limit, everyone else the usual one."""
    with con:
        if "page_limit" not in _columns(con, "users"):
            con.execute("ALTER TABLE users ADD COLUMN page_limit INTEGER")
            con.execute("UPDATE users SET page_limit = ? WHERE admin = 0", (PAGES_MONTH,))


def add_guest_until(con: sqlite3.Connection) -> None:
    """Gives users a `guest_until` column if they were made before guests existed; none of them is one."""
    with con:
        if "guest_until" not in _columns(con, "users"):
            con.execute("ALTER TABLE users ADD COLUMN guest_until TEXT")


def add_storage_limit(con: sqlite3.Connection) -> None:
    """Gives users made before `storage_limit` existed what new ones get: admins no limit, guests less than the others."""
    with con:
        if "storage_limit" not in _columns(con, "users"):
            con.execute("ALTER TABLE users ADD COLUMN storage_limit INTEGER")
            con.execute(
                "UPDATE users SET storage_limit = CASE WHEN guest_until IS NULL THEN ? ELSE ? END WHERE admin = 0",
                (STORAGE_MB, GUEST_STORAGE_MB),
            )


def add_sample_project(con: sqlite3.Connection) -> None:
    """Gives samples a `project` column if they were made when all went in one project."""
    with con:
        if "project" not in _columns(con, "samples"):
            con.execute("ALTER TABLE samples ADD COLUMN project TEXT NOT NULL DEFAULT 'Samples'")


def add_sample_schemas(con: sqlite3.Connection) -> None:
    """Gives samples and documents the columns for a schema that fits, if they were made before those existed."""
    with con:
        if "example" not in _columns(con, "samples"):
            con.execute("ALTER TABLE samples ADD COLUMN example TEXT")
        if "schema_id" not in _columns(con, "pdfs"):
            con.execute("ALTER TABLE pdfs ADD COLUMN schema_id TEXT")


# Tables rebuilt by random_ids, in an order where each one's references are already filled.
REBUILT = ("projects", "pdfs", "blocks", "annotations", "chunks", "sessions", "asks", "schemas", "extractions")


def random_ids(con: sqlite3.Connection, pdf_path: Callable[[object], Path], backup: Path) -> None:
    """Gives projects, documents and annotations random ids (app/core/ids.py) in place of counted ones, which told anyone
    how many there were and which came next. A block id ("pdf:page:index") starts with its document's id, so block
    ids change too, everywhere they are kept: annotations' anchors, search chunks, saved Ask results and extracted
    values. Each PDF file takes its document's new id. The database is copied to `backup` first.

    Runs once: when projects still have INTEGER ids. All or nothing: one transaction, and the files are renamed only
    after it commits (until then the new names are extra hard links)."""
    if _id_type(con, "projects") != "INTEGER":
        return
    con.backup(dest := sqlite3.connect(backup))
    dest.close()
    rows = {t: [dict(r) for r in con.execute(f"SELECT * FROM {t}")] for t in REBUILT}  # fixed names only
    ids = _Renumbering(rows)
    for table, transform in ids.transforms().items():
        rows[table] = [transform(r) for r in rows[table]]

    linked = []
    con.execute("PRAGMA foreign_keys = OFF")  # can't change inside a transaction; the check at the end stands in
    isolation, con.isolation_level = con.isolation_level, None  # explicit BEGIN/COMMIT: the DDL must roll back too
    try:
        con.execute("BEGIN")
        for name in ("chunks_ai", "chunks_ad"):
            con.execute(f"DROP TRIGGER IF EXISTS {name}")
        con.execute("DROP TABLE IF EXISTS chunks_fts")
        for table in reversed(REBUILT):
            con.execute(f"DROP TABLE {table}")
        for statement in _statements(SCHEMA):
            con.execute(statement)
        con.execute("CREATE INDEX IF NOT EXISTS asks_session ON asks(session_id, created)")  # from add_sessions
        for table in REBUILT:
            _insert(con, table, rows[table])
        con.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('rebuild')")
        con.execute("DELETE FROM sqlite_sequence WHERE name IN ('projects', 'pdfs', 'annotations')")
        if broken := con.execute("PRAGMA foreign_key_check").fetchall():
            raise sqlite3.IntegrityError(f"giving random ids broke references: {[tuple(r) for r in broken[:5]]}")
        for old, new in ids.pdfs.items():
            if pdf_path(old).exists():
                os.link(pdf_path(old), pdf_path(new))
                linked.append((old, new))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        for _, new in linked:
            pdf_path(new).unlink(missing_ok=True)
        raise
    finally:
        con.isolation_level = isolation
        con.execute("PRAGMA foreign_keys = ON")
    for old, _ in linked:
        pdf_path(old).unlink()
    log.info(
        "gave random ids to %s projects, %s documents and %s annotations; the old database is at %s",
        len(ids.projects),
        len(ids.pdfs),
        len(ids.annotations),
        backup,
    )


class _Renumbering:
    """Old counted ids to new random ones, and how each rebuilt table's rows change. An id that points at something
    already deleted (a saved search result's document) becomes its digits as text, which matches nothing.

    Old ids are looked up as text: tables made after the switch to TEXT columns (a chat added to an old library)
    hold them as "1", older tables as 1."""

    def __init__(self, rows: dict[str, list[dict]]):
        self.projects = {str(r["id"]): new_id() for r in rows["projects"]}
        self.pdfs = {str(r["id"]): new_id() for r in rows["pdfs"]}
        self.annotations = {str(r["id"]): new_id() for r in rows["annotations"]}

    def project(self, old):
        return None if old is None else self.projects.get(str(old), str(old))

    def pdf(self, old):
        return None if old is None else self.pdfs.get(str(old), str(old))

    def block(self, old: str | None) -> str | None:
        """ "6:3:2" -> "<new id of 6>:3:2"; a block of a document that is gone keeps its id."""
        if not old:
            return old
        head, _, rest = old.partition(":")
        return f"{self.pdfs[head]}:{rest}" if head in self.pdfs else old

    def sources(self, value):
        """An extraction result or edits with every source's `block` renamed. Only `block` keys: values' text can
        look like a block id ("10:30:00")."""
        if isinstance(value, list):
            return [self.sources(v) for v in value]
        if isinstance(value, dict):
            return {
                k: self.block(v) if k == "block" and isinstance(v, str) else self.sources(v) for k, v in value.items()
            }
        return value

    def asked(self, result: dict) -> dict:
        """A saved Ask result: its passages' documents and blocks, and the documents it couldn't search."""
        for p in result.get("results", []):
            p["pdf_id"] = self.pdf(p.get("pdf_id"))
            p["block_ids"] = [self.block(b) for b in p.get("block_ids", [])]
        result["unindexed"] = [self.pdf(i) for i in result.get("unindexed", [])]
        return result

    def transforms(self) -> dict[str, Callable[[dict], dict]]:
        def js(text, change):
            return None if text is None else json.dumps(change(json.loads(text)))

        def anchors(items):
            return [{**a, "block_id": self.block(a.get("block_id"))} for a in items]

        return {
            "projects": lambda r: {**r, "id": self.project(r["id"]), "user_id": None},
            "pdfs": lambda r: {**r, "id": self.pdf(r["id"]), "project_id": self.project(r["project_id"])},
            "blocks": lambda r: {**r, "id": self.block(r["id"]), "pdf_id": self.pdf(r["pdf_id"])},
            "annotations": lambda r: {
                **r,
                "id": self.annotations[str(r["id"])],
                "pdf_id": self.pdf(r["pdf_id"]),
                "anchors": js(r["anchors"], anchors),
            },
            "chunks": lambda r: {
                **r,
                "pdf_id": self.pdf(r["pdf_id"]),
                "block_ids": js(r["block_ids"], lambda b: [self.block(x) for x in b]),
            },
            "sessions": lambda r: {**r, "project_id": self.project(r["project_id"])},
            "asks": lambda r: {
                **r,
                "project_id": self.project(r["project_id"]),
                "pdf_id": self.pdf(r["pdf_id"]),
                "result": js(r["result"], self.asked),
            },
            "schemas": lambda r: {**r, "project_id": self.project(r["project_id"])},
            "extractions": lambda r: {
                **r,
                "pdf_id": self.pdf(r["pdf_id"]),
                "result": js(r["result"], self.sources),
                "edits": js(r["edits"], self.sources),
            },
        }


def _insert(con: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    columns = list(rows[0])  # column names from the database itself, never user input
    con.executemany(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(':' + c for c in columns)})",
        rows,
    )


def _statements(script: str) -> list[str]:
    """A script's statements, one by one: executescript would commit the transaction they must run in."""
    out, buf = [], ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    return out


def _id_type(con: sqlite3.Connection, table: str) -> str | None:
    return next((r[2].upper() for r in con.execute(f"PRAGMA table_info({table})") if r[1] == "id"), None)


def _gather_into_one_chat(con: sqlite3.Connection, project_id: int) -> None:
    first, created, active = con.execute(
        "SELECT (SELECT q FROM asks WHERE project_id = ?1 AND session_id IS NULL ORDER BY created, rowid LIMIT 1),"
        " MIN(created), MAX(searched) FROM asks WHERE project_id = ?1 AND session_id IS NULL",
        (project_id,),
    ).fetchone()
    session_id = str(uuid.uuid4())
    con.execute(
        "INSERT INTO sessions (id, project_id, title, created, active) VALUES (?, ?, ?, ?, ?)",
        (session_id, project_id, _chat_title(first), created, active),
    )
    con.execute("UPDATE asks SET session_id = ? WHERE project_id = ? AND session_id IS NULL", (session_id, project_id))


def _columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
