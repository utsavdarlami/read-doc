"""Search over documents by meaning and by keyword.

Blocks are grouped into chunks (a heading and the blocks under it), embedded locally with EmbeddingGemma 2 and
stored in SQLite beside an FTS5 keyword index. A search ranks chunks both ways and merges the two lists by rank
(reciprocal rank fusion), so exact terms and paraphrases both find their passage. Results cite block ids.
"""

import hashlib
import logging
import os
import re
import sqlite3
import threading
from contextlib import closing

import numpy as np

from db import BlockRepo, ChunkRepo, Library, PdfRepo

MODEL = "google/embeddinggemma-2"
DIM = 256  # Matryoshka truncation: near full quality (68.5 -> 67.8 on English MTEB) at a third of the size
MAX_CHARS = 2000  # a chunk grows block by block up to this; a single longer block stays whole
SKIP = {"page_header", "page_footer"}
HEADINGS = {"title", "section_header"}
RRF_K = 60  # the usual constant: damps the weight of the very top ranks
POOL = 50  # candidates taken from each ranking before merging

log = logging.getLogger(__name__)
_model = None
_model_lock = threading.Lock()


def model():
    """Loaded once, on first use: text encoder only (270M of 740M parameters), float32 (the model card rules out
    float16, and CPUs and older GPUs have no fast bfloat16). GPU when there is one; EMBED_DEVICE overrides."""
    global _model
    with _model_lock:
        if _model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            device = os.environ.get("EMBED_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
            _model = SentenceTransformer(
                MODEL, device=device, model_kwargs={"dtype": torch.float32},
                config_kwargs={"vision_config": None, "audio_config": None},
            )
    return _model


def embed(texts: list[str], query: bool = False) -> np.ndarray:
    """Unit-length float32 vectors, one row per text. Documents come already formatted ("title: … | text: …")."""
    # Small batches: docling's models share the GPU, and long chunks in big batches ran out of memory on 6 GB.
    kw = dict(truncate_dim=DIM, normalize_embeddings=True, convert_to_numpy=True, batch_size=4)
    if query:
        return model().encode(texts, prompt_name="SearchQuery", **kw)
    return model().encode(texts, prompt="", **kw)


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


def index(library: Library, pdf_id: int) -> None:
    """(Re)builds the PDF's chunks. Text that hasn't changed keeps its stored vector; only new text is embedded."""
    with closing(library.connect()) as con:
        pdf = PdfRepo(con).get(pdf_id)
        if pdf is None:
            return
        chunks = chunk(BlockRepo(con).list(pdf_id))
        known = ChunkRepo(con).vectors_by_hash(pdf_id, MODEL)
        for c in chunks:
            c["hash"] = hashlib.sha1(c["text"].encode()).hexdigest()
        new = [c for c in chunks if c["hash"] not in known]
        vecs = embed([f"title: {title(pdf['name'])} | text: {c['text']}" for c in new]) if new else []
        for c, v in zip(new, vecs):
            known[c["hash"]] = np.asarray(v, dtype=np.float32).tobytes()
        for c in chunks:
            c["vec"] = known[c["hash"]]
        try:
            with con:
                ChunkRepo(con).replace(pdf_id, MODEL, chunks)
        except sqlite3.IntegrityError:  # deleted while we were embedding
            pass


def index_missing(library: Library, lock: threading.Lock) -> None:
    """Indexes every fully segmented PDF that has no chunks from MODEL: ones from before search existed, or after
    a model change. Holds `lock` (the segmenter's) per PDF, so docling and the embedder never share the GPU."""
    with closing(library.connect()) as con:
        todo = [p for p in map(PdfRepo(con).get, ChunkRepo(con).unindexed(MODEL)) if p and p["done"] >= p["pages"] and not p["error"]]
    for pdf in todo:
        try:
            with lock:
                index(library, pdf["id"])
        except Exception:
            log.exception("indexing pdf %s failed", pdf["id"])


def search(con: sqlite3.Connection, project_id: int, q: str, pdf_id: int | None = None, limit: int = 10) -> list[dict]:
    """The best chunks for `q` in a project (or one PDF of it), by meaning and by keyword, merged by rank."""
    repo = ChunkRepo(con)
    rankings: list[list[int]] = []
    ids, vecs = repo.vectors(project_id, MODEL, pdf_id)
    if ids:
        # ponytail: brute-force scan of every vector in the project; fine to ~100k chunks, then sqlite-vec or FAISS.
        matrix = np.frombuffer(b"".join(vecs), dtype=np.float32).reshape(len(ids), DIM)
        sims = matrix @ embed([q], query=True)[0]
        rankings.append([ids[i] for i in np.argsort(-sims)[:POOL]])
    words = re.findall(r"\w+", q)
    if words:  # each word quoted, so FTS5 operators and punctuation in the query are taken literally
        rankings.append(repo.keyword(project_id, " OR ".join(f'"{w}"' for w in words), pdf_id, POOL))
    score: dict[int, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            score[cid] = score.get(cid, 0) + 1 / (RRF_K + rank + 1)
    top = sorted(score, key=lambda cid: -score[cid])[:limit]
    rows = repo.get_many(top) if top else {}
    return [{**rows[cid], "score": round(score[cid], 5)} for cid in top]
