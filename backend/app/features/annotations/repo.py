"""Highlights and underlines with their notes."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import sqlite3

from app.core.ids import new_id


class AnnotationRepo:
    """Highlights and underlines, each with an optional note. One annotation can span several blocks and pages."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        return {**dict(r), "anchors": json.loads(r["anchors"])}

    def list(self, pdf_id: str) -> list[dict]:
        """In reading order: by the page and height where each one starts."""
        rows = self.con.execute("SELECT * FROM annotations WHERE pdf_id = ? ORDER BY page, top, rowid", (pdf_id,))
        return [self._row(r) for r in rows]

    def get(self, annotation_id: str) -> dict | None:
        row = self.con.execute("SELECT * FROM annotations WHERE id = ?", (annotation_id,)).fetchone()
        return self._row(row) if row else None

    def create(self, pdf_id: str, fields: dict) -> dict:
        """Add an annotation from {kind, color, note, quote, anchors}. It sorts by its topmost rect on its first page."""
        anchors = fields["anchors"]
        page = min(a["page"] for a in anchors)
        top = min(r[1] for a in anchors if a["page"] == page for r in a["rects"])
        annotation_id = new_id()
        self.con.execute(
            "INSERT INTO annotations (id, pdf_id, kind, color, note, quote, anchors, page, top) "
            "VALUES (:id, :pdf_id, :kind, :color, :note, :quote, :anchors, :page, :top)",
            {**fields, "id": annotation_id, "pdf_id": pdf_id, "anchors": json.dumps(anchors), "page": page, "top": top},
        )
        return self.get(annotation_id)

    def update(self, annotation_id: str, fields: dict) -> None:
        """Set any of kind, color and note."""
        for name in ("kind", "color", "note"):  # fixed column names, never user input, in the SQL
            if name in fields:
                self.con.execute(f"UPDATE annotations SET {name} = ? WHERE id = ?", (fields[name], annotation_id))

    def delete(self, annotation_id: str) -> None:
        self.con.execute("DELETE FROM annotations WHERE id = ?", (annotation_id,))
