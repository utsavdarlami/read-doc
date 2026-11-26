"""Search over documents by meaning and by keyword.

Blocks are grouped into paragraph-sized chunks (each led by its section's heading path), embedded with EmbeddingGemma 2 by the worker
(worker/worker/embedder.py; this process loads no model) and stored in SQLite beside an FTS5 keyword index. A search ranks chunks both ways and merges the two lists by rank
(reciprocal rank fusion), so exact terms and paraphrases both find their passage; without a query vector (the query
worker is down or slow) it ranks by keyword alone. Results cite block ids.
"""

import hashlib
import logging
import os
import re
import sqlite3

import numpy as np

from app.db import BlockRepo, ChunkRepo, PdfRepo

# Must match worker/worker/embedder.py: stored vectors and query vectors have to come from the same model.
MODEL = "google/embeddinggemma-2"
DIM = 256  # Matryoshka truncation: near full quality (68.5 -> 67.8 on English MTEB) at a third of the size
# Bump CHUNKER when chunk() or embed_input() changes. Chunks are stored under INDEX, so after a bump every PDF
# counts as unindexed and the reconciler re-chunks and re-embeds it once; search uses only chunks under INDEX.
CHUNKER = 4  # 2: heading paths, furniture dropped, sentences whole; 3: one-page documents keep sections; 4: paragraphs
INDEX = f"{MODEL}+chunker{CHUNKER}"
# A chunk is a paragraph: one docling text block, with blocks too small to mean much alone (labels, prices, list
# items, one-line captions) joined to their neighbours until it reaches MIN_CHARS. A join never makes a chunk longer
# than MAX_CHARS; a single longer block stays whole.
MIN_CHARS = 200
MAX_CHARS = 2000
SKIP = {"page_header", "page_footer"}
HEADINGS = {"title", "section_header"}
RRF_K = 60  # the usual constant: damps the weight of the very top ranks
# Left out of keyword search: they match nearly every chunk. Common English function words only; the porter
# tokenizer stems the rest, so content words like "space" or "people" stay.
STOPWORDS = frozenset("""a about above after again all am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having he her here
hers how i if in into is it its itself just me more most my no nor not of off on once only or other our ours out over
own same she should so some such than that the their theirs them then there these they this those through to too under
until up us very was we were what when where which while who whom why will with would you your yours""".split())
POOL = 50  # candidates taken from each ranking before merging
RERANK_CANDIDATES = 30  # the fused top this many go to the reranker: ~1.3 s on the GTX 1660 with paragraph chunks
# Reranked results scoring below this are not returned (relevance is 0..1). Without reranker scores (it was off or
# too slow) nothing can be judged, so nothing is dropped.
MIN_RELEVANCE = float(os.environ.get("MIN_RELEVANCE", "0.5"))

# Headings. docling labels every heading section_header with no level, so the level comes from the text: "4.2 …" is
# level 2, "Abstract" or "References" level 1. In a paper with numbered sections, other unnumbered headings ("Case 1:
# …", but also figure labels docling calls headings) stay text; in a paper without numbers, every heading is level 1.
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*|[A-Z](?:\.\d+)+)\.?(?:\s|$)")
TOP_LEVEL = {"abstract", "introduction", "relatedwork", "background", "method", "methods", "methodology", "results",
             "discussion", "conclusion", "conclusions", "limitations", "futurework", "acknowledgments",
             "acknowledgements", "references", "bibliography", "appendix", "appendices", "keywords", "ccsconcepts"}
# Page furniture docling misses ("Manuscript submitted to ACM" as a footnote, the running title as a heading): short
# text repeated on this many pages of a document.
FURNITURE_PAGES = 3
FURNITURE_LEN = 120
SENTENCE_END = re.compile(r"[.!?:;)\]\"”']$")

log = logging.getLogger(__name__)


def furniture(blocks: list[dict]) -> set[str]:
    """Texts that repeat on FURNITURE_PAGES or more pages: running heads and footers, not content."""
    pages: dict[str, set[int]] = {}
    for b in blocks:
        text = b["text"].strip()
        if text and len(text) <= FURNITURE_LEN:
            pages.setdefault(text, set()).add(b["page"])
    return {t for t, p in pages.items() if len(p) >= FURNITURE_PAGES}


