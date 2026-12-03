"""Guests: visitors who make themselves an account with just a name and a password, while an admin lets them. Each has a
library of their own, which starts with copies of the sample documents, and is deleted with everything in it after
GUEST_DAYS. What they may use is in app/limits.py.

A document is a sample only once someone with access to the server makes it one (cli.py, `samples`), and guests get a copy
of the document alone: never its notes, questions or extracted values, nor anything else of the person it belongs to. The
schemas beside it are the built-in examples (features/extract/examples), not anyone's own."""

import logging
import os
import shutil
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import limits, state
from app.access import Admin
from app.core.http import LOCAL, Con, check_origin, client_ip
from app.features.accounts.activity import UsageRepo
from app.features.accounts.repo import UserRepo
from app.features.accounts.routes import NAME_RE, Password, remove_user, start_session
from app.features.accounts.security import hash_password
from app.features.documents.repo import PdfRepo
from app.features.extract.examples import EXAMPLES
from app.features.extract.repo import SchemaRepo
from app.features.projects.repo import ProjectRepo

log = logging.getLogger(__name__)
router = APIRouter(tags=["guests"])

OPEN = "guests_open"  # in the table `settings`; missing: closed
SWEEP_EVERY = 600  # seconds


class NewGuest(BaseModel):
    name: str = Field(pattern=NAME_RE)
    password: Password


class SetOpen(BaseModel):
    open: bool


class GuestRepo:
    """Whether guests are let in, and the sample documents."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def open(self) -> bool:
        row = self.con.execute("SELECT value FROM settings WHERE key = ?", (OPEN,)).fetchone()
        return row is not None and row[0] == "1"

    def set_open(self, on: bool) -> None:
        self.con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (OPEN, "1" if on else "0"))

    def samples(self) -> list[dict]:
        """The sample documents that are ready to copy: parsed, and indexed for search. `sample_project` is the name of the
        project each goes in, `example` the key of the example schema that fits it, if any."""
        rows = self.con.execute(
            "SELECT d.*, s.project AS sample_project, s.example FROM samples s JOIN pdfs d ON d.id = s.pdf_id WHERE d.done >= d.pages AND d.error IS NULL"
            " AND EXISTS (SELECT 1 FROM chunks c WHERE c.pdf_id = d.id) ORDER BY s.rowid"
        )
        return [dict(r) for r in rows]

    def set_samples(self, project: str, samples: list[tuple[str, str | None]]) -> None:
        """Make these (document id, example schema's key or None) the samples in `project`, in this order, in place of the ones it had. One that was in another project
        moves here."""
        self.con.execute("DELETE FROM samples WHERE project = ?", (project,))
        self.con.executemany(
            "INSERT OR REPLACE INTO samples (pdf_id, project, example) VALUES (?, ?, ?)",
            [(pdf_id, project, example) for pdf_id, example in samples],
        )


def _copy_samples(con: sqlite3.Connection, user_id: str, files: list[Path]) -> None:
    """Start the guest's library with their own copies of the samples. The new files are added to `files`, for the caller
    to remove if the transaction fails."""
    projects: dict[str, str] = {}  # name -> id
    schemas: dict[tuple[str, str], str] = {}  # (project's name, example) -> the id of the project's own copy
    for pdf in GuestRepo(con).samples():
        name = pdf["sample_project"]
        if name not in projects:
            projects[name] = ProjectRepo(con).create(user_id, name)["id"]
        key = (name, pdf["example"])
        if pdf["example"] in EXAMPLES and key not in schemas:
            example = EXAMPLES[pdf["example"]]
            schemas[key] = SchemaRepo(con).create(projects[name], example["name"], example["json"])["id"]
        copy = PdfRepo(con).copy(pdf["id"], projects[name], schemas.get(key))
        files.append(state.library.pdf_path(copy))
        _same_file(state.library.pdf_path(pdf["id"]), files[-1])


def _same_file(source: Path, copy: Path) -> None:
    """A second name for the file, which takes no space: a stored PDF is never changed, and deleting one name leaves the
    other. A real copy where the disk can't do that."""
    try:
        os.link(source, copy)
    except FileNotFoundError:
        raise
    except OSError:
        shutil.copyfile(source, copy)


@router.get("/auth/guest")
def guest_offer(con: Con):
    """What the sign-in screen offers a visitor: {open, days, pages, samples}."""
    repo = GuestRepo(con)
    return {
        "open": repo.open(),
        "days": limits.GUEST_DAYS,
        "pages": limits.GUEST_PAGES,
        "samples": len(repo.samples()),
    }


@router.post("/auth/guest")
def new_guest(body: NewGuest, request: Request, response: Response, con: Con):
    """Make a guest account with this name and password, and sign in to it. 403 while guests aren't let in, 409 for a name
    someone has, 429 for too many from one address or on the server."""
    check_origin(request)
    if not GuestRepo(con).open():
        raise HTTPException(403, "This server isn't taking guests right now.")
    ip = client_ip(request)
    if ip != LOCAL:  # everyone on the tailnet shares that one
        limits.guest_tries.use({"id": ip})
    if UserRepo(con).guests() >= limits.GUESTS_MAX:
        raise HTTPException(429, "All guest places are taken right now. Try again tomorrow.")
    if UserRepo(con).taken(body.name, ""):
        raise HTTPException(409, "Someone already has that name. Try another.")
    if ip != LOCAL:
        limits.new_guests.use({"id": ip})
    password = hash_password(body.password)  # slow on purpose, so before the transaction
    files: list[Path] = []
    try:
        with con:
            user = UserRepo(con).create_guest(body.name, password)
            _copy_samples(con, user["id"], files)
    except Exception as e:
        for file in files:
            file.unlink(missing_ok=True)
        if isinstance(e, sqlite3.IntegrityError):  # the name was taken a moment ago
            raise HTTPException(409, "Someone already has that name. Try another.") from e
        raise
    start_session(con, request, response, user)
    return user


def _overview(con: sqlite3.Connection) -> dict:
    return {
        "open": GuestRepo(con).open(),
        "days": limits.GUEST_DAYS,
        "guests": UserRepo(con).guests(),
        "guests_max": limits.GUESTS_MAX,
        "pages_today": UsageRepo(con).guests_today(),
        "pages_day": limits.GUESTS_PAGES_DAY,
        "samples": [d["name"] for d in GuestRepo(con).samples()],
    }


@router.get("/guests")
def guests(con: Con, _: Admin):
    """Whether guests are let in, how many there are and the pages they used today, each with its limit, and the names
    of the sample documents."""
    return _overview(con)


@router.put("/guests")
def set_guests(body: SetOpen, con: Con, _: Admin):
    """Let visitors make guest accounts, or stop. Guests who are here already stay until their time is up."""
    with con:
        GuestRepo(con).set_open(body.open)
    return _overview(con)


def sweep() -> None:
    """Delete the guests whose time is up, with their whole libraries."""
    with closing(state.library.connect()) as con:
        for user_id in UserRepo(con).ended_guests():
            remove_user(con, user_id)
            log.info("guest %s's time was up: deleted with their library", user_id)


def sweep_until(stop: threading.Event) -> None:
    """Sweep now and every SWEEP_EVERY seconds, in a thread of its own (main.lifespan)."""
    while not stop.is_set():
        try:
            sweep()
        except Exception:  # e.g. the database is busy: the next one gets them
            log.exception("couldn't delete the guests whose time is up")
        stop.wait(SWEEP_EVERY)
