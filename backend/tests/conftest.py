"""Redis is fakeredis, and the workers are fake `jobs` and `embedder` modules run by a real RQ SimpleWorker in this
process, so tests exercise the whole path: upload → queue → worker → stream pr:results → db-writer → library.db.
Embeddings are a hashed bag of words instead of the real model.

The one seam: `pipeline.create` returns an InlinePipeline, which runs no background threads (tests drive the
workers and the consumer with FakeWorker.drain()) and embeds search queries at once.
"""

import base64
import json
import sys
import types
import zlib
from contextlib import closing

import fakeredis
import numpy as np
import pytest
from rq import SimpleWorker, get_current_job
from rq.serializers import JSONSerializer

from app import main, pipeline, state
from app.access import current_user
from app.core.db import Library
from app.features.accounts.repo import UserRepo
from app.features.search import retrieval
from app.pipeline import jobqueue

EMBEDDED: list[str] = []  # every document text the fake embedder was given, to check what gets re-embedded


def fake_embed(texts: list[str]) -> np.ndarray:
    """Texts sharing words point the same way."""
    out = np.zeros((len(texts), retrieval.DIM), dtype=np.float32)
    for row, text in zip(out, texts, strict=True):
        for w in text.lower().split():
            row[zlib.crc32(w.encode()) % retrieval.DIM] += 1  # stable, unlike hash(), so runs agree
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def vectors_for(items: list[tuple[str, str]]) -> dict[str, bytes]:
    """What the worker would send back for (hash, text) items, by hash."""
    EMBEDDED.extend(t for _, t in items)
    vecs = fake_embed([t for _, t in items])
    return {h: v.tobytes() for (h, _), v in zip(items, vecs, strict=True)}


def index_now(library, pdf_id: str) -> None:
    """Index a PDF for search right away, as if the worker had embedded it."""
    with closing(library.connect()) as con, con:
        missing = retrieval.index(con, pdf_id)
        if missing:
            assert retrieval.index(con, pdf_id, vectors_for(missing)) == []


def fake_blocks(pdf_id: str, start: int, end: int) -> list[dict]:
    """What the worker sends for pages start..end: a title and a paragraph per page."""
    return [
        {
            "id": f"{pdf_id}:{p}:{i}",
            "page": p,
            "label": label,
            "text": f"{label[0].upper()}{p}",
            "box": [0.1, 0.05 + i / 2, 0.5, 0.1 + i / 2],
        }
        for p in range(start, end + 1)
        for i, label in enumerate(("title", "paragraph"))
    ]


def fake_rerank(q: str, passages: list[str]) -> np.ndarray:
    """A stand-in reranker: the share of the query's words each passage contains."""
    words = set(q.lower().split())
    return np.array([len(words & set(p.lower().split())) / len(words) for p in passages], dtype=np.float32)


class InlinePipeline(pipeline.Pipeline):
    def start(self) -> None:
        self.results.ensure_group()
        self.scheduler.reconcile()

    def embed_query(self, q: str) -> np.ndarray:
        return fake_embed([q])[0]

    def rerank(self, q: str, passages: list[str]) -> None:
        return None  # as if no rerank worker were running; tests that rerank replace this


def fake_extract(rows: list[dict], schema: dict) -> dict:
    """A stand-in extractor: each single field takes the first row that mentions its name, cited to that row's first
    block; tables and lists come back empty."""
    out = {}
    for key, prop in schema["properties"].items():
        if prop.get("type") == "array":
            out[key] = []
            continue
        row = next((r for r in rows if key.lower() in r["text"].lower()), None)
        out[key] = (
            {"text": row["text"], "confidence": 0.9, "source": [{"block": row["spans"][0][2], "cell": None}]}
            if row
            else None
        )
    return out


