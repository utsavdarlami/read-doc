"""What admins see of how the server is used: when and from where each person was last here, and how many pages they had
processed. Never what they read or asked. Addresses are kept for 30 days."""

import sqlite3

NOTE_EVERY = "-5 minutes"  # a visit is written at most this often, not on every request
KEEP = "-30 days"  # addresses

PARSE, REPARSE, EXTRACTION = "parse", "reparse", "extraction"
RESET = "reset"  # not work: takes back what the user had used, when an admin gives them their pages again


# The rows that count towards a user's limit: this calendar month's (UTC), or for a guest, who is here for days, all of them.
COUNTED = (
    "(created >= datetime('now', 'start of month')"
    " OR EXISTS (SELECT 1 FROM users g WHERE g.id = usage.user_id AND g.guest_until IS NOT NULL))"
)


class VisitRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def note(self, user_id: str, ip: str) -> None:
        """The user is here, from `ip` (core/http.py, `client_ip`). Commits that itself, as it runs before the request's
        own work."""
        recent = self.con.execute(
            "SELECT 1 FROM visits WHERE user_id = ? AND ip = ? AND last > datetime('now', ?)", (user_id, ip, NOTE_EVERY)
        )
        if recent.fetchone():
            return
        with self.con:
            self.con.execute(
                "INSERT INTO visits (user_id, ip, first, last) VALUES (?, ?, datetime('now'), datetime('now'))"
                " ON CONFLICT (user_id, ip) DO UPDATE SET last = excluded.last",
                (user_id, ip),
            )
            self.con.execute("UPDATE users SET seen = datetime('now') WHERE id = ?", (user_id,))
            self.con.execute("DELETE FROM visits WHERE last <= datetime('now', ?)", (KEEP,))  # everyone's old ones

    def by_user(self) -> dict[str, list[dict]]:
        """Each user's addresses, {ip, first, last}, latest first."""
        out: dict[str, list[dict]] = {}
        rows = self.con.execute(
            "SELECT user_id, ip, first, last FROM visits WHERE last > datetime('now', ?) ORDER BY last DESC", (KEEP,)
        )
        for r in rows:
            out.setdefault(r["user_id"], []).append({k: r[k] for k in ("ip", "first", "last")})
        return out


# What someone has typed or had saved: names, notes, questions with the passages found, schemas, edited values. In bytes,
# with ROW for each row, so that many empty ones count too. Not the documents' own text: pages limit that.
ROW = 200
SAVED = f"""
WITH mine AS (SELECT id, name FROM projects WHERE user_id = ?1),
     docs AS (SELECT id, name FROM pdfs WHERE project_id IN (SELECT id FROM mine)),
     saved(a, b, c) AS (
       SELECT name, '', '' FROM mine
       UNION ALL SELECT name, '', '' FROM docs
       UNION ALL SELECT note, quote, anchors FROM annotations WHERE pdf_id IN (SELECT id FROM docs)
       UNION ALL SELECT title, '', '' FROM sessions WHERE project_id IN (SELECT id FROM mine)
       UNION ALL SELECT q, result, '' FROM asks WHERE project_id IN (SELECT id FROM mine)
       UNION ALL SELECT name, json, '' FROM schemas WHERE project_id IN (SELECT id FROM mine)
       UNION ALL SELECT edits, '', '' FROM extractions WHERE pdf_id IN (SELECT id FROM docs))
SELECT COALESCE(SUM({ROW} + length(CAST(a AS BLOB)) + length(CAST(b AS BLOB)) + length(CAST(c AS BLOB))), 0) FROM saved
"""


def saved_text(con: sqlite3.Connection, user_id: str) -> int:
    """The bytes of text the user has saved (SAVED)."""
    return con.execute(SAVED, (user_id,)).fetchone()[0]


class UsageRepo:
    """Work asked of the GPU, in pages. Kept when the document is deleted. What counts towards a limit: COUNTED."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def add(self, user_id: str, kind: str, pdf: dict) -> None:
        self.con.execute(
            "INSERT INTO usage (user_id, kind, pages, pdf_id, created) VALUES (?, ?, ?, ?, datetime('now'))",
            (user_id, kind, pdf["pages"], pdf["id"]),
        )

    def used(self, user_id: str) -> int:
        """How many pages count towards the user's limit."""
        return self.con.execute(
            f"SELECT COALESCE(SUM(pages), 0) FROM usage WHERE user_id = ? AND {COUNTED}", (user_id,)
        ).fetchone()[0]

    def guests_today(self) -> int:
        """How many pages all guests together had processed today (UTC), resets or not."""
        return self.con.execute(
            "SELECT COALESCE(SUM(pages), 0) FROM usage WHERE created >= datetime('now', 'start of day') AND kind != ?"
            " AND user_id IN (SELECT id FROM users WHERE guest_until IS NOT NULL)",
            (RESET,),
        ).fetchone()[0]

    def reset(self, user_id: str) -> None:
        """Start the user's count again from zero: a row that cancels out the others, which stay as the record. One
        statement, so work counted at the same moment is either cancelled too or still counts."""
        self.con.execute(
            "INSERT INTO usage (user_id, kind, pages, pdf_id, created)"
            " SELECT ?1, ?2, -SUM(pages), '', datetime('now') FROM usage"
            f" WHERE user_id = ?1 AND {COUNTED} HAVING SUM(pages) > 0",
            (user_id, RESET),
        )

    def by_user(self) -> dict[str, int]:
        """`used` for everyone who had any."""
        rows = self.con.execute(f"SELECT user_id, SUM(pages) FROM usage WHERE {COUNTED} GROUP BY user_id")
        return dict(tuple(r) for r in rows)
