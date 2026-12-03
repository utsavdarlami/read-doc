"""The Ask panel's chats: questions saved with the passages search found for them, grouped into chats."""

import sqlite3

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app import limits, state
from app.access import Me, get_ask, get_project, get_session
from app.core.http import Con
from app.features.ask.repo import AskRepo, SessionRepo
from app.features.search.retrieval import find_passages
from app.features.search.routes import QUERY_MAX, check_scope

router = APIRouter(tags=["chats"])

PASSAGES_PER_QUESTION = 8
TITLE_MAX = 200  # characters


class NewAsk(BaseModel):
    q: str = Field(min_length=1, max_length=QUERY_MAX)
    pdf_id: str | None = None  # ask this document only
    session_id: str | None = None  # the chat to add it to; None starts a new one


class SessionPatch(BaseModel):
    title: str = Field(max_length=TITLE_MAX)


def search_to_keep(con: sqlite3.Connection, project_id: str, q: str, pdf_id: str | None) -> dict:
    """A search response as a question keeps it: passages without the chunk id (it changes on re-indexing) or the
    full text (`heading` and `body` hold it)."""
    res = find_passages(con, state.pipe, project_id, q, pdf_id=pdf_id, limit=PASSAGES_PER_QUESTION)
    res["results"] = [{k: v for k, v in r.items() if k not in ("id", "text")} for r in res["results"]]
    return res


@router.get("/projects/{project_id}/sessions")
def list_sessions(project_id: str, con: Con, user: Me):
    """The project's chats, most recently active first: {id, project_id, title, created, active, asks}, where `asks`
    counts its questions."""
    get_project(con, user, project_id)
    return SessionRepo(con).list(project_id)


@router.get("/sessions/{session_id}/asks")
def list_asks(session_id: str, con: Con, user: Me):
    """The chat's questions, oldest first, each with the passages search found then:
    {id, project_id, session_id, pdf_id, pdf_name, q, result, created, searched}. `result` is a GET /search response;
    its passages have `gone` set when their document was deleted since."""
    get_session(con, user, session_id)
    return AskRepo(con).list(session_id)


@router.patch("/sessions/{session_id}")
def rename_session(session_id: str, body: SessionPatch, con: Con, user: Me):
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(422, "title is required")
    with con:
        get_session(con, user, session_id)
        SessionRepo(con).rename(session_id, title)
        limits.keep_text(con, user)
    return get_session(con, user, session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, con: Con, user: Me):
    """Delete the chat with its questions."""
    with con:
        get_session(con, user, session_id)
        SessionRepo(con).delete(session_id)
    return Response(status_code=204)


@router.post("/projects/{project_id}/asks")
def create_ask(project_id: str, body: NewAsk, con: Con, user: Me):
    """Search for `q` (in `pdf_id` only, if given) and save the question with what was found, in chat `session_id`,
    or in a new chat titled after it. The question goes in the body, so it stays out of the access log."""
    q = body.q.strip()
    if not q:
        raise HTTPException(422, "q is required")
    check_scope(con, user, project_id, body.pdf_id)
    if body.session_id is not None and get_session(con, user, body.session_id)["project_id"] != project_id:
        raise HTTPException(404, "no such chat in this project")
    limits.searches.use(user)
    result = search_to_keep(con, project_id, q, body.pdf_id)
    with con:
        session = SessionRepo(con).get(body.session_id) if body.session_id else None
        if session is None:  # a new chat, or one deleted while this search ran
            session = SessionRepo(con).create(project_id, q)
        ask = AskRepo(con).create(session, body.pdf_id, q, result)
        limits.keep_text(con, user)
    return ask


@router.post("/asks/{ask_id}/rerun")
def rerun_ask(ask_id: str, con: Con, user: Me):
    """Search for a saved question again and keep the new passages in its place."""
    ask = get_ask(con, user, ask_id)
    limits.searches.use(user)
    result = search_to_keep(con, ask["project_id"], ask["q"], ask["pdf_id"])
    with con:
        AskRepo(con).set_result(ask_id, result)
        limits.keep_text(con, user)
    return get_ask(con, user, ask_id)
