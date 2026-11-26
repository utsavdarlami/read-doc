"""The Ask panel's chats: questions saved with the passages search found for them, grouped into chats."""

import sqlite3

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app import state
from app.api.deps import Con, get_ask, get_pdf, get_project, get_session
from app.api.search import QUERY_MAX
from app.db import AskRepo, SessionRepo
from app.retrieval import find_passages

router = APIRouter(tags=["chats"])

PASSAGES_PER_QUESTION = 8
TITLE_MAX = 200  # characters


class NewAsk(BaseModel):
    q: str = Field(min_length=1, max_length=QUERY_MAX)
    pdf_id: int | None = None  # ask this document only
    session_id: str | None = None  # the chat to add it to; None starts a new one


class SessionPatch(BaseModel):
    title: str = Field(max_length=TITLE_MAX)


def search_to_keep(con: sqlite3.Connection, project_id: int, q: str, pdf_id: int | None) -> dict:
    """A search response as a question keeps it: passages without the chunk id (it changes on re-indexing) or the
    full text (`heading` and `body` hold it)."""
    res = find_passages(con, state.pipe, project_id, q, pdf_id=pdf_id, limit=PASSAGES_PER_QUESTION)
    res["results"] = [{k: v for k, v in r.items() if k not in ("id", "text")} for r in res["results"]]
    return res


@router.get("/projects/{project_id}/sessions")
def list_sessions(project_id: int, con: Con):
    """The project's chats, most recently active first: {id, project_id, title, created, active, asks}, where `asks`
    counts its questions."""
    get_project(con, project_id)
    return SessionRepo(con).list(project_id)


@router.get("/sessions/{session_id}/asks")
def list_asks(session_id: str, con: Con):
    """The chat's questions, oldest first, each with the passages search found then:
    {id, project_id, session_id, pdf_id, pdf_name, q, result, created, searched}. `result` is a GET /search response;
    its passages have `gone` set when their document was deleted since."""
    get_session(con, session_id)
    return AskRepo(con).list(session_id)


@router.patch("/sessions/{session_id}")
def rename_session(session_id: str, body: SessionPatch, con: Con):
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(422, "title is required")
    with con:
        get_session(con, session_id)
        SessionRepo(con).rename(session_id, title)
    return get_session(con, session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, con: Con):
    """Delete the chat with its questions."""
    with con:
        get_session(con, session_id)
        SessionRepo(con).delete(session_id)
    return Response(status_code=204)


@router.post("/projects/{project_id}/asks")
def create_ask(project_id: int, body: NewAsk, con: Con):
    """Search for `q` (in `pdf_id` only, if given) and save the question with what was found, in chat `session_id`,
    or in a new chat titled after it. The question goes in the body, so it stays out of the access log."""
    q = body.q.strip()
    if not q:
        raise HTTPException(422, "q is required")
    _check_scope(con, project_id, body)
    result = search_to_keep(con, project_id, q, body.pdf_id)
    with con:
        session = SessionRepo(con).get(body.session_id) if body.session_id else None
        if session is None:  # a new chat, or one deleted while this search ran
            session = SessionRepo(con).create(project_id, q)
        return AskRepo(con).create(session, body.pdf_id, q, result)


@router.post("/asks/{ask_id}/rerun")
def rerun_ask(ask_id: str, con: Con):
    """Search for a saved question again and keep the new passages in its place."""
    ask = get_ask(con, ask_id)
    result = search_to_keep(con, ask["project_id"], ask["q"], ask["pdf_id"])
    with con:
        AskRepo(con).set_result(ask_id, result)
    return get_ask(con, ask_id)


def _check_scope(con: sqlite3.Connection, project_id: int, body: NewAsk) -> None:
    """404 unless the project exists and the document and chat named, if any, belong to it."""
    get_project(con, project_id)
    if body.pdf_id is not None and get_pdf(con, body.pdf_id)["project_id"] != project_id:
        raise HTTPException(404, "no such pdf in this project")
    if body.session_id is not None and get_session(con, body.session_id)["project_id"] != project_id:
        raise HTTPException(404, "no such chat in this project")
