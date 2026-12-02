"""Ranking chunks for a query: by meaning (cosine), by keyword (BM25), merged by rank, and re-sorted by the reranker."""

import re
import sqlite3

import numpy as np

from app.features.search.repo import ChunkRepo
from app.features.search.retrieval.indexing import DIM, INDEX

RRF_K = 60  # the usual constant: damps the weight of the very top ranks
# Left out of keyword search: they match nearly every chunk. Common English function words only; the porter
# tokenizer stems the rest, so content words like "space" or "people" stay.
STOPWORDS = frozenset(
    """a about above after again all am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having he her here
hers how i if in into is it its itself just me more most my no nor not of off on once only or other our ours out over
own same she should so some such than that the their theirs them then there these they this those through to too under
until up us very was we were what when where which while who whom why will with would you your yours""".split()
)
POOL = 50  # candidates taken from each ranking before merging


def search(
    con: sqlite3.Connection,
    project_id: str,
    q: str,
    qvec: np.ndarray | None,
    *,
    pdf_id: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """The best chunks for `q` in a project (or one PDF of it), by meaning (when there is a query vector `qvec`) and
    by keyword, merged by rank. With a query vector, a keyword match stays only if its cosine is at least the median
    over the chunks searched: an exact term the meaning ranking missed is kept, a passage that merely shares common
    words is dropped. Each result carries its cosine as `similarity` (None without a query vector)."""
    repo = ChunkRepo(con)
    keyword = by_keyword(repo, project_id, q, pdf_id)
    rankings, sims = [keyword], {}
    if qvec is not None:
        sims = similarities(repo, project_id, qvec, pdf_id)
        if sims:
            floor = float(np.median(list(sims.values())))
            # A chunk with no vector yet (being re-indexed) can't be vetted, so it stays.
            rankings = [
                [cid for cid in keyword if sims.get(cid, floor) >= floor],
                sorted(sims, key=lambda cid: -sims[cid])[:POOL],
            ]
    score = fuse(rankings)
    top = sorted(score, key=lambda cid: -score[cid])[:limit]
    rows = repo.get_many(top) if top else {}
    return [
        {**rows[cid], "score": round(score[cid], 5), "similarity": round(sims[cid], 4) if cid in sims else None}
        for cid in top
    ]


def reranked(hits: list[dict], scores: np.ndarray | None) -> list[dict]:
    """`hits` sorted by the reranker's scores, best first, each with its score as `relevance` (0..1); without scores
    (reranking off or unavailable) the order stays and `relevance` is None."""
    if scores is None:
        return [{**h, "relevance": None} for h in hits]
    order = np.argsort(-scores, kind="stable")
    return [{**hits[i], "relevance": round(float(scores[i]), 4)} for i in order]


def similarities(repo: ChunkRepo, project_id: str, qvec: np.ndarray, pdf_id: str | None) -> dict[int, float]:
    """Cosine of the query vector with every chunk in scope, by chunk id (all vectors are unit length)."""
    ids, vecs = repo.vectors(project_id, INDEX, pdf_id)
    if not ids:
        return {}
    # ponytail: brute-force scan of every vector in the project; fine to ~100k chunks, then sqlite-vec or FAISS.
    matrix = np.frombuffer(b"".join(vecs), dtype=np.float32).reshape(len(ids), DIM)
    return dict(zip(ids, (matrix @ qvec).tolist(), strict=True))


def keywords(q: str) -> list[str]:
    """The words of `q` worth matching: stopwords dropped, unless that leaves nothing ("the who")."""
    words = re.findall(r"\w+", q)
    return [w for w in words if w.lower() not in STOPWORDS] or words


def by_keyword(repo: ChunkRepo, project_id: str, q: str, pdf_id: str | None) -> list[int]:
    """Chunk ids matching any keyword of `q` (full-text search), best BM25 first."""
    words = keywords(q)
    if not words:
        return []
    # Each word quoted, so FTS5 operators and punctuation in the query are taken literally.
    return repo.keyword(project_id, " OR ".join(f'"{w}"' for w in words), pdf_id, POOL)


def fuse(rankings: list[list[int]]) -> dict[int, float]:
    """Reciprocal rank fusion: a chunk scores by its rank in each list, so being near the top of both wins."""
    score: dict[int, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            score[cid] = score.get(cid, 0) + 1 / (RRF_K + rank + 1)
    return score
