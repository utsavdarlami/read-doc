"""What routes share: a database connection per request, and lookups that turn a missing row into a 404."""

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from app import state
from app.db import AnnotationRepo, AskRepo, PdfRepo, ProjectRepo, SessionRepo


def connection() -> Iterator[sqlite3.Connection]:
    """One connection per request. Routes that write wrap their writes in `with con:` to commit."""
    con = state.library.connect()
    try:
        yield con
    finally:
        con.close()


Con = Annotated[sqlite3.Connection, Depends(connection)]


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


def get_project(con: sqlite3.Connection, project_id: int) -> dict:
    return found(ProjectRepo(con).get(project_id), "project")


def get_pdf(con: sqlite3.Connection, pdf_id: int) -> dict:
    return found(PdfRepo(con).get(pdf_id), "pdf")


def get_annotation(con: sqlite3.Connection, annotation_id: int) -> dict:
    return found(AnnotationRepo(con).get(annotation_id), "annotation")


def get_session(con: sqlite3.Connection, session_id: str) -> dict:
    return found(SessionRepo(con).get(session_id), "chat")


def get_ask(con: sqlite3.Connection, ask_id: str) -> dict:
    return found(AskRepo(con).get(ask_id), "question")
