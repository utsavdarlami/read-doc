"""Storage: a SQLite database plus a folder of PDFs, with one repository class per table.

Repositories wrap a connection and never commit on their own. Callers group writes in a
transaction with `with con:`, so related writes (a chunk's blocks and the PDF's progress) land together.
"""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import re
import uuid
from datetime import datetime, timezone
import sqlite3
from pathlib import Path

# AUTOINCREMENT on projects, pdfs and annotations: a deleted row's id is never given to a new one. Block ids
# ("pdf:page:index"), file URLs, citations and the client's state all hold these ids, so a reused one would
# silently point them at a different thing.
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created TEXT);  -- UTC 'YYYY-MM-DD HH:MM:SS'
CREATE TABLE IF NOT EXISTS pdfs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  pages INTEGER NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,  -- segmented pages 1..done
  error TEXT,
  created TEXT  -- when it was uploaded, UTC
);
CREATE TABLE IF NOT EXISTS blocks (
  id TEXT PRIMARY KEY,  -- "pdf:page:index", index = reading order within the page
  pdf_id INTEGER NOT NULL REFERENCES pdfs(id),
  page INTEGER NOT NULL,
  label TEXT NOT NULL,
  text TEXT NOT NULL,
  box TEXT NOT NULL  -- JSON [x0, y0, x1, y1], page fractions, top-left origin
);
CREATE INDEX IF NOT EXISTS blocks_pdf ON blocks(pdf_id, page);
CREATE TABLE IF NOT EXISTS annotations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pdf_id INTEGER NOT NULL REFERENCES pdfs(id),
  kind TEXT NOT NULL,  -- highlight | underline
  color TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  quote TEXT NOT NULL DEFAULT '',  -- the selected text, empty for figures and regions
  anchors TEXT NOT NULL,  -- JSON [{page, block_id, rects: [[x0, y0, x1, y1], ...]}], page fractions
  page INTEGER NOT NULL,  -- where it starts (first page, topmost rect), for reading order
  top REAL NOT NULL,
  created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS annotations_pdf ON annotations(pdf_id, page, top);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY,
  pdf_id INTEGER NOT NULL REFERENCES pdfs(id),
  page INTEGER NOT NULL,  -- where it starts, for reading order
  top REAL NOT NULL,
  block_ids TEXT NOT NULL,  -- JSON, in reading order: what a search result cites
  text TEXT NOT NULL,
  hash TEXT NOT NULL,  -- of the text: unchanged text keeps its vector when a document is indexed again
  model TEXT NOT NULL,  -- retrieval.INDEX: embedding model + chunker version; a different one means re-indexing
  vec BLOB NOT NULL  -- float32 embedding, unit length
);
CREATE INDEX IF NOT EXISTS chunks_pdf ON chunks(pdf_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id', tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS sessions (  -- the Ask panel's chats: each a thread of questions, and later the agent's context
  id TEXT PRIMARY KEY,  -- random UUID
  project_id INTEGER NOT NULL REFERENCES projects(id),
  title TEXT NOT NULL,  -- the first question, until renamed
  created TEXT NOT NULL,  -- UTC
  active TEXT NOT NULL  -- the latest question or search in it, UTC: the chat list's order
);
CREATE INDEX IF NOT EXISTS sessions_project ON sessions(project_id, active);
CREATE TABLE IF NOT EXISTS asks (  -- questions asked in the Ask panel, with what search found
  id TEXT PRIMARY KEY,  -- random UUID
  project_id INTEGER NOT NULL REFERENCES projects(id),
  session_id TEXT REFERENCES sessions(id),  -- set for every question; nullable only because older libraries added it
  pdf_id INTEGER REFERENCES pdfs(id),  -- asked of this document only; NULL: of the whole project
  q TEXT NOT NULL,
  result TEXT NOT NULL,  -- JSON: the search response as it was, so an old answer stays put after a re-index
  created TEXT NOT NULL,  -- when it was asked, UTC: the thread's order
  searched TEXT NOT NULL  -- when `result` was found; searching again changes this, not `created`
);
CREATE INDEX IF NOT EXISTS asks_project ON asks(project_id, created);
"""


class Library:
    """Everything stored on disk: `dir/library.db` and `dir/pdfs/{id}.pdf`."""

    def __init__(self, dir: Path):
        self.dir = dir

    def init(self) -> None:
        (self.dir / "pdfs").mkdir(parents=True, exist_ok=True)
        con = self.connect()
        try:
            con.execute("PRAGMA journal_mode = WAL")  # readers poll while the results consumer writes
            for table in ("projects", "pdfs", "annotations"):
                self._autoincrement(con, table)
            con.executescript(SCHEMA)  # creates what's missing, including indexes dropped by a rebuild
            self._add_created(con)
            self._add_sessions(con)
        finally:
            con.close()

    @staticmethod
    def _autoincrement(con: sqlite3.Connection, table: str) -> None:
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

    def _add_created(self, con: sqlite3.Connection) -> None:
        """Adds `created` to projects and pdfs made before it existed. Old PDFs take their file's modified time,
        old projects their first PDF's, so the home page's "last activity" is right for them too."""
        with con:
            for table in ("projects", "pdfs"):  # fixed names, never user input
                if "created" not in {r[1] for r in con.execute(f"PRAGMA table_info({table})")}:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN created TEXT")
            for (pdf_id,) in con.execute("SELECT id FROM pdfs WHERE created IS NULL").fetchall():
                path = self.pdf_path(pdf_id)
                if path.exists():
                    when = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    con.execute("UPDATE pdfs SET created = ? WHERE id = ?", (when, pdf_id))
            con.execute("UPDATE projects SET created = (SELECT MIN(created) FROM pdfs WHERE project_id = projects.id) WHERE created IS NULL")

    @staticmethod
    def _add_sessions(con: sqlite3.Connection) -> None:
        """Gives asks a session_id if they were made before sessions existed, and puts each project's earlier questions
        in one session, titled after its first question."""
        with con:
            if "session_id" not in {r[1] for r in con.execute("PRAGMA table_info(asks)")}:
                con.execute("ALTER TABLE asks ADD COLUMN session_id TEXT REFERENCES sessions(id)")
            for (project_id,) in con.execute("SELECT DISTINCT project_id FROM asks WHERE session_id IS NULL").fetchall():
                first, created, active = con.execute(
                    "SELECT (SELECT q FROM asks WHERE project_id = ?1 AND session_id IS NULL ORDER BY created, rowid LIMIT 1),"
                    " MIN(created), MAX(searched) FROM asks WHERE project_id = ?1 AND session_id IS NULL", (project_id,)).fetchone()
                session_id = str(uuid.uuid4())
                con.execute("INSERT INTO sessions (id, project_id, title, created, active) VALUES (?, ?, ?, ?, ?)",
                            (session_id, project_id, SessionRepo.title_of(first), created, active))
                con.execute("UPDATE asks SET session_id = ? WHERE project_id = ? AND session_id IS NULL", (session_id, project_id))
            con.execute("CREATE INDEX IF NOT EXISTS asks_session ON asks(session_id, created)")

    def connect(self) -> sqlite3.Connection:
        # check_same_thread=False: FastAPI may open a request's connection on one worker thread and use it
        # on another. Each connection is still used by one request or one pipeline task at a time.
        con = sqlite3.connect(self.dir / "library.db", timeout=30, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def pdf_path(self, pdf_id: int) -> Path:
        return self.dir / "pdfs" / f"{pdf_id}.pdf"


class ProjectRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self) -> list[dict]:
        """Every project, with how many documents it holds, how many annotations those have, and `active`: the
        latest of its creation, an upload and an annotation (UTC, or None if none of them has a time)."""
        return [dict(r) for r in self.con.execute(f"{self.SELECT} ORDER BY p.id")]

    # MAX() of several values is NULL if any is, so missing times count as '' and an all-empty result as NULL.
    SELECT = """
        SELECT p.id, p.name, p.created,
          (SELECT COUNT(*) FROM pdfs d WHERE d.project_id = p.id) AS documents,
          (SELECT COUNT(*) FROM annotations a JOIN pdfs d ON d.id = a.pdf_id WHERE d.project_id = p.id) AS notes,
          NULLIF(MAX(COALESCE(p.created, ''),
            COALESCE((SELECT MAX(d.created) FROM pdfs d WHERE d.project_id = p.id), ''),
            COALESCE((SELECT MAX(a.created) FROM annotations a JOIN pdfs d ON d.id = a.pdf_id WHERE d.project_id = p.id), '')
          ), '') AS active
        FROM projects p"""

    def get(self, project_id: int) -> dict | None:
        row = self.con.execute(f"{self.SELECT} WHERE p.id = ?", (project_id,)).fetchone()
        return dict(row) if row else None

    def create(self, name: str) -> dict:
        cur = self.con.execute("INSERT INTO projects (name, created) VALUES (?, CURRENT_TIMESTAMP)", (name,))
        return self.get(cur.lastrowid)

    def rename(self, project_id: int, name: str) -> None:
        self.con.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))

    def delete(self, project_id: int) -> None:
        """Delete the project row and its chats; delete its PDFs first (PdfRepo.delete), or the foreign key refuses."""
        self.con.execute("DELETE FROM asks WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM sessions WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM projects WHERE id = ?", (project_id,))


class PdfRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self, project_id: int) -> list[dict]:
        rows = self.con.execute("SELECT * FROM pdfs WHERE project_id = ? ORDER BY id", (project_id,))
        return [dict(r) for r in rows]

    def get(self, pdf_id: int) -> dict | None:
        row = self.con.execute("SELECT * FROM pdfs WHERE id = ?", (pdf_id,)).fetchone()
        return dict(row) if row else None

    def create(self, project_id: int, name: str, pages: int) -> dict:
        cur = self.con.execute(
            "INSERT INTO pdfs (project_id, name, pages, created) VALUES (?, ?, ?, CURRENT_TIMESTAMP)", (project_id, name, pages)
        )
        return self.get(cur.lastrowid)

    def ids(self, project_id: int) -> list[int]:
        return [r[0] for r in self.con.execute("SELECT id FROM pdfs WHERE project_id = ?", (project_id,))]

    def rename(self, pdf_id: int, name: str) -> None:
        self.con.execute("UPDATE pdfs SET name = ? WHERE id = ?", (name, pdf_id))

    def delete(self, pdf_id: int) -> None:
        """Delete the PDF row, its blocks, annotations, search chunks and the questions asked of it alone (and chats
        that leaves empty). The file on disk is the caller's to remove, after commit."""
        self.con.execute("DELETE FROM chunks WHERE pdf_id = ?", (pdf_id,))
        self.con.execute("DELETE FROM asks WHERE pdf_id = ?", (pdf_id,))  # asked of this document alone
        self.con.execute("DELETE FROM sessions WHERE NOT EXISTS (SELECT 1 FROM asks a WHERE a.session_id = sessions.id)")  # left empty
        self.con.execute("DELETE FROM annotations WHERE pdf_id = ?", (pdf_id,))
        self.con.execute("DELETE FROM blocks WHERE pdf_id = ?", (pdf_id,))
        self.con.execute("DELETE FROM pdfs WHERE id = ?", (pdf_id,))

    def unfinished(self) -> list[int]:
        """Ids of PDFs whose segmentation stopped part-way without an error, e.g. because the server restarted."""
        return [r[0] for r in self.con.execute("SELECT id FROM pdfs WHERE done < pages AND error IS NULL")]

    def set_done(self, pdf_id: int, done: int) -> None:
        self.con.execute("UPDATE pdfs SET done = ? WHERE id = ?", (done, pdf_id))

    def set_error(self, pdf_id: int, error: str | None) -> None:
        self.con.execute("UPDATE pdfs SET error = ? WHERE id = ?", (error, pdf_id))


class BlockRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self, pdf_id: int, after_page: int = 0) -> list[dict]:
        """The PDF's blocks on pages after `after_page`, in page and reading order."""
        rows = self.con.execute(
            "SELECT id, page, label, text, box FROM blocks WHERE pdf_id = ? AND page > ? ORDER BY page, rowid",
            (pdf_id, after_page),
        )
        return [{**dict(r), "box": json.loads(r["box"])} for r in rows]

    def get_many(self, ids: list[str]) -> dict[str, dict]:
        """Blocks by id, from any PDFs; ids that don't exist are left out."""
        if not ids:
            return {}
        rows = self.con.execute(
            f"SELECT id, page, label, text, box FROM blocks WHERE id IN ({','.join('?' * len(ids))})", ids
        )
        return {r["id"]: {**dict(r), "box": json.loads(r["box"])} for r in rows}

    def save(self, pdf_id: int, blocks: list[dict]) -> None:
        """Insert blocks of the form {id, page, label, text, box}, replacing any with the same id."""
        self.con.executemany(
            "INSERT OR REPLACE INTO blocks VALUES (:id, :pdf_id, :page, :label, :text, :box)",
            [{**b, "pdf_id": pdf_id, "box": json.dumps(b["box"])} for b in blocks],
        )


class AnnotationRepo:
    """Highlights and underlines, each with an optional note. One annotation can span several blocks and pages."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        return {**dict(r), "anchors": json.loads(r["anchors"])}

    def list(self, pdf_id: int) -> list[dict]:
        """In reading order: by the page and height where each one starts."""
        rows = self.con.execute("SELECT * FROM annotations WHERE pdf_id = ? ORDER BY page, top, id", (pdf_id,))
        return [self._row(r) for r in rows]

    def get(self, annotation_id: int) -> dict | None:
        row = self.con.execute("SELECT * FROM annotations WHERE id = ?", (annotation_id,)).fetchone()
        return self._row(row) if row else None

    def create(self, pdf_id: int, fields: dict) -> dict:
        """Add an annotation from {kind, color, note, quote, anchors}. It sorts by its topmost rect on its first page."""
        anchors = fields["anchors"]
        page = min(a["page"] for a in anchors)
        top = min(r[1] for a in anchors if a["page"] == page for r in a["rects"])
        cur = self.con.execute(
            "INSERT INTO annotations (pdf_id, kind, color, note, quote, anchors, page, top) "
            "VALUES (:pdf_id, :kind, :color, :note, :quote, :anchors, :page, :top)",
            {**fields, "pdf_id": pdf_id, "anchors": json.dumps(anchors), "page": page, "top": top},
        )
        return self.get(cur.lastrowid)

    def update(self, annotation_id: int, fields: dict) -> None:
        """Set any of kind, color and note."""
        for name in ("kind", "color", "note"):  # fixed column names, never user input, in the SQL
            if name in fields:
                self.con.execute(f"UPDATE annotations SET {name} = ? WHERE id = ?", (fields[name], annotation_id))

    def delete(self, annotation_id: int) -> None:
        self.con.execute("DELETE FROM annotations WHERE id = ?", (annotation_id,))


class ChunkRepo:
    """Search chunks: runs of blocks under one heading, each with an embedding and a keyword index (chunks_fts)."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def vectors_by_hash(self, pdf_id: int, model: str) -> dict[str, bytes]:
        rows = self.con.execute("SELECT hash, vec FROM chunks WHERE pdf_id = ? AND model = ?", (pdf_id, model))
        return {r["hash"]: r["vec"] for r in rows}

    def replace(self, pdf_id: int, model: str, chunks: list[dict]) -> None:
        """Swap the PDF's chunks for `chunks` of the form {page, top, block_ids, text, hash, vec}."""
        self.con.execute("DELETE FROM chunks WHERE pdf_id = ?", (pdf_id,))
        self.con.executemany(
            "INSERT INTO chunks (pdf_id, page, top, block_ids, text, hash, model, vec)"
            " VALUES (:pdf_id, :page, :top, :block_ids, :text, :hash, :model, :vec)",
            [{**c, "pdf_id": pdf_id, "model": model, "block_ids": json.dumps(c["block_ids"])} for c in chunks],
        )

    def _scope(self, project_id: int, pdf_id: int | None) -> tuple[str, tuple]:
        return ("p.project_id = ? AND (? IS NULL OR c.pdf_id = ?)", (project_id, pdf_id, pdf_id))

    def vectors(self, project_id: int, model: str, pdf_id: int | None = None) -> tuple[list[int], list[bytes]]:
        where, args = self._scope(project_id, pdf_id)
        rows = self.con.execute(
            f"SELECT c.id, c.vec FROM chunks c JOIN pdfs p ON p.id = c.pdf_id WHERE {where} AND c.model = ?", (*args, model)
        ).fetchall()
        return [r[0] for r in rows], [r[1] for r in rows]

    def keyword(self, project_id: int, match: str, pdf_id: int | None = None, limit: int = 50) -> list[int]:
        """Chunk ids matching an FTS5 `match` expression, best BM25 first."""
        where, args = self._scope(project_id, pdf_id)
        rows = self.con.execute(
            f"SELECT c.id FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid JOIN pdfs p ON p.id = c.pdf_id"
            f" WHERE chunks_fts MATCH ? AND {where} ORDER BY chunks_fts.rank LIMIT ?",
            (match, *args, limit),
        )
        return [r[0] for r in rows]

    def get_many(self, ids: list[int]) -> dict[int, dict]:
        rows = self.con.execute(
            f"SELECT c.id, c.pdf_id, p.name AS pdf_name, c.page, c.block_ids, c.text FROM chunks c"
            f" JOIN pdfs p ON p.id = c.pdf_id WHERE c.id IN ({','.join('?' * len(ids))})",
            ids,
        )
        return {r["id"]: {**dict(r), "block_ids": json.loads(r["block_ids"])} for r in rows}

    def unindexed(self, model: str, project_id: int | None = None) -> list[int]:
        """Ids of PDFs with no chunks from `model`: still segmenting, failed, not yet indexed, or with no text."""
        rows = self.con.execute(
            "SELECT id FROM pdfs p WHERE (? IS NULL OR project_id = ?)"
            " AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.pdf_id = p.id AND c.model = ?) ORDER BY id",
            (project_id, project_id, model),
        )
        return [r[0] for r in rows]


