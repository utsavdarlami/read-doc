"""Document processing through Redis. This process loads no models: the workers on the host do (worker/); this
process hands them work and saves what they send back. See brainstorm/job-queue.md.

    upload ──► Scheduler.submit ──queue "gpu"──► GPU worker: segment 10 pages / embed a PDF's search chunks
    Extract ─► Scheduler.extract ─┘                              / fill a schema from a document's rows
                                                    │ XADD
    library.db ◄── ResultWriter (group db-writer): save, XACK, submit the next step ◄── stream pr:results

    search ──► embed_query ──queue "query"──► query worker (CPU) ──RQ job result──► vector, or keyword-only
           ──► rerank ──queue "rerank"──► rerank worker (GPU) ──RQ job result──► scores, or the fused order

`Pipeline` wires these together and runs the two background loops: the results consumer, and the reconciler.
"""

import logging
import threading
import time

import numpy as np
import redis

from app.core.db import Library
from app.features.search import retrieval
from app.pipeline import jobqueue
from app.pipeline.jobqueue import connect, embed_query
from app.pipeline.results import ResultWriter
from app.pipeline.scheduler import Scheduler

log = logging.getLogger(__name__)

BLOCK_MS = 5000  # how long one read of the stream waits for new results
RECONCILE_EVERY = 60  # seconds
COMPACT_EVERY = 3600  # seconds
MAX_BACKOFF = 30  # seconds between attempts to reach Redis


class Pipeline:
    def __init__(self, library: Library, r: redis.Redis):
        self.r = r
        self.scheduler = Scheduler(library, r)
        self.results = ResultWriter(library, r, self.scheduler)
        self._stop = threading.Event()

    def submit(self, pdf_id: str) -> None:
        self.scheduler.submit(pdf_id)

    def retry(self, pdf_id: str) -> None:
        self.scheduler.retry(pdf_id)

    def reparse(self, pdf_id: str) -> None:
        self.scheduler.reparse(pdf_id)

    def pause(self, user_id: str) -> None:
        self.scheduler.pause(user_id)

    def extract(self, extraction_id: str) -> None:
        self.scheduler.extract(extraction_id)

    def position(self, extraction_id: str, run: int) -> dict:
        return self.scheduler.position(extraction_id, run)

    def embed_query(self, q: str) -> np.ndarray | None:
        return embed_query(self.r, q, retrieval.DIM)

    def rerank(self, q: str, passages: list[str]) -> np.ndarray | None:
        return jobqueue.rerank(self.r, q, passages)

    def start(self) -> None:
        threading.Thread(target=self._consume_forever, name="db-writer", daemon=True).start()
        threading.Thread(target=self._reconcile_forever, name="reconciler", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _consume_forever(self) -> None:
        delay = 1
        while not self._stop.is_set():
            try:
                self.results.ensure_group()
                while not self._stop.is_set():
                    self.results.consume(BLOCK_MS)
                    if self.results.failed:  # don't spin on an entry that won't save
                        self.results.failed = False
                        self._stop.wait(1)
                delay = 1
            except redis.RedisError as e:
                log.warning("results stream unavailable (%s); retrying in %ss", e, delay)
                self._stop.wait(delay)
                delay = min(delay * 2, MAX_BACKOFF)

    def _reconcile_forever(self) -> None:
        compacted = float("-inf")
        while not self._stop.is_set():
            try:
                self.scheduler.reconcile()
                if time.monotonic() - compacted > COMPACT_EVERY:
                    self.r.bgrewriteaof()  # Redis's file on disk is a log, which keeps deleted text until it's rewritten
                    compacted = time.monotonic()
            except redis.RedisError as e:
                log.warning("reconcile: Redis unavailable (%s)", e)
            self._stop.wait(RECONCILE_EVERY)


def create(library: Library) -> Pipeline:
    """The app's pipeline. Tests replace this one function (see tests/conftest.py)."""
    return Pipeline(library, connect())
