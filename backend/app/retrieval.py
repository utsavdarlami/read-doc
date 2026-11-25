"""Search over documents by meaning and by keyword.

Blocks are grouped into chunks (a heading and the blocks under it), embedded with EmbeddingGemma 2 by the worker
(worker/worker/embedder.py; this process loads no model) and stored in SQLite beside an FTS5 keyword index. A search ranks chunks both ways and merges the two lists by rank
(reciprocal rank fusion), so exact terms and paraphrases both find their passage; without a query vector (the query
worker is down or slow) it ranks by keyword alone. Results cite block ids.
"""

import hashlib
import logging
import re
import sqlite3

import numpy as np

from app.db import BlockRepo, ChunkRepo, PdfRepo

# Must match worker/worker/embedder.py: stored vectors and query vectors have to come from the same model.
MODEL = "google/embeddinggemma-2"
DIM = 256  # Matryoshka truncation: near full quality (68.5 -> 67.8 on English MTEB) at a third of the size
MAX_CHARS = 2000  # a chunk grows block by block up to this; a single longer block stays whole
SKIP = {"page_header", "page_footer"}
HEADINGS = {"title", "section_header"}
RRF_K = 60  # the usual constant: damps the weight of the very top ranks
POOL = 50  # candidates taken from each ranking before merging

log = logging.getLogger(__name__)


def chunk(blocks: list[dict]) -> list[dict]:
    """Groups blocks (in reading order) into {page, top, block_ids, text}. A heading starts a chunk, unless the
    current one holds only headings (a title over author names, say); a chunk that gets too long continues in a
    new one, which repeats the heading so it still says what it is about. docling gives a paragraph split across
    columns as several blocks with the same text; the repeats only add their ids, so the text appears once."""
    out: list[dict] = []
    cur: dict | None = None
    heading = last = ""
    for b in blocks:
        text = b["text"].strip()
        if b["label"] in SKIP or not text:
            continue
        if text == last and cur:
            cur["block_ids"].append(b["id"])
            continue
        last = text
        is_heading = b["label"] in HEADINGS
        if cur is None or (is_heading and cur["body"]) or len(cur["text"]) + len(text) > MAX_CHARS:
            cur = {"page": b["page"], "top": b["box"][1], "block_ids": [], "text": "" if is_heading else heading, "body": False}
            out.append(cur)
        if is_heading:
            heading = text
        else:
            cur["body"] = True
        cur["block_ids"].append(b["id"])
        cur["text"] = f"{cur['text']}\n{text}".strip()
    return [{k: v for k, v in c.items() if k != "body"} for c in out]


def title(name: str) -> str:
    return re.sub(r"\.pdf$", "", name, flags=re.I)


def embed_input(pdf_name: str, text: str) -> str:
    """What the embedder sees for a chunk: the document's title gives short chunks their context."""
    return f"title: {title(pdf_name)} | text: {text}"


def index(con: sqlite3.Connection, pdf_id: int, new_vectors: dict[str, bytes] | None = None) -> list[tuple[str, str]]:
    """(Re)builds the PDF's search chunks. Text that hasn't changed keeps its stored vector, and `new_vectors` (by
    hash of the chunk text, from the worker) fill in the rest. If every chunk has a vector the chunks are saved and
    this returns []; otherwise nothing is written and it returns the (hash, embedder input) still to embed.
    The caller commits."""
    pdf = PdfRepo(con).get(pdf_id)
    if pdf is None:
        return []
    chunks = chunk(BlockRepo(con).list(pdf_id))
    known = ChunkRepo(con).vectors_by_hash(pdf_id, MODEL) | (new_vectors or {})
    missing: dict[str, str] = {}
    for c in chunks:
        c["hash"] = hashlib.sha1(c["text"].encode()).hexdigest()
        if c["hash"] in known:
            c["vec"] = known[c["hash"]]
        else:
            missing[c["hash"]] = embed_input(pdf["name"], c["text"])
    if missing:
        return list(missing.items())
    ChunkRepo(con).replace(pdf_id, MODEL, chunks)
    return []


def search(con: sqlite3.Connection, project_id: int, q: str, qvec: np.ndarray | None, *, pdf_id: int | None = None,
           limit: int = 10) -> list[dict]:
    """The best chunks for `q` in a project (or one PDF of it), by meaning (when there is a query vector `qvec`) and
    by keyword, merged by rank."""
    repo = ChunkRepo(con)
    rankings = [by_keyword(repo, project_id, q, pdf_id)]
    if qvec is not None:
        rankings.append(by_meaning(repo, project_id, qvec, pdf_id))
    score = fuse(rankings)
    top = sorted(score, key=lambda cid: -score[cid])[:limit]
    rows = repo.get_many(top) if top else {}
    return [{**rows[cid], "score": round(score[cid], 5)} for cid in top]


def by_meaning(repo: ChunkRepo, project_id: int, qvec: np.ndarray, pdf_id: int | None) -> list[int]:
    """Chunk ids, most similar to the query vector first."""
    ids, vecs = repo.vectors(project_id, MODEL, pdf_id)
    if not ids:
        return []
    # ponytail: brute-force scan of every vector in the project; fine to ~100k chunks, then sqlite-vec or FAISS.
    matrix = np.frombuffer(b"".join(vecs), dtype=np.float32).reshape(len(ids), DIM)
    sims = matrix @ qvec
    return [ids[i] for i in np.argsort(-sims)[:POOL]]


def by_keyword(repo: ChunkRepo, project_id: int, q: str, pdf_id: int | None) -> list[int]:
    """Chunk ids matching any word of `q` (full-text search), best first."""
    words = re.findall(r"\w+", q)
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