class AskRepo:
    """Questions in the Ask panel's chats, each with the search response it got. Results keep the text they were found
    with; reading them back marks passages whose document has since been deleted (`gone`) and gives renamed ones
    their current name."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    SELECT = "SELECT a.*, p.name AS pdf_name FROM asks a LEFT JOIN pdfs p ON p.id = a.pdf_id"

    def _rows(self, rows: list[sqlite3.Row]) -> list[dict]:
        asks = [{**dict(r), "result": json.loads(r["result"])} for r in rows]
        ids = {p["pdf_id"] for a in asks for p in a["result"]["results"]}
        names = dict(self.con.execute(f"SELECT id, name FROM pdfs WHERE id IN ({','.join('?' * len(ids))})", list(ids)).fetchall()) if ids else {}
        for a in asks:
            for p in a["result"]["results"]:
                p["gone"] = p["pdf_id"] not in names
                p["pdf_name"] = names.get(p["pdf_id"], p["pdf_name"])
        return asks

    def list(self, session_id: str) -> list[dict]:
        """The chat's questions in the order they were asked."""
        rows = self.con.execute(f"{self.SELECT} WHERE a.session_id = ? ORDER BY a.created, a.rowid", (session_id,))
        return self._rows(rows.fetchall())

    def get(self, ask_id: str) -> dict | None:
        rows = self.con.execute(f"{self.SELECT} WHERE a.id = ?", (ask_id,)).fetchall()
        return self._rows(rows)[0] if rows else None

    def create(self, session: dict, pdf_id: int | None, q: str, result: dict) -> dict:
        """Add a question to `session` (a SessionRepo row) and mark the session active."""
        ask_id = str(uuid.uuid4())
        self.con.execute(
            "INSERT INTO asks (id, project_id, session_id, pdf_id, q, result, created, searched)"
            " VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (ask_id, session["project_id"], session["id"], pdf_id, q, json.dumps(result)),
        )
        SessionRepo(self.con).touch(session["id"])
        return self.get(ask_id)

    def set_result(self, ask_id: str, result: dict) -> None:
        """Replace a question's passages with a new search's; its chat becomes the latest active."""
        self.con.execute("UPDATE asks SET result = ?, searched = CURRENT_TIMESTAMP WHERE id = ?", (json.dumps(result), ask_id))
        self.con.execute("UPDATE sessions SET active = CURRENT_TIMESTAMP WHERE id = (SELECT session_id FROM asks WHERE id = ?)", (ask_id,))