def heading_level(text: str, path: list[tuple[int, str]], front: bool, numbered_doc: bool) -> int | None:
    """The heading's level (1 = top) given the headings above it as (level, text), or None for a heading
    that names no section and is kept as text: on the first page of a multi-page document (`front`), the title and
    author names before the first real section; and in a document with numbered sections (`numbered_doc`), every other unnumbered heading,
    because docling also labels figure labels and stray lines as headings."""
    if m := NUMBERED.match(text):
        return m.group(1).count(".") + 1
    if re.sub(r"[^a-z]", "", text.lower()) in TOP_LEVEL:
        return 1
    if numbered_doc or (front and not path):
        return None
    return 1


def chunk(blocks: list[dict]) -> list[dict]:
    """Groups blocks (in reading order) into paragraph-sized chunks {page, top, block_ids, text}.

    Each chunk is one paragraph under its section's heading path ("4 Results > 4.2 Strategies"), which starts its
    text, so the embedder and reranker know where it sits. A block becomes its own chunk once the current one has
    MIN_CHARS; smaller pieces are joined (a price to its item, list items to each other), and a short piece left at
    the end of a section joins the chunk before it. Chunks never cross a heading, and never split a sentence (docling
    splits a paragraph at a page or column break; those halves are joined, up to 2x MAX_CHARS). A heading's own
    block goes into the first chunk under it. Headings that name no section (see heading_level) are kept as text.
    Page furniture is dropped. docling gives a paragraph split across columns as several blocks with the same text;
    the repeats only add their ids, so the text appears once."""
    skip = furniture(blocks)
    numbered_doc = sum(1 for b in blocks if b["label"] in HEADINGS and NUMBERED.match(b["text"].strip())) >= 2
    # Front matter (title, authors) is a multi-page document's first page. A one-page document (a receipt, a letter)
    # has only a first page, and its headings are its sections ("Order summary", "Item details").
    multi_page = bool(blocks) and blocks[-1]["page"] != blocks[0]["page"]
    out: list[dict] = []
    cur: dict | None = None
    path: list[tuple[int, str]] = []
    section = 0  # bumped at each heading: chunks of different sections never merge
    last = ""

    def start(b: dict) -> dict:
        c = {"page": b["page"], "top": b["box"][1], "block_ids": [], "head": " > ".join(t for _, t in path),
             "body": [], "size": 0, "section": section}
        out.append(c)
        return c

    for b in blocks:
        text = b["text"].strip()
        if b["label"] in SKIP or not text or text in skip:
            continue
        if text == last and cur:
            cur["block_ids"].append(b["id"])
            continue
        last = text
        level = heading_level(text, path, multi_page and b["page"] == blocks[0]["page"], numbered_doc) if b["label"] in HEADINGS else None
        if level is not None:
            path = [p for p in path if p[0] < level] + [(level, text)]
            section += 1
            if cur is None or cur["body"]:
                cur = start(b)
            cur["head"], cur["section"] = " > ".join(t for _, t in path), section
            cur["block_ids"].append(b["id"])
            continue
        if cur is not None and cur["body"]:
            continues = not SENTENCE_END.search(cur["body"][-1]) and text[:1].islower()
            if not (continues or cur["size"] < MIN_CHARS) or cur["size"] + len(text) > MAX_CHARS * (2 if continues else 1):
                cur = None
        if cur is None:
            cur = start(b)
        cur["body"].append(text)
        cur["size"] += len(text)
        cur["block_ids"].append(b["id"])

    merged: list[dict] = []
    for c in out:
        prev = merged[-1] if merged else None
        if (prev and c["size"] < MIN_CHARS and c["body"] and prev["section"] == c["section"]
                and prev["size"] + c["size"] <= MAX_CHARS):
            prev["body"] += c["body"]
            prev["size"] += c["size"]
            prev["block_ids"] += c["block_ids"]
        else:
            merged.append(c)
    return [{"page": c["page"], "top": c["top"], "block_ids": c["block_ids"],
             "text": "\n".join(filter(None, [c["head"], *c["body"]]))} for c in merged]


