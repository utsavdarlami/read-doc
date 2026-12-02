"""What routes share: a database connection per request, who is asking, and lookups that turn a missing row, or one
that belongs to someone else, into a 404 (a 403 would tell them it exists)."""

import os
import sqlite3
from collections.abc import Iterator
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from app import state
from app.db import AnnotationRepo, AskRepo, ExtractionRepo, PdfRepo, ProjectRepo, SchemaRepo, SessionRepo
from app.db.users import API, SESSION, TokenRepo

COOKIE = "dr_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")


def connection() -> Iterator[sqlite3.Connection]:
    """One connection per request. Routes that write wrap their writes in `with con:` to commit."""
    con = state.library.connect()
    try:
        yield con
    finally:
        con.close()


Con = Annotated[sqlite3.Connection, Depends(connection)]


def check_origin(request: Request) -> None:
    """Refuses a change sent by a browser from another site's page, which would carry the user's cookie along (CSRF).
    Browsers send Origin with every POST, PATCH and DELETE; the app's own pages come from the same host, or in
    development from an address in CORS_ORIGINS."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host") and origin not in CORS_ORIGINS:
        raise HTTPException(403, "request from another site refused")


def current_user(request: Request, con: Con) -> dict:
    """Who is asking: an access token (`Authorization: Bearer drt_...`, for agents and scripts) or the sign-in
    cookie (the app). 401 if neither is valid."""
    header = request.headers.get("authorization", "")
    if header[:7].lower() == "bearer ":
        user = TokenRepo(con).user_for(header[7:].strip(), API)
        if user is None:
            raise HTTPException(401, "this access token is not valid; make a new one in Settings")
        return user
    secret = request.cookies.get(COOKIE)
    user = TokenRepo(con).user_for(secret, SESSION) if secret else None
    if user is None:
        raise HTTPException(401, "sign in to continue")
    if request.method not in SAFE_METHODS:
        check_origin(request)
    return user


def admin_user(user: Annotated[dict, Depends(current_user)]) -> dict:
    if not user["admin"]:
        raise HTTPException(403, "only an admin can do this")
    return user


Me = Annotated[dict, Depends(current_user)]
Admin = Annotated[dict, Depends(admin_user)]


class Named(BaseModel):
    name: str


def clean_name(body: Named) -> str:
    """The name without surrounding whitespace; a blank one is refused."""
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "name is required")
    return name


def found(row: dict | None, what: str) -> dict:
    if row is None:
        raise HTTPException(404, f"no such {what}")
    return row


def _mine(con: sqlite3.Connection, user: dict, project_id: str) -> bool:
    return (
        con.execute("SELECT 1 FROM projects WHERE id = ? AND user_id = ?", (project_id, user["id"])).fetchone()
        is not None
    )


def _owned(con: sqlite3.Connection, user: dict, row: dict | None, what: str, project_id: str | None) -> dict:
    """`row` if it exists and sits in one of the user's projects; else 404, the same as for a row that doesn't."""
    return found(row if row is not None and _mine(con, user, project_id) else None, what)


def get_project(con: sqlite3.Connection, user: dict, project_id: str) -> dict:
    project = ProjectRepo(con).get(project_id)
    return _owned(con, user, project, "project", project and project["id"])


def get_pdf(con: sqlite3.Connection, user: dict, pdf_id: str) -> dict:
    pdf = PdfRepo(con).get(pdf_id)
    return _owned(con, user, pdf, "pdf", pdf and pdf["project_id"])


def _project_of_pdf(con: sqlite3.Connection, pdf_id: str | None) -> str | None:
    row = con.execute("SELECT project_id FROM pdfs WHERE id = ?", (pdf_id,)).fetchone()
    return row[0] if row else None


def get_annotation(con: sqlite3.Connection, user: dict, annotation_id: str) -> dict:
    annotation = AnnotationRepo(con).get(annotation_id)
    return _owned(con, user, annotation, "annotation", annotation and _project_of_pdf(con, annotation["pdf_id"]))


def get_session(con: sqlite3.Connection, user: dict, session_id: str) -> dict:
    session = SessionRepo(con).get(session_id)
    return _owned(con, user, session, "chat", session and session["project_id"])


def get_ask(con: sqlite3.Connection, user: dict, ask_id: str) -> dict:
    ask = AskRepo(con).get(ask_id)
    return _owned(con, user, ask, "question", ask and ask["project_id"])


def get_schema(con: sqlite3.Connection, user: dict, schema_id: str) -> dict:
    schema = SchemaRepo(con).get(schema_id)
    return _owned(con, user, schema, "schema", schema and schema["project_id"])


def get_extraction(con: sqlite3.Connection, user: dict, extraction_id: str) -> dict:
    extraction = ExtractionRepo(con).get(extraction_id)
    return _owned(con, user, extraction, "extraction", extraction and _project_of_pdf(con, extraction["pdf_id"]))