class SessionRepo:
    """The Ask panel's chats. A chat is made with its first question, so none is ever empty."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    SELECT = "SELECT s.*, (SELECT COUNT(*) FROM asks a WHERE a.session_id = s.id) AS asks FROM sessions s"

    @staticmethod
    def title_of(q: str) -> str:
        """A chat's first title: its first question on one line, cut at a word to about 80 characters."""
        q = " ".join(q.split())
        return q if len(q) <= 80 else q[:80].rsplit(" ", 1)[0].rstrip(",.;:") + "…"

    def list(self, project_id: int) -> list[dict]:
        """The project's chats, most recently active first, each with how many questions it holds (`asks`)."""
        rows = self.con.execute(f"{self.SELECT} WHERE s.project_id = ? ORDER BY s.active DESC, s.rowid DESC", (project_id,))
        return [dict(r) for r in rows]

    def get(self, session_id: str) -> dict | None:
        row = self.con.execute(f"{self.SELECT} WHERE s.id = ?", (session_id,)).fetchone()
        return dict(row) if row else None

    def create(self, project_id: int, first_q: str) -> dict:
        session_id = str(uuid.uuid4())
        self.con.execute(
            "INSERT INTO sessions (id, project_id, title, created, active) VALUES (?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (session_id, project_id, self.title_of(first_q)),
        )
        return self.get(session_id)

    def touch(self, session_id: str) -> None:
        self.con.execute("UPDATE sessions SET active = CURRENT_TIMESTAMP WHERE id = ?", (session_id,))

    def rename(self, session_id: str, title: str) -> None:
        self.con.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))

    def delete(self, session_id: str) -> None:
        """Delete the chat and its questions."""
        self.con.execute("DELETE FROM asks WHERE session_id = ?", (session_id,))
        self.con.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