class FakeWorker:
    """Stands in for the worker's jobs (worker/worker/parse/, search/ and extract/). Set `convert` to change what
    a chunk returns, or make it raise; `extract` likewise for an extraction."""

    def __init__(self, r):
        self.r, self.calls, self.convert, self.extract = r, [], fake_blocks, fake_extract
        self.extracted: list[tuple[str, int]] = []  # (extraction id, run) of every extraction job run
        sys.modules["worker"] = types.ModuleType("worker")
        jobs = sys.modules["worker.parse.segment"] = types.ModuleType("worker.parse.segment")
        jobs.segment_chunk = self.segment_chunk
        embedder = sys.modules["worker.search.embedder"] = types.ModuleType("worker.search.embedder")
        embedder.embed_texts = self.embed_texts
        reranker = sys.modules["worker.search.reranker"] = types.ModuleType("worker.search.reranker")
        reranker.rerank = lambda q, passages: base64.b64encode(fake_rerank(q, passages).tobytes()).decode()
        embedder.embed_query = lambda q: base64.b64encode(fake_embed([q])[0].tobytes()).decode()
        extractor = sys.modules["worker.extract.extractor"] = types.ModuleType("worker.extract.extractor")
        extractor.extract_job = self.extract_job

    def extract_job(self, extraction_id, run, pdf_id, rows, schema):
        self.extracted.append((extraction_id, run))
        entry = {"v": "1", "pdf_id": pdf_id, "extraction_id": extraction_id, "run": run}
        try:
            result = self.extract(rows, schema)
            entry |= {"type": "extraction", "result": json.dumps(result), "stats": "{}", "model": "fake"}
        except RuntimeError as e:
            entry |= {"type": "extraction_error", "error": str(e)}
        get_current_job().connection.xadd(jobqueue.STREAM, entry)

    def segment_chunk(self, pdf_id, start, end):
        self.calls.append((start, end))
        entry = {"v": "1", "pdf_id": pdf_id, "start": start, "end": end}
        try:
            entry |= {"type": "blocks", "blocks": json.dumps(self.convert(pdf_id, start, end))}
        except RuntimeError as e:  # a bad PDF, reported like the real worker does
            entry |= {"type": "error", "error": str(e)}
        get_current_job().connection.xadd(jobqueue.STREAM, entry)

    def embed_texts(self, pdf_id, items):
        vectors = vectors_for(items)
        get_current_job().connection.xadd(
            jobqueue.STREAM,
            {
                "v": "1",
                "type": "embeddings",
                "pdf_id": pdf_id,
                "model": retrieval.MODEL,
                "hashes": json.dumps(list(vectors)),
                "vecs": b"".join(vectors.values()),
            },
        )

    def run_jobs(self, queue=jobqueue.GPU_QUEUE) -> None:
        queues = [jobqueue.open_queue(queue, self.r)]
        SimpleWorker(queues, connection=self.r, serializer=JSONSerializer).work(burst=True)

    def drain(self) -> None:
        """Run queued jobs and save their results until nothing is left."""
        for _ in range(100):
            self.run_jobs()
            if not state.pipe.results.consume() and not state.pipe.scheduler.queue.count:
                break


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = fakeredis.FakeRedis()
    monkeypatch.setattr(pipeline, "create", lambda library: InlinePipeline(library, r))
    EMBEDDED.clear()
    yield r
    for name in (
        "worker",
        "worker.parse.segment",
        "worker.search.embedder",
        "worker.search.reranker",
        "worker.extract.extractor",
    ):
        sys.modules.pop(name, None)


@pytest.fixture
def worker(redis):
    return FakeWorker(redis)


@pytest.fixture
def library(tmp_path, monkeypatch) -> Library:
    """An empty library in a temporary folder, used by the app, with one user (`user`) whom every request is from
    unless a test signs in for real (test_accounts.py)."""
    lib = Library(tmp_path)
    lib.init()
    monkeypatch.setattr(state, "library", lib)
    with closing(lib.connect()) as con, con:
        user = UserRepo(con).create("tester", "tester@example.com", "unused", admin=True)
    main.app.dependency_overrides[current_user] = lambda: user | {"token_id": None}
    yield lib
    main.app.dependency_overrides.pop(current_user, None)


@pytest.fixture
def user(library) -> dict:
    with closing(library.connect()) as con:
        return UserRepo(con).password_of("tester")[0]
