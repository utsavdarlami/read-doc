"""Documents (PDFs, images stored as PDFs) and the blocks docling found in them."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import sqlite3

from app.core.ids import new_id


class PdfRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self, project_id: str) -> list[dict]:
        rows = self.con.execute("SELECT * FROM pdfs WHERE project_id = ? ORDER BY rowid", (project_id,))
        return [dict(r) for r in rows]

    def get(self, pdf_id: str) -> dict | None:
        row = self.con.execute("SELECT * FROM pdfs WHERE id = ?", (pdf_id,)).fetchone()
        return dict(row) if row else None

    def create(self, project_id: str, name: str, pages: int) -> dict:
        pdf_id = new_id()
        self.con.execute(
            "INSERT INTO pdfs (id, project_id, name, pages, created) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)",
            (pdf_id, project_id, name, pages),
        )
        return self.get(pdf_id)

    def copy(self, pdf_id: str, project_id: str, schema_id: str | None = None) -> str:
        """A copy of a parsed document in another project, with its blocks and search chunks, so nothing has to be parsed
        or embedded again. Not its notes, questions or extracted values. `schema_id`: the schema Extract shows
        for it at first. Returns the copy's id; its file is the caller's to make."""
        new = new_id()
        ids = {"old": pdf_id, "new": new, "project": project_id, "schema": schema_id}
        self.con.execute(
            "INSERT INTO pdfs (id, project_id, name, pages, done, created, schema_id)"
            " SELECT :new, :project, name, pages, done, CURRENT_TIMESTAMP, :schema FROM pdfs WHERE id = :old",
            ids,
        )
        self.con.execute(  # a block's id starts with its document's: "pdf:page:index"
            "INSERT INTO blocks (id, pdf_id, page, label, text, box, cells, lines)"
            " SELECT :new || substr(id, instr(id, ':')), :new, page, label, text, box, cells, lines"
            " FROM blocks WHERE pdf_id = :old ORDER BY page, rowid",
            ids,
        )
        self.con.execute(
            "INSERT INTO chunks (pdf_id, page, top, block_ids, text, hash, model, vec)"
            """ SELECT :new, page, top, replace(block_ids, '"' || :old || ':', '"' || :new || ':'), text, hash, model, vec"""
            " FROM chunks WHERE pdf_id = :old ORDER BY id",
            ids,
        )
        return new

    def ids(self, project_id: str) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT id FROM pdfs WHERE project_id = ?", (project_id,))]

    def rename(self, pdf_id: str, name: str) -> None:
        self.con.execute("UPDATE pdfs SET name = ? WHERE id = ?", (name, pdf_id))

    def delete(self, pdf_id: str) -> None:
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
        self.con.execute("DELETE FROM samples WHERE pdf_id = ?", (pdf_id,))  # guests keep the copies they have
        self.con.execute("DELETE FROM pdfs WHERE id = ?", (pdf_id,))

    def unfinished(self) -> list[int]:
        """Ids of PDFs whose segmentation stopped part-way without an error, e.g. because the server restarted."""
        return [r[0] for r in self.con.execute("SELECT id FROM pdfs WHERE done < pages AND error IS NULL")]

    def count_unfinished(self, user_id: str) -> int:
        """How many of the user's documents are waiting or being segmented."""
        return self.con.execute(
            "SELECT COUNT(*) FROM pdfs d JOIN projects p ON p.id = d.project_id"
            " WHERE p.user_id = ? AND d.done < d.pages AND d.error IS NULL",
            (user_id,),
        ).fetchone()[0]

    def up_next(self, pdf_id: str, limit: int) -> list[dict]:
        """The documents to segment now for the owner of `pdf_id`: their `limit` oldest unfinished ones."""
        rows = self.con.execute(
            "SELECT d.* FROM pdfs d JOIN projects p ON p.id = d.project_id"
            " WHERE p.user_id IS (SELECT o.user_id FROM projects o JOIN pdfs x ON x.project_id = o.id WHERE x.id = ?)"
            " AND d.done < d.pages AND d.error IS NULL ORDER BY d.rowid LIMIT ?",
            (pdf_id, limit),
        )
        return [dict(r) for r in rows]

    def owned_by(self, user_id: str) -> list[str]:
        """Ids of all the user's documents."""
        rows = self.con.execute(
            "SELECT d.id FROM pdfs d JOIN projects p ON p.id = d.project_id WHERE p.user_id = ?", (user_id,)
        )
        return [r[0] for r in rows]

    def owners(self) -> list[tuple[str, str]]:
        """(user id, document id) for every document."""
        rows = self.con.execute("SELECT p.user_id, d.id FROM pdfs d JOIN projects p ON p.id = d.project_id")
        return [tuple(r) for r in rows]

    def suspended(self, pdf_id: str) -> bool:
        """Whether the document's owner is suspended: nothing is done for it until they're back."""
        row = self.con.execute(
            "SELECT 1 FROM pdfs d JOIN projects p ON p.id = d.project_id JOIN users u ON u.id = p.user_id"
            " WHERE d.id = ? AND u.suspended IS NOT NULL",
            (pdf_id,),
        ).fetchone()
        return row is not None

    def set_done(self, pdf_id: str, done: int) -> None:
        self.con.execute("UPDATE pdfs SET done = ? WHERE id = ?", (done, pdf_id))

    def set_error(self, pdf_id: str, error: str | None) -> None:
        self.con.execute("UPDATE pdfs SET error = ? WHERE id = ?", (error, pdf_id))

    def restart(self, pdf_id: str) -> None:
        """Segment the PDF again from page 1. Its blocks stay until each page's new ones replace them."""
        self.con.execute("UPDATE pdfs SET done = 0, error = NULL WHERE id = ?", (pdf_id,))


class BlockRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self, pdf_id: str, after_page: int = 0, lines: bool = False) -> list[dict]:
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

    def with_lines(self, pdf_id: str, ids: list[str]) -> dict[str, dict]:
        """The document's blocks by id, as `get_many` gives them plus their `lines` when they have some: kept out of the reader's
        blocks, which never draw them."""
        if not ids:
            return {}
        rows = self.con.execute(
            "SELECT id, page, label, text, box, cells, lines FROM blocks"
            f" WHERE pdf_id = ? AND id IN ({','.join('?' * len(ids))})",
            [pdf_id, *ids],
        )
        return {r["id"]: _block(r) for r in rows}

    def save_pages(self, pdf_id: str, start: int, end: int, blocks: list[dict]) -> None:
        """Make `blocks` the blocks of pages start..end: any left from an earlier segmenting of them go."""
        self.con.execute("DELETE FROM blocks WHERE pdf_id = ? AND page BETWEEN ? AND ?", (pdf_id, start, end))
        self.save(pdf_id, blocks)

    def save(self, pdf_id: str, blocks: list[dict]) -> None:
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
