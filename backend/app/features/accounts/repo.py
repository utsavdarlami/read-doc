"""People who can sign in, and their sign-in sessions and access tokens."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import sqlite3
from datetime import UTC, datetime, timedelta

from app.core.ids import new_id
from app.features.accounts.security import SESSION_PREFIX, TOKEN_PREFIX, digest, new_secret
from app.limits import GUEST_DAYS, GUEST_PAGES, GUEST_STORAGE_MB, PAGES_MONTH, STORAGE_MB

SESSION, API = "session", "api"
SESSION_DAYS = 30  # a sign-in lasts this long after its last use
TOUCH_EVERY = timedelta(hours=1)  # `used` and a session's expiry are written at most this often, not on every request

# A user as the API gives it: never the password hash.
PUBLIC = "u.id, u.name, u.email, u.admin, u.created, u.suspended, u.page_limit, u.storage_limit, u.guest_until"


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _text(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def _user(row: sqlite3.Row) -> dict:
    return {**dict(row), "admin": bool(row["admin"])}


def ended(user: dict) -> bool:
    """Whether this is a guest whose time is up. Their account is deleted within minutes of that (accounts/guests.py)."""
    return user["guest_until"] is not None and user["guest_until"] <= _text(_now())


class UserRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def list(self) -> list[dict]:
        """Everyone, oldest first, with how many projects and documents each has, and when they were last here."""
        rows = self.con.execute(
            f"SELECT {PUBLIC}, u.seen,"
            " (SELECT COUNT(*) FROM projects p WHERE p.user_id = u.id) AS projects,"
            " (SELECT COUNT(*) FROM pdfs d JOIN projects p ON p.id = d.project_id WHERE p.user_id = u.id) AS documents"
            " FROM users u ORDER BY u.created, u.rowid"
        )
        return [_user(r) for r in rows]

    def get(self, user_id: str) -> dict | None:
        row = self.con.execute(f"SELECT {PUBLIC} FROM users u WHERE u.id = ?", (user_id,)).fetchone()
        return _user(row) if row else None

    def password_of(self, login: str) -> tuple[dict | None, str | None]:
        """The user whose name or email is `login` (any case), and their password hash; (None, None) if nobody's."""
        row = self.con.execute(
            f"SELECT {PUBLIC}, u.password FROM users u WHERE u.name = ?1 OR u.email = ?1", (login,)
        ).fetchone()
        if row is None:
            return None, None
        user = _user(row)
        return {k: v for k, v in user.items() if k != "password"}, user["password"]

    def taken(self, name: str, email: str) -> str | None:
        """'name' or 'email' if someone already has it (any case), else None."""
        row = self.con.execute(
            "SELECT name = ? COLLATE NOCASE AS by_name FROM users WHERE name = ? OR email = ?", (name, name, email)
        ).fetchone()
        return None if row is None else ("name" if row["by_name"] else "email")

    def create(self, name: str, email: str, password_hash: str, admin: bool = False) -> dict:
        """Add someone. An admin has no limits, and takes any projects that have no owner: a library from before accounts."""
        user_id = new_id()
        self.con.execute(
            "INSERT INTO users (id, name, email, password, admin, created, page_limit, storage_limit)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, name, email, password_hash, int(admin), _text(_now()))
            + ((None, None) if admin else (PAGES_MONTH, STORAGE_MB)),
        )
        if admin:
            self.con.execute("UPDATE projects SET user_id = ? WHERE user_id IS NULL", (user_id,))
        return self.get(user_id)

    def create_guest(self, name: str, password_hash: str) -> dict:
        """Add a guest: a user whose account and library are deleted after GUEST_DAYS. They give no email; the column
        needs one, so they get an address that can't exist."""
        user_id, now = new_id(), _now()
        self.con.execute(
            "INSERT INTO users (id, name, email, password, created, page_limit, storage_limit, guest_until)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                name,
                f"{user_id}@guest.invalid",
                password_hash,
                _text(now),
                GUEST_PAGES,
                GUEST_STORAGE_MB,
                _text(now + timedelta(days=GUEST_DAYS)),
            ),
        )
        return self.get(user_id)

    def guests(self) -> int:
        return self.con.execute("SELECT COUNT(*) FROM users WHERE guest_until IS NOT NULL").fetchone()[0]

    def ended_guests(self) -> list[str]:
        """Ids of the guests whose time is up."""
        rows = self.con.execute("SELECT id FROM users WHERE guest_until <= ?", (_text(_now()),))
        return [r[0] for r in rows]

    def set_password(self, user_id: str, password_hash: str) -> None:
        self.con.execute("UPDATE users SET password = ? WHERE id = ?", (password_hash, user_id))

    def set_suspended(self, user_id: str, suspended: bool) -> None:
        self.con.execute(
            "UPDATE users SET suspended = CASE WHEN ? THEN COALESCE(suspended, datetime('now')) END WHERE id = ?",
            (suspended, user_id),
        )

    def set_page_limit(self, user_id: str, limit: int | None) -> None:
        self.con.execute("UPDATE users SET page_limit = ? WHERE id = ?", (limit, user_id))

    def set_storage_limit(self, user_id: str, mb: int | None) -> None:
        self.con.execute("UPDATE users SET storage_limit = ? WHERE id = ?", (mb, user_id))

    def delete(self, user_id: str) -> None:
        """Delete the user, their sessions and tokens, and the record of their visits and usage; delete their projects
        first (the foreign key refuses)."""
        self.con.execute("DELETE FROM visits WHERE user_id = ?", (user_id,))
        self.con.execute("DELETE FROM usage WHERE user_id = ?", (user_id,))
        self.con.execute("DELETE FROM tokens WHERE user_id = ?", (user_id,))
        self.con.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def admins(self) -> int:
        return self.con.execute("SELECT COUNT(*) FROM users WHERE admin = 1").fetchone()[0]


