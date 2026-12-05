"""Search: the passages that match a question, for agents (the MCP server) and scripts. The Ask panel goes through
features/ask, which saves what it finds."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app import limits, state
from app.access import Me, get_pdf, get_project
from app.core.http import Con
from app.features.search.retrieval import find_passages

router = APIRouter(tags=["search"])

QUERY_MAX = 2000  # characters
LIMIT_MAX = 50


class SearchBody(BaseModel):
    q: str = Field(min_length=1, max_length=QUERY_MAX)
    pdf_id: str | None = None
    limit: int = Field(10, ge=1, le=LIMIT_MAX)
    rerank: bool = True


@router.get("/projects/{project_id}/search")
def search(
    project_id: str,
    con: Con,
    user: Me,
    q: Annotated[str, Query(min_length=1, max_length=QUERY_MAX)],
    pdf_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=LIMIT_MAX)] = 10,
    rerank: bool = True,
):
    """Chunks matching `q` by meaning and by keyword, best first, each citing its block ids. With `rerank` (default)
    the best go through the reranker, which reads the question and each passage together, and are re-sorted by its
    `relevance` (0..1); those below MIN_RELEVANCE (env, default 0.5) are left out and counted in `weak`. Each
    result's `text` is also given as `heading` (its section path, or None) and `body`; `line` is the one line of it that
    answers ({text, block_ids, page, box, relevance}: a receipt's item, a table's row), or None. `reranked` is false when it
    was off or didn't answer in time (then `relevance` is None). `semantic` is false when the query worker didn't
    answer in time and results are by keyword alone. `unindexed` lists the project's PDFs that search can't see yet
    (still segmenting or indexing, failed, or without text)."""
    check_scope(con, user, project_id, pdf_id)
    limits.searches.use(user)
    return find_passages(con, state.pipe, project_id, q, pdf_id=pdf_id, limit=limit, rerank=rerank)


@router.post("/projects/{project_id}/search")
def search_post(project_id: str, con: Con, user: Me, body: SearchBody):
    """GET /search with the question in the body, so it stays out of the access log (the MCP server uses this)."""
    check_scope(con, user, project_id, body.pdf_id)
    limits.searches.use(user)
    return find_passages(con, state.pipe, project_id, body.q, pdf_id=body.pdf_id, limit=body.limit, rerank=body.rerank)


def check_scope(con, user: dict, project_id: str, pdf_id: str | None) -> None:
    """404 unless the project is the user's and the document, if one is named, is in it."""
    get_project(con, user, project_id)
    if pdf_id is not None and get_pdf(con, user, pdf_id)["project_id"] != project_id:
        raise HTTPException(404, "no such pdf in this project")
