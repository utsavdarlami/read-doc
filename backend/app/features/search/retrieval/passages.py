"""Finding the passages that answer a question: rank chunks, rerank the best, drop weak ones, split off headings."""

import os
import sqlite3
from typing import Protocol

import numpy as np

from app.features.documents.repo import BlockRepo
from app.features.search.repo import ChunkRepo
from app.features.search.retrieval.chunking import split_heading
from app.features.search.retrieval.indexing import INDEX
from app.features.search.retrieval.lines import add_lines
from app.features.search.retrieval.ranking import reranked, search

RERANK_CANDIDATES = 30  # the fused top this many go to the reranker: ~1.3 s on the GTX 1660 with paragraph chunks
# Reranked results scoring below this are not returned (relevance is 0..1). Without reranker scores (it was off or
# too slow) nothing can be judged, so nothing is dropped.
MIN_RELEVANCE = float(os.environ.get("MIN_RELEVANCE", "0.5"))


class QueryModels(Protocol):
    """The models a search asks for help (pipeline.Pipeline). Each returns None when it didn't answer in time."""

    def embed_query(self, q: str) -> np.ndarray | None: ...

    def rerank(self, q: str, passages: list[str]) -> np.ndarray | None: ...


def find_passages(
    con: sqlite3.Connection,
    models: QueryModels,
    project_id: str,
    q: str,
    *,
    pdf_id: str | None = None,
    limit: int = 10,
    rerank: bool = True,
) -> dict:
    """The passages matching `q` in a project (or one PDF of it), best first, as GET /search returns them:
    {results, semantic, reranked, weak, min_relevance, unindexed}.

    With `rerank`, the best RERANK_CANDIDATES go through the reranker and are re-sorted by its `relevance` (0..1);
    those below MIN_RELEVANCE are left out and counted in `weak`. Each result's text is also given as `heading` (its
    section path, or None) and `body`, and `line` is the one line of it that answers, if one clearly does (lines.py; always
    None without the reranker). `semantic` is false when the query wasn't embedded in time (keyword ranking
    only); `reranked` is false when reranking was off or didn't answer. `unindexed` lists the project's PDFs search
    can't see yet."""
    qvec = models.embed_query(q)
    candidates = max(limit, RERANK_CANDIDATES) if rerank else limit
    hits = search(con, project_id, q, qvec, pdf_id=pdf_id, limit=candidates)
    scores = models.rerank(q, [h["text"] for h in hits]) if rerank and hits else None
    results, weak = _strong(reranked(hits, scores), judged=scores is not None)
    results = _with_headings(con, results[:limit])
    if scores is None:
        results = [{**r, "line": None} for r in results]
    else:
        add_lines(con, results, lambda lines: models.rerank(q, lines))
    return {
        "results": results,
        "semantic": qvec is not None,
        "reranked": scores is not None,
        "weak": weak,
        "min_relevance": MIN_RELEVANCE,
        "unindexed": ChunkRepo(con).unindexed(INDEX, project_id),
    }


def _strong(results: list[dict], judged: bool) -> tuple[list[dict], int]:
    """The results the reranker scored at least MIN_RELEVANCE, and how many it left out. Unjudged ones all stay."""
    if not judged:
        return results, 0
    kept = [r for r in results if r["relevance"] >= MIN_RELEVANCE]
    return kept, len(results) - len(kept)


def _with_headings(con: sqlite3.Connection, results: list[dict]) -> list[dict]:
    """Each result with its text split into `heading` and `body`, which needs the chunk's first block."""
    firsts = BlockRepo(con).get_many([r["block_ids"][0] for r in results if r["block_ids"]])
    for r in results:
        first = firsts.get(r["block_ids"][0]) if r["block_ids"] else None
        r["heading"], r["body"] = split_heading(r["text"], first)
    return results