class TokenRepo:
    """Sign-in sessions (kind 'session', held in a cookie, expiring) and access tokens (kind 'api', sent as
    `Authorization: Bearer`, until revoked). Only a digest of each secret is kept."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def create(self, user_id: str, kind: str, name: str = "") -> tuple[dict, str]:
        """A new session or token, and its secret: the only time the secret is known."""
        secret = new_secret(SESSION_PREFIX if kind == SESSION else TOKEN_PREFIX)
        token_id, now = new_id(), _now()
        expires = _text(now + timedelta(days=SESSION_DAYS)) if kind == SESSION else None
        self.con.execute(
            "INSERT INTO tokens (id, user_id, kind, name, hash, created, expires) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (token_id, user_id, kind, name, digest(secret), _text(now), expires),
        )
        return self.get(token_id), secret

    def get(self, token_id: str) -> dict | None:
        row = self.con.execute(
            "SELECT id, user_id, kind, name, created, used FROM tokens WHERE id = ?", (token_id,)
        ).fetchone()
        return dict(row) if row else None

    def user_for(self, secret: str, kind: str) -> dict | None:
        """Whose session or token `secret` is, if it is one and hasn't expired. Notes the use; a session's expiry
        moves on with it. Commits that itself, as it runs before the request's own work."""
        row = self.con.execute(
            f"SELECT t.id AS token_id, t.used, t.expires, {PUBLIC} FROM tokens t JOIN users u ON u.id = t.user_id"
            " WHERE t.hash = ? AND t.kind = ?",
            (digest(secret), kind),
        ).fetchone()
        if row is None:
            return None
        now = _now()
        if row["expires"] and row["expires"] <= _text(now):
            return None
        if row["used"] is None or row["used"] <= _text(now - TOUCH_EVERY):
            expires = _text(now + timedelta(days=SESSION_DAYS)) if kind == SESSION else None
            with self.con:
                self.con.execute(
                    "UPDATE tokens SET used = ?, expires = ? WHERE id = ?", (_text(now), expires, row["token_id"])
                )
        return _user(row) | {"token_id": row["token_id"]}

    def list(self, user_id: str, kind: str = API) -> list[dict]:
        rows = self.con.execute(
            "SELECT id, name, created, used FROM tokens WHERE user_id = ? AND kind = ? ORDER BY created DESC, rowid DESC",
            (user_id, kind),
        )
        return [dict(r) for r in rows]

    def delete(self, token_id: str) -> None:
        self.con.execute("DELETE FROM tokens WHERE id = ?", (token_id,))

    def end_sessions(self, user_id: str, keep: str | None = None) -> None:
        """Sign the user out everywhere, except the session `keep` (the one changing the password)."""
        self.con.execute("DELETE FROM tokens WHERE user_id = ? AND kind = ? AND id IS NOT ?", (user_id, SESSION, keep))

    def end_all(self, user_id: str) -> None:
        """Sign the user out everywhere and revoke their access tokens."""
        self.con.execute("DELETE FROM tokens WHERE user_id = ?", (user_id,))

    def prune(self) -> None:
        """Drop expired sessions."""
        self.con.execute("DELETE FROM tokens WHERE expires IS NOT NULL AND expires <= ?", (_text(_now()),))