def title(name: str) -> str:
    return re.sub(r"\.pdf$", "", name, flags=re.I)


def embed_input(pdf_name: str, text: str) -> str:
    """What the embedder sees for a chunk: the document's title gives short chunks their context."""
    return f"title: {title(pdf_name)} | text: {text}"


def index(con: sqlite3.Connection, pdf_id: int, new_vectors: dict[str, bytes] | None = None) -> list[tuple[str, str]]:
    """(Re)builds the PDF's search chunks. A chunk whose embedder input hasn't changed keeps its stored vector, and
    `new_vectors` (by hash of the embedder input, from the worker) fill in the rest. The hash covers the title too,
    so renaming a document re-embeds its chunks. If every chunk has a vector the chunks are saved and this returns
    []; otherwise nothing is written and it returns the (hash, embedder input) still to embed. The caller commits."""
    pdf = PdfRepo(con).get(pdf_id)
    if pdf is None:
        return []
    chunks = chunk(BlockRepo(con).list(pdf_id))
    known = ChunkRepo(con).vectors_by_hash(pdf_id, INDEX) | (new_vectors or {})
    missing: dict[str, str] = {}
    for c in chunks:
        text = embed_input(pdf["name"], c["text"])
        c["hash"] = hashlib.sha1(text.encode()).hexdigest()
        if c["hash"] in known:
            c["vec"] = known[c["hash"]]
        else:
            missing[c["hash"]] = text
    if missing:
        return list(missing.items())
    ChunkRepo(con).replace(pdf_id, INDEX, chunks)
    return []


def search(con: sqlite3.Connection, project_id: int, q: str, qvec: np.ndarray | None, *, pdf_id: int | None = None,
           limit: int = 10) -> list[dict]:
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
            rankings = [[cid for cid in keyword if sims.get(cid, floor) >= floor],
                        sorted(sims, key=lambda cid: -sims[cid])[:POOL]]
    score = fuse(rankings)
    top = sorted(score, key=lambda cid: -score[cid])[:limit]
    rows = repo.get_many(top) if top else {}
    return [{**rows[cid], "score": round(score[cid], 5),
             "similarity": round(sims[cid], 4) if cid in sims else None} for cid in top]


def split_heading(text: str, first: dict | None) -> tuple[str | None, str]:
    """A chunk's text as (heading path, body). chunk() puts the path on the first line when the section has one; it
    is there if the chunk's first block is a heading, or if the text doesn't start with that block's own text (a long
    section's later chunks repeat the path). `first` is the chunk's first block, None if it's gone."""
    head, _, body = text.partition("\n")
    if first is None or not body:
        return None, text
    if first["label"] in HEADINGS or not text.startswith(first["text"].strip()):
        return head, body
    return None, text


def reranked(hits: list[dict], scores: np.ndarray | None) -> list[dict]:
    """`hits` sorted by the reranker's scores, best first, each with its score as `relevance` (0..1); without scores
    (reranking off or unavailable) the order stays and `relevance` is None."""
    if scores is None:
        return [{**h, "relevance": None} for h in hits]
    order = np.argsort(-scores, kind="stable")
    return [{**hits[i], "relevance": round(float(scores[i]), 4)} for i in order]


def similarities(repo: ChunkRepo, project_id: int, qvec: np.ndarray, pdf_id: int | None) -> dict[int, float]:
    """Cosine of the query vector with every chunk in scope, by chunk id (all vectors are unit length)."""
    ids, vecs = repo.vectors(project_id, INDEX, pdf_id)
    if not ids:
        return {}
    # ponytail: brute-force scan of every vector in the project; fine to ~100k chunks, then sqlite-vec or FAISS.
    matrix = np.frombuffer(b"".join(vecs), dtype=np.float32).reshape(len(ids), DIM)
    return dict(zip(ids, (matrix @ qvec).tolist()))


def keywords(q: str) -> list[str]:
    """The words of `q` worth matching: stopwords dropped, unless that leaves nothing ("the who")."""
    words = re.findall(r"\w+", q)
    return [w for w in words if w.lower() not in STOPWORDS] or words


def by_keyword(repo: ChunkRepo, project_id: int, q: str, pdf_id: int | None) -> list[int]:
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
