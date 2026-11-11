"""Storage: a SQLite database plus a folder of PDFs, with one repository class per table.

Repositories wrap a connection and never commit on their own. Callers group writes in a
transaction with `with con:`, so related writes (a chunk's blocks and the PDF's progress) land together.
"""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pdfs (
  id INTEGER PRIMARY KEY,
  project_id INTEGER NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  pages INTEGER NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,  -- segmented pages 1..done
  error TEXT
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
  id INTEGER PRIMARY KEY,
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
"""


class Library:
    """Everything stored on disk: `dir/library.db` and `dir/pdfs/{id}.pdf`."""

    def __init__(self, dir: Path):
        self.dir = dir

    def init(self) -> None:
        (self.dir / "pdfs").mkdir(parents=True, exist_ok=True)
        con = self.connect()
        try:
            con.execute("PRAGMA journal_mode = WAL")  # readers poll while the segmenter writes
            con.executescript(SCHEMA)
        finally:
            con.close()

    def connect(self) -> sqlite3.Connection:
        # check_same_thread=False: FastAPI may open a request's connection on one worker thread and use it
        # on another. Each connection is still used by one request or one segmenter at a time.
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
        return [dict(r) for r in self.con.execute("SELECT * FROM projects ORDER BY id")]

    def get(self, project_id: int) -> dict | None:
        row = self.con.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None

    def create(self, name: str) -> dict:
        cur = self.con.execute("INSERT INTO projects (name) VALUES (?)", (name,))
        return {"id": cur.lastrowid, "name": name}

    def rename(self, project_id: int, name: str) -> None:
        self.con.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))

    def delete(self, project_id: int) -> None:
        """Delete the project row; delete its PDFs first (PdfRepo.delete), or the foreign key refuses."""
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
            "INSERT INTO pdfs (project_id, name, pages) VALUES (?, ?, ?)", (project_id, name, pages)
        )
        return {"id": cur.lastrowid, "project_id": project_id, "name": name, "pages": pages, "done": 0, "error": None}

    def ids(self, project_id: int) -> list[int]:
        return [r[0] for r in self.con.execute("SELECT id FROM pdfs WHERE project_id = ?", (project_id,))]

    def rename(self, pdf_id: int, name: str) -> None:
        self.con.execute("UPDATE pdfs SET name = ? WHERE id = ?", (name, pdf_id))

    def delete(self, pdf_id: int) -> None:
        """Delete the PDF row, its blocks and annotations. The file on disk is the caller's to remove, after commit."""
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

    def create(self, pdf_id: int, kind: str, color: str, note: str, quote: str, anchors: list[dict]) -> dict:
        page = min(a["page"] for a in anchors)
        top = min(r[1] for a in anchors if a["page"] == page for r in a["rects"])
        cur = self.con.execute(
            "INSERT INTO annotations (pdf_id, kind, color, note, quote, anchors, page, top) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pdf_id, kind, color, note, quote, json.dumps(anchors), page, top),
        )
        return self.get(cur.lastrowid)

    def update(self, annotation_id: int, fields: dict) -> None:
        """Set any of kind, color and note."""
        for name in ("kind", "color", "note"):  # fixed column names, never user input, in the SQL
            if name in fields:
                self.con.execute(f"UPDATE annotations SET {name} = ? WHERE id = ?", (fields[name], annotation_id))

    def delete(self, annotation_id: int) -> None:
        self.con.execute("DELETE FROM annotations WHERE id = ?", (annotation_id,))
