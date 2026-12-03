"""What one user may ask of the server: how big an upload can be, how often they can start work on the GPU, and how many
pages of it they get a month. The app shows these messages as they are. `frontend/src/lib/files.ts` has its own copy of
UPLOAD_MB, to refuse a file before sending it."""

import math
import sqlite3
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from fastapi import HTTPException

from app.features.accounts.activity import UsageRepo, saved_text

MB = 1024 * 1024
UPLOAD_MB = 50  # one file
PAGES_MAX = 200  # one document
PAGES_MONTH = 50  # processed for one user in a calendar month, unless an admin sets another limit for them
STORAGE_MB = 1024  # all of one user's files, unless an admin sets another limit for them
TEXT_MB = 50  # all the text one user saved: notes, chats, schemas (accounts/activity.py, SAVED). Thousands of questions
GUEST_TEXT_MB = 5
GUEST_STORAGE_MB = 100  # all of one guest's, the samples included
GUEST_DAYS = 7  # a guest's account and library are deleted after this (accounts/guests.py)
GUEST_PAGES = 20  # processed for one guest, in all
GUESTS_PAGES_DAY = 300  # processed for all guests together in a day (UTC)
GUESTS_MAX = 200  # at a time; each one's copies of the samples take a few MB of the database
UNFINISHED_MAX = 20  # documents one user can have waiting or being parsed
ACTIVE_MAX = 2  # of those, how many are parsed at a time (pipeline/scheduler.py); the rest wait their turn

FORM_OVERHEAD = MB  # what a multipart form adds around the file, generously
JSON_MAX = MB  # any other request's body

TOO_BIG = f"This file is over {UPLOAD_MB} MB, the most a document can be."


HOUR = 3600
KEYS_MAX = 10_000  # users or addresses a RateLimit remembers before it drops the old ones


class RateLimit:
    """At most `limit` uses per user within `window` seconds; then a 429 saying when to try again. In memory: the
    backend runs as one process, and a restart forgetting the count is harmless."""

    def __init__(self, limit: int, window: float, what: str):
        self.limit, self.window, self.what = limit, window, what
        self._uses: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def use(self, user: dict) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._uses) > KEYS_MAX:  # forget those without a use in the window
                self._uses = defaultdict(
                    deque, {k: t for k, t in self._uses.items() if t and t[-1] > now - self.window}
                )
            times = self._uses[user["id"]]
            while times and times[0] <= now - self.window:
                times.popleft()
            if len(times) < self.limit:
                times.append(now)
                return
            wait = int(times[0] + self.window - now) + 1
        if wait < 60:
            again = f"{wait} s"
        else:
            again = f"{(wait + 59) // 60} min" if wait < 2 * HOUR else f"{(wait + HOUR - 1) // HOUR} hours"
        raise HTTPException(429, f"Too many {self.what}. Try again in {again}.", headers={"Retry-After": str(wait)})


parses = RateLimit(60, HOUR, "documents parsed in the last hour")  # uploads, retries and re-parses
renames = RateLimit(60, HOUR, "renames in the last hour")  # each one embeds the document again
extractions = RateLimit(60, HOUR, "extractions in the last hour")
# By address instead of user (`use({"id": ip})`), as a guest isn't anyone yet: accounts made, and names tried for one.
new_guests = RateLimit(3, 24 * HOUR, "guest accounts from your network today")
guest_tries = RateLimit(30, HOUR, "tries in the last hour")
searches = RateLimit(30, 60, "searches in the last minute")  # reranking one takes the GPU ~1.3 s


def month_end() -> datetime:
    """When the pages start again from zero: the first of next month, UTC."""
    now = datetime.now(UTC)
    return datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)


def spend(con: sqlite3.Connection, user: dict, kind: str, pdf: dict) -> None:
    """Count the document's pages towards the user's limit, and the guests' shared one, or 429 if they don't have that many left. Call it inside the
    transaction that starts the work, so a refusal undoes both. It writes before it adds up: SQLite lets one writer in at
    a time, so two requests at once can't both take the last pages."""
    UsageRepo(con).add(user["id"], kind, pdf)
    limit, guest = user["page_limit"], user["guest_until"] is not None
    if guest and UsageRepo(con).guests_today() > GUESTS_PAGES_DAY:
        raise HTTPException(429, "Guests have used all the pages this server has for them today. Try again tomorrow.")
    if limit is None:
        return
    left = limit - (UsageRepo(con).used(user["id"]) - pdf["pages"])
    if pdf["pages"] > left:
        need = "1 page" if pdf["pages"] == 1 else f"{pdf['pages']} pages"
        has = f"This needs {need} and you have {max(left, 0)} of your {limit} left"
        ends = month_end()
        raise HTTPException(
            429, f"{has}." if guest else f"{has} this month. You get {limit} again on {ends:%B} {ends.day}."
        )


def _mb(size: int, up: bool) -> str:
    """A size in MB to one decimal, rounded up or down: what's needed never reads as what's left."""
    return f"{(math.ceil if up else math.floor)(size / MB * 10) / 10:g} MB"


def make_room(user: dict, used: int, size: int) -> None:
    """429 if a file of `size` bytes doesn't fit in the user's storage, of which `used` bytes are taken. Work out `used`
    inside the transaction that adds the document, after its first write, for the same reason as in `spend`."""
    if user["storage_limit"] is None:
        return
    left = max(user["storage_limit"] * MB - used, 0)
    if size > left:
        raise HTTPException(
            429,
            f"This needs {_mb(size, up=True)} and you have {_mb(left, up=False)} of your {user['storage_limit']} MB of"
            " storage left. Delete documents to make room.",
        )


def keep_text(con: sqlite3.Connection, user: dict) -> None:
    """429 if the user has saved more text than they may. Call it inside the transaction that saves some, after the write:
    a refusal undoes it, and two requests at once can't both take the last space. Admins have no limit."""
    most = GUEST_TEXT_MB if user["guest_until"] else TEXT_MB
    if not user["admin"] and saved_text(con, user["id"]) > most * MB:
        raise HTTPException(429, "Your notes and chats are full. Delete some to make room.")


class BodyLimit:
    """ASGI middleware: stops reading a request's body once it is larger than its route can need, so nobody can fill
    the memory or the disk with one request. Counts what arrives; Content-Length can be missing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        upload = scope["method"] == "POST" and scope["path"].endswith("/pdfs")
        limit = UPLOAD_MB * MB + FORM_OVERHEAD if upload else JSON_MAX
        declared = int(dict(scope["headers"]).get(b"content-length", b"0"))
        got = 0

        async def limited():
            nonlocal got
            message = await receive()
            got += len(message.get("body", b""))
            if max(got, declared) > limit:  # raised where the route reads its body, so it becomes the response
                raise HTTPException(413, TOO_BIG if upload else "This request is too large.")
            return message

        await self.app(scope, limited, send)
