"""The Ask panel's chats (sessions) and the questions in them (asks)."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import sqlite3
import uuid

TITLE_CHARS = 80  # a new chat's title: its first question, cut at a word near this length


class SessionRepo:
    """The Ask panel's chats. A chat is made with its first question, so none is ever empty."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    SELECT = "SELECT s.*, (SELECT COUNT(*) FROM asks a WHERE a.session_id = s.id) AS asks FROM sessions s"

    @staticmethod
    def title_of(q: str) -> str:
        """A chat's first title: its first question on one line, cut at a word to about TITLE_CHARS."""
        q = " ".join(q.split())
        if len(q) <= TITLE_CHARS:
            return q
        return q[:TITLE_CHARS].rsplit(" ", 1)[0].rstrip(",.;:") + "…"

    def list(self, project_id: int) -> list[dict]:
        """The project's chats, most recently active first, each with how many questions it holds (`asks`)."""
        rows = self.con.execute(
            f"{self.SELECT} WHERE s.project_id = ? ORDER BY s.active DESC, s.rowid DESC", (project_id,)
        )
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
        names = (
            dict(
                self.con.execute(
                    f"SELECT id, name FROM pdfs WHERE id IN ({','.join('?' * len(ids))})", list(ids)
                ).fetchall()
            )
            if ids
            else {}
        )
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
        self.con.execute(
            "UPDATE asks SET result = ?, searched = CURRENT_TIMESTAMP WHERE id = ?", (json.dumps(result), ask_id)
        )
        self.con.execute(
            "UPDATE sessions SET active = CURRENT_TIMESTAMP WHERE id = (SELECT session_id FROM asks WHERE id = ?)",
            (ask_id,),
        )
