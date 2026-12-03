"""Who is asking, and what they may reach. Every rule that keeps one user out of another's library is here: routes
get a project, document, note, chat or extraction only through these lookups, which turn a missing row, or one that
belongs to someone else, into a 404 (a 403 would tell them it exists)."""

import sqlite3
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.core.http import ADMIN_HEADER, COOKIE, SAFE_METHODS, Con, check_origin, client_ip, found
from app.features.accounts.activity import VisitRepo
from app.features.accounts.repo import API, SESSION, TokenRepo, ended
from app.features.annotations.repo import AnnotationRepo
from app.features.ask.repo import AskRepo, SessionRepo
from app.features.documents.repo import PdfRepo
from app.features.extract.repo import ExtractionRepo, SchemaRepo
from app.features.projects.repo import ProjectRepo


def current_user(request: Request, con: Con) -> dict:
    """Who is asking: an access token (`Authorization: Bearer drt_...`, for agents and scripts) or the sign-in
    cookie (the app). 401 if neither is valid, or the account is suspended or a guest's whose time is up."""
    user = _signed_in(request, con)
    if user["suspended"]:
        raise HTTPException(401, "this account is suspended")
    if ended(user):
        raise HTTPException(401, "this guest account has ended")
    VisitRepo(con).note(user["id"], client_ip(request))
    return user


def _signed_in(request: Request, con: sqlite3.Connection) -> dict:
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


def admin_user(request: Request, user: Annotated[dict, Depends(current_user)]) -> dict:
    """The person who runs the server, through the admin site. From the app's own address these routes don't exist."""
    if ADMIN_HEADER not in request.headers:
        raise HTTPException(404, "Not Found")
    if not user["admin"]:
        raise HTTPException(403, "only an admin can do this")
    return user


Me = Annotated[dict, Depends(current_user)]
Admin = Annotated[dict, Depends(admin_user)]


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
