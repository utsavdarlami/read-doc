"""Projects: named groups of documents."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import sqlite3

from app.core.ids import new_id


class ProjectRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self, user_id: str) -> list[dict]:
        """The user's projects in the order they were made, with how many documents each holds, how many annotations those have,
        and `active`: the latest of its creation, an upload and an annotation (UTC, or None if none has a time)."""
        rows = self.con.execute(f"{self.SELECT} WHERE p.user_id = ? ORDER BY p.rowid", (user_id,))
        return [dict(r) for r in rows]

    # MAX() of several values is NULL if any is, so missing times count as '' and an all-empty result as NULL.
    SELECT = """
        SELECT p.id, p.user_id, p.name, p.created,
          (SELECT COUNT(*) FROM pdfs d WHERE d.project_id = p.id) AS documents,
          (SELECT COUNT(*) FROM annotations a JOIN pdfs d ON d.id = a.pdf_id WHERE d.project_id = p.id) AS notes,
          NULLIF(MAX(COALESCE(p.created, ''),
            COALESCE((SELECT MAX(d.created) FROM pdfs d WHERE d.project_id = p.id), ''),
            COALESCE((SELECT MAX(a.created) FROM annotations a JOIN pdfs d ON d.id = a.pdf_id WHERE d.project_id = p.id), '')
          ), '') AS active
        FROM projects p"""

    def get(self, project_id: str) -> dict | None:
        row = self.con.execute(f"{self.SELECT} WHERE p.id = ?", (project_id,)).fetchone()
        return dict(row) if row else None

    def create(self, user_id: str, name: str) -> dict:
        project_id = new_id()
        self.con.execute(
            "INSERT INTO projects (id, user_id, name, created) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            (project_id, user_id, name),
        )
        return self.get(project_id)

    def ids(self, user_id: str) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT id FROM projects WHERE user_id = ?", (user_id,))]

    def rename(self, project_id: str, name: str) -> None:
        self.con.execute("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))

    def delete(self, project_id: str) -> None:
        """Delete the project row, its chats and its schemas; delete its PDFs first (PdfRepo.delete, which also
        deletes their extractions), or the foreign key refuses."""
        self.con.execute("DELETE FROM schemas WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM asks WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM sessions WHERE project_id = ?", (project_id,))
        self.con.execute("DELETE FROM projects WHERE id = ?", (project_id,))
