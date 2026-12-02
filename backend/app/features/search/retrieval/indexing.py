"""Keeping a document's search chunks and their vectors in step with its blocks."""

import hashlib
import re
import sqlite3

from app.features.documents.repo import BlockRepo, PdfRepo
from app.features.search.repo import ChunkRepo
from app.features.search.retrieval.chunking import CHUNKER, chunk

# Must match worker/worker/search/embedder.py: stored vectors and query vectors have to come from the same model.
MODEL = "google/embeddinggemma-2"
DIM = 256  # Matryoshka truncation: near full quality (68.5 -> 67.8 on English MTEB) at a third of the size
INDEX = f"{MODEL}+chunker{CHUNKER}"  # what stored chunks are filed under; search uses only chunks under it


def title(name: str) -> str:
    return re.sub(r"\.pdf$", "", name, flags=re.I)


def embed_input(pdf_name: str, text: str) -> str:
    """What the embedder sees for a chunk: the document's title gives short chunks their context."""
    return f"title: {title(pdf_name)} | text: {text}"


def index(con: sqlite3.Connection, pdf_id: str, new_vectors: dict[str, bytes] | None = None) -> list[tuple[str, str]]:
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
