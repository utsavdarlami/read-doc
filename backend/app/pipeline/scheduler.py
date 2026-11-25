"""Moves each PDF through processing by enqueueing its next job: the next 10 pages to segment, then its search
indexing. The database says what is done; a job id per step says what is in flight, so nothing is enqueued twice.
`reconcile()` re-enqueues whatever is unfinished with nothing in flight, so no upload is lost even if Redis loses
everything."""

import logging
import threading
import time
from contextlib import closing

import redis
from rq import Queue
from rq.job import JobStatus

from app import retrieval
from app.db import ChunkRepo, Library, PdfRepo
from app.pipeline.jobqueue import DAY, EMBED_TEXTS, GPU_QUEUE, SEGMENT_CHUNK, delete_job, fetch_job

log = logging.getLogger(__name__)

CHUNK = 10  # pages per job, so blocks show up progressively and users take turns
MAX_ATTEMPTS = 3  # per job: a PDF that keeps killing the worker is given up on instead of looping
# Ten pages take ~30 s on the GPU, a minute or two on CPU. Also how long a job from a crashed worker waits before it
# can be re-enqueued: SimpleWorker doesn't heartbeat during a job, so RQ only calls it abandoned after timeout + 60 s.
JOB_TIMEOUT = 10 * 60
STALE = 120  # seconds a finished job's result may wait in the stream before it is assumed lost
RESULT_TTL = DAY  # finished jobs are kept this long, so a result on its way isn't mistaken for a lost one
FAILURE_TTL = 7 * DAY  # failed jobs and attempt counters, for looking into what went wrong
IN_FLIGHT = {JobStatus.QUEUED, JobStatus.STARTED, JobStatus.DEFERRED, JobStatus.SCHEDULED}


def chunk_job(pdf_id: int, start: int) -> str:
    return f"pr-seg-{pdf_id}-{start}"


def index_job(pdf_id: int) -> str:
    return f"pr-emb-{pdf_id}"


def attempts_key(job_id: str) -> str:
    return f"pr:attempts:{job_id}"


class Scheduler:
    def __init__(self, library: Library, r: redis.Redis):
        self.library, self.r = library, r
        self.queue = Queue(GPU_QUEUE, connection=r)
        self._lock = threading.Lock()  # the results consumer and the reconciler both submit

    def submit(self, pdf_id: int) -> None:
        """Enqueue the PDF's next step unless it is in flight. Never raises on Redis errors: the reconciler retries."""
        try:
            with self._lock:
                self._submit(pdf_id)
        except redis.RedisError as e:
            log.warning("can't enqueue pdf %s yet (%s); the reconciler will retry", pdf_id, e)

    def retry(self, pdf_id: int) -> None:
        """After the user clears an error: fresh jobs and attempts for the failed step, then carry on. (The failed
        job finished by reporting its error, and would otherwise look like a result still on its way.)"""
        with closing(self.library.connect()) as con:
            pdf = PdfRepo(con).get(pdf_id)
        if pdf is None:
            return
        try:
            self.forget(chunk_job(pdf_id, pdf["done"] + 1))
            self.forget(index_job(pdf_id))
        except redis.RedisError as e:
            log.warning("can't reset jobs for pdf %s (%s); the reconciler will retry", pdf_id, e)
        self.submit(pdf_id)

    def reconcile(self) -> None:
        """Re-enqueue every PDF that is unfinished or unindexed with nothing in flight: after a restart, a worker
        crash, lost Redis data, or a change of embedding model."""
        self.queue.started_job_registry.cleanup()  # moves jobs of dead workers to failed
        with closing(self.library.connect()) as con:
            todo = PdfRepo(con).unfinished() + ChunkRepo(con).unindexed(retrieval.MODEL)
        for pdf_id in dict.fromkeys(todo):
            try:
                self.submit(pdf_id)
            except Exception:  # one PDF's broken data mustn't stop the others from being re-enqueued
                log.exception("reconcile: pdf %s", pdf_id)

    def forget(self, job_id: str) -> None:
        """A fresh start for a job: no attempts used, no old job record."""
        self.r.delete(attempts_key(job_id))
        self.drop_job(job_id)

    def drop_job(self, job_id: str) -> None:
        """Remove a job's record (not its attempts), so the id can be enqueued again right away."""
        job = fetch_job(self.r, job_id)
        if job is not None:
            delete_job(job)

    def done(self, job_id: str) -> None:
        """The job's result is saved: its attempts start over next time."""
        self.r.delete(attempts_key(job_id))

    # Steps

    def _submit(self, pdf_id: int) -> None:
        with closing(self.library.connect()) as con:
            pdf = PdfRepo(con).get(pdf_id)
        if pdf is None or pdf["error"]:
            return
        if pdf["done"] < pdf["pages"]:
            self._segment_next(pdf)
        else:
            self._index(pdf_id)

    def _segment_next(self, pdf: dict) -> None:
        start = pdf["done"] + 1
        end = min(start + CHUNK - 1, pdf["pages"])
        if not self._enqueue(chunk_job(pdf["id"], start), SEGMENT_CHUNK, (pdf["id"], start, end)):
            self.fail(pdf["id"], f"pages {start}–{end} failed {MAX_ATTEMPTS} times (the worker crashed or timed out)")

    def _index(self, pdf_id: int) -> None:
        with closing(self.library.connect()) as con, con:
            missing = retrieval.index(con, pdf_id)  # saves the chunks at once when every vector is already known
        if missing and not self._enqueue(index_job(pdf_id), EMBED_TEXTS, (pdf_id, missing)):
            # The PDF stays readable; search skips it. The attempts expire with FAILURE_TTL, then it's tried again.
            log.error("pdf %s: indexing for search failed %s times; giving up for now", pdf_id, MAX_ATTEMPTS)

    def _enqueue(self, job_id: str, func: str, args: tuple) -> bool:
        """Enqueue `func(*args)` as `job_id` unless it is in flight. False when it has used up its attempts."""
        job = fetch_job(self.r, job_id)
        if job is not None:
            if self._busy(job):
                return True
            delete_job(job)
        attempts = self.r.incr(attempts_key(job_id))
        self.r.expire(attempts_key(job_id), FAILURE_TTL)
        if attempts > MAX_ATTEMPTS:
            return False
        self.queue.enqueue_call(func, args=args, job_id=job_id, timeout=JOB_TIMEOUT,
                                result_ttl=RESULT_TTL, failure_ttl=FAILURE_TTL)
        log.info("enqueued %s (attempt %s of %s)", job_id, attempts, MAX_ATTEMPTS)
        return True

    @staticmethod
    def _busy(job) -> bool:
        """Queued or running, or finished so recently that its result is still in the stream."""
        status = job.get_status()
        if status in IN_FLIGHT:
            return True
        ended = job.ended_at.timestamp() if job.ended_at else 0
        return status == JobStatus.FINISHED and time.time() - ended < STALE

    def fail(self, pdf_id: int, error: str) -> None:
        """Mark the PDF failed, so the user sees the error and can retry."""
        with closing(self.library.connect()) as con, con:
            if PdfRepo(con).get(pdf_id):
                PdfRepo(con).set_error(pdf_id, error)
        log.error("pdf %s: %s", pdf_id, error)
