"""The Redis side of the contract with the workers (worker/): queue, stream and job names, and how to reach Redis.

The worker has its own copy of the names it needs (no shared package, by design); worker/tests/test_jobs.py checks that
the two sides agree. Depends only on redis, rq and numpy, so that test can load it.
"""

import json
import logging
import os
import time

import numpy as np
import redis
from rq import Queue
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq.registry import FailedJobRegistry

log = logging.getLogger(__name__)

# Queues, and the worker functions their jobs run (enqueued by name: the API never imports worker code).
GPU_QUEUE = "gpu"  # the GPU worker: segmenting, document embeddings and extraction, one job at a time
QUERY_QUEUE = "query"  # the query worker: search queries only, so a search never waits behind docling
RERANK_QUEUE = "rerank"  # the rerank worker: re-scores search candidates, for the same reason
SEGMENT_CHUNK = "worker.parse.segment.segment_chunk"
EMBED_TEXTS = "worker.search.embedder.embed_texts"
EXTRACT = "worker.extract.extractor.extract_job"
EMBED_QUERY = "worker.search.embedder.embed_query"
RERANK = "worker.search.reranker.rerank"

# Results: the workers XADD to this stream; the API's consumer group saves them.
STREAM = "pr:results"
GROUP = "db-writer"
DROPPED = "pr:dropped"  # the last results the API gave up saving, for GET /status (backend only)
KEEP_DROPPED = 100

HOUR = 3600
DAY = 24 * HOUR
QUERY_WAIT = 2  # seconds a search waits for its query vector before ranking by keyword alone
QUERY_TIMEOUT = 60  # seconds a query job may run (loading nothing, it takes milliseconds)
# Seconds a search waits for reranking (~1.3 s for 20 candidates on the GTX 1660) before returning the fused order.
# Searches arriving together queue up in the one rerank worker; the late ones get the fused order.
RERANK_WAIT = 5


def connect() -> redis.Redis:
    """Redis from REDIS_HOST/REDIS_PORT/REDIS_PASSWORD (the password lives in the app's uncommitted `.env`)."""
    return redis.Redis(
        host=os.environ.get("REDIS_HOST", "localhost"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        password=os.environ.get("REDIS_PASSWORD") or None,
        socket_timeout=10,  # longer than the results consumer's blocking read
        health_check_interval=30,
    )


def record_drop(r: redis.Redis, entry_id: str, entry: dict, reason: str) -> None:
    """Remember a result that was dropped, without its payload (blocks or vectors)."""
    keep = {k: entry[k] for k in ("type", "pdf_id", "start", "end", "model", "extraction_id", "run") if k in entry}
    r.lpush(DROPPED, json.dumps({"id": entry_id, **keep, "reason": reason, "at": int(time.time())}))
    r.ltrim(DROPPED, 0, KEEP_DROPPED - 1)


def fetch_job(r: redis.Redis, job_id: str) -> Job | None:
    try:
        return Job.fetch(job_id, connection=r)
    except NoSuchJobError:
        return None


def delete_job(job: Job) -> None:
    """Remove a finished, failed or abandoned job so its id can be enqueued again. RQ 3 raises ValueError for a job
    whose worker was killed before it recorded the execution; then the job is removed by hand."""
    try:
        job.delete()
    except ValueError as e:
        log.info("job %s: %s; deleting it by hand", job.id, e)
        job.connection.delete(job.key)
        job.connection.zrem(FailedJobRegistry(job.origin, connection=job.connection).key, job.id)


def ask(r: redis.Redis, queue: str, func: str, args: tuple, wait: float, what: str) -> bytes | None:
    """Run `func(*args)` on a worker and wait up to `wait` seconds for its bytes result. None if it doesn't come
    (worker down or busy, Redis down, the job failed); the caller then carries on without it."""
    try:
        job = Queue(queue, connection=r).enqueue_call(
            func,
            args=args,
            timeout=QUERY_TIMEOUT,
            ttl=wait,  # nobody waits for it after that, so don't run it
            result_ttl=QUERY_TIMEOUT,
            failure_ttl=HOUR,
        )
        result = job.latest_result(timeout=wait)
    except redis.RedisError as e:
        log.warning("%s unavailable (%s)", what, e)
        return None
    if result is None or result.type != result.Type.SUCCESSFUL or not isinstance(result.return_value, bytes):
        log.warning("no %s within %ss", what, wait)
        return None
    return result.return_value


def embed_query(r: redis.Redis, q: str, dim: int) -> np.ndarray | None:
    """The query's vector from the query worker, or None if it doesn't come within QUERY_WAIT seconds: search then
    ranks by keyword alone."""
    out = ask(r, QUERY_QUEUE, EMBED_QUERY, (q,), QUERY_WAIT, "query vector")
    vec = np.frombuffer(out, dtype=np.float32) if out is not None else None
    return vec if vec is not None and vec.shape == (dim,) else None


def rerank(r: redis.Redis, q: str, passages: list[str]) -> np.ndarray | None:
    """The reranker's score for each passage (0..1, in order) from the rerank worker, or None if it doesn't come
    within RERANK_WAIT seconds: search then keeps its own order."""
    out = ask(r, RERANK_QUEUE, RERANK, (q, passages), RERANK_WAIT, "reranking")
    scores = np.frombuffer(out, dtype=np.float32) if out is not None else None
    return scores if scores is not None and scores.shape == (len(passages),) else None
