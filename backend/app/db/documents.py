"""Documents (PDFs, images stored as PDFs) and the blocks docling found in them."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import sqlite3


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
            "INSERT INTO pdfs (project_id, name, pages, created) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            (project_id, name, pages),
        )
        return self.get(cur.lastrowid)

    def ids(self, project_id: int) -> list[int]:
        return [r[0] for r in self.con.execute("SELECT id FROM pdfs WHERE project_id = ?", (project_id,))]

    def rename(self, pdf_id: int, name: str) -> None:
        self.con.execute("UPDATE pdfs SET name = ? WHERE id = ?", (name, pdf_id))

    def delete(self, pdf_id: int) -> None:
        """Delete the PDF row, its blocks, annotations, search chunks, extractions and the questions asked of it alone
        (and chats that leaves empty). The file on disk is the caller's to remove, after commit."""
        self.con.execute("DELETE FROM extractions WHERE pdf_id = ?", (pdf_id,))
        self.con.execute("DELETE FROM chunks WHERE pdf_id = ?", (pdf_id,))
        self.con.execute("DELETE FROM asks WHERE pdf_id = ?", (pdf_id,))  # asked of this document alone
        self.con.execute(
            "DELETE FROM sessions WHERE NOT EXISTS (SELECT 1 FROM asks a WHERE a.session_id = sessions.id)"
        )  # left empty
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

    def restart(self, pdf_id: int) -> None:
        """Segment the PDF again from page 1. Its blocks stay until each page's new ones replace them."""
        self.con.execute("UPDATE pdfs SET done = 0, error = NULL WHERE id = ?", (pdf_id,))


class BlockRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self, pdf_id: int, after_page: int = 0, lines: bool = False) -> list[dict]:
        """The PDF's blocks on pages after `after_page`, in page and reading order; with `lines` for the extractor
        (the reader never draws them)."""
        rows = self.con.execute(
            f"SELECT id, page, label, text, box, cells{', lines' if lines else ''} FROM blocks"
            " WHERE pdf_id = ? AND page > ? ORDER BY page, rowid",
            (pdf_id, after_page),
        )
        return [_block(r) for r in rows]

    def get_many(self, ids: list[str]) -> dict[str, dict]:
        """Blocks by id, from any PDFs; ids that don't exist are left out."""
        if not ids:
            return {}
        rows = self.con.execute(
            f"SELECT id, page, label, text, box, cells FROM blocks WHERE id IN ({','.join('?' * len(ids))})", ids
        )
        return {r["id"]: _block(r) for r in rows}

    def with_lines(self, ids: list[str]) -> dict[str, dict]:
        """Blocks by id, as `get_many` gives them plus their `lines` when they have some: kept out of the reader's
        blocks, which never draw them."""
        if not ids:
            return {}
        rows = self.con.execute(
            f"SELECT id, page, label, text, box, cells, lines FROM blocks WHERE id IN ({','.join('?' * len(ids))})", ids
        )
        return {r["id"]: _block(r) for r in rows}

    def save_pages(self, pdf_id: int, start: int, end: int, blocks: list[dict]) -> None:
        """Make `blocks` the blocks of pages start..end: any left from an earlier segmenting of them go."""
        self.con.execute("DELETE FROM blocks WHERE pdf_id = ? AND page BETWEEN ? AND ?", (pdf_id, start, end))
        self.save(pdf_id, blocks)

    def save(self, pdf_id: int, blocks: list[dict]) -> None:
        """Insert blocks of the form {id, page, label, text, box} (tables also `cells`, some blocks `lines`), replacing
        any with the same id."""
        self.con.executemany(
            "INSERT OR REPLACE INTO blocks (id, pdf_id, page, label, text, box, cells, lines)"
            " VALUES (:id, :pdf_id, :page, :label, :text, :box, :cells, :lines)",
            [
                {
                    **b,
                    "pdf_id": pdf_id,
                    "box": json.dumps(b["box"]),
                    "cells": json.dumps(b["cells"]) if "cells" in b else None,
                    "lines": json.dumps(b["lines"]) if b.get("lines") else None,
                }
                for b in blocks
            ],
        )


def _block(row: sqlite3.Row) -> dict:
    """A stored block as the API gives it: `cells` only on tables, `lines` only when asked for and kept."""
    block = {k: row[k] for k in ("id", "page", "label", "text")} | {"box": json.loads(row["box"])}
    columns = row.keys()  # (`key in row` would look among the values)
    for key in ("cells", "lines"):
        if key in columns and row[key] is not None:
            block[key] = json.loads(row[key])
    return block
