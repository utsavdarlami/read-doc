"""Projects: named groups of documents."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import sqlite3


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
        """Delete the project row, its chats and its schemas; delete its PDFs first (PdfRepo.delete, which also
        deletes their extractions), or the foreign key refuses."""
        self.con.execute("DELETE FROM schemas WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM asks WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM sessions WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM projects WHERE id = ?", (project_id,))
