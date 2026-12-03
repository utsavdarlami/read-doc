"""Moves each PDF through processing by enqueueing its next job: the next 10 pages to segment, then its search
indexing. Extractions the user asked for are enqueued the same way, on the same GPU queue. The database says what is done; a job id per step says what is in flight, so nothing is enqueued twice.
`reconcile()` re-enqueues whatever is unfinished with nothing in flight, so no upload is lost even if Redis loses
everything."""

import logging
import sqlite3
import threading
import time
from contextlib import closing

import redis
from rq.job import JobStatus

from app.core.db import Library
from app.features.documents.repo import BlockRepo, PdfRepo
from app.features.extract.layout import rows
from app.features.extract.repo import ExtractionRepo, SchemaRepo
from app.features.extract.rules import rows_payload
from app.features.search import retrieval
from app.features.search.repo import ChunkRepo
from app.limits import ACTIVE_MAX
from app.pipeline.jobqueue import DAY, EMBED_TEXTS, EXTRACT, GPU_QUEUE, SEGMENT_CHUNK, delete_job, fetch_job, open_queue

log = logging.getLogger(__name__)

CHUNK = 10  # pages per job, so blocks show up progressively and users take turns
MAX_ATTEMPTS = 3  # per job: a PDF that keeps killing the worker is given up on instead of looping
# Ten pages take ~30 s on the GPU, a minute or two on CPU. Also how long a job from a crashed worker waits before it
# can be re-enqueued: SimpleWorker doesn't heartbeat during a job, so RQ only calls it abandoned after timeout + 60 s.
JOB_TIMEOUT = 10 * 60
STALE = 120  # seconds a finished job's result may wait in the stream before it is assumed lost
RESULT_TTL = STALE  # so finished jobs are kept no longer: they hold the text they were given
FAILURE_TTL = 7 * DAY  # failed jobs and attempt counters, for looking into what went wrong
IN_FLIGHT = {JobStatus.QUEUED, JobStatus.STARTED, JobStatus.DEFERRED, JobStatus.SCHEDULED}


def chunk_job(pdf_id: str, start: int) -> str:
    return f"pr-seg-{pdf_id}-{start}"


def index_job(pdf_id: str) -> str:
    return f"pr-emb-{pdf_id}"


def extract_job(extraction_id: str, run: int) -> str:
    """Each run has its own job: a re-run right after a run finishes mustn't be taken for that run's result."""
    return f"pr-ext-{extraction_id}-{run}"


def attempts_key(job_id: str) -> str:
    return f"pr:attempts:{job_id}"


class Scheduler:
    def __init__(self, library: Library, r: redis.Redis):
        self.library, self.r = library, r
        self.queue = open_queue(GPU_QUEUE, r)
        self._lock = threading.Lock()  # the results consumer and the reconciler both submit

    def submit(self, pdf_id: str) -> None:
        """Enqueue the PDF's next step unless it is in flight or has to wait its turn. Never raises on Redis errors: the reconciler retries."""
        try:
            with self._lock:
                self._submit(pdf_id)
        except redis.RedisError as e:
            log.warning("can't enqueue pdf %s yet (%s); the reconciler will retry", pdf_id, e)

    def retry(self, pdf_id: str) -> None:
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

    def reparse(self, pdf_id: str) -> None:
        """After the user restarts segmenting (`PdfRepo.restart`): fresh jobs and attempts for every chunk and the
        indexing, since the earlier ones finished and would otherwise look like results still on their way."""
        with closing(self.library.connect()) as con:
            pdf = PdfRepo(con).get(pdf_id)
        if pdf is None:
            return
        try:
            for start in range(1, pdf["pages"] + 1, CHUNK):
                self.forget(chunk_job(pdf_id, start))
            self.forget(index_job(pdf_id))
        except redis.RedisError as e:
            log.warning("can't reset jobs for pdf %s (%s); the reconciler will retry", pdf_id, e)
        self.submit(pdf_id)

    def pause(self, user_id: str) -> None:
        """Take a suspended user's waiting jobs out of the queue. One that is running finishes (at most CHUNK pages or
        one extraction). `_submit` and `extract` enqueue nothing more for them; once they're back, the reconciler
        does."""
        with closing(self.library.connect()) as con:
            mine = {pdf_id for owner, pdf_id in PdfRepo(con).owners() if owner == user_id}
            jobs = [chunk_job(i, PdfRepo(con).get(i)["done"] + 1) for i in mine] + [index_job(i) for i in mine]
            jobs += [extract_job(e["id"], e["run"]) for e in ExtractionRepo(con).queued() if e["pdf_id"] in mine]
        try:
            with self._lock:
                for job_id in jobs:
                    job = fetch_job(self.r, job_id)
                    if job is not None and job.get_status() == JobStatus.QUEUED:
                        self.forget(job_id)
        except redis.RedisError as e:
            log.warning("can't take user %s's jobs out of the queue (%s)", user_id, e)

    def reconcile(self) -> None:
        """Re-enqueue every PDF that is unfinished or unindexed with nothing in flight: after a restart, a worker
        crash, lost Redis data, or a change of embedding model."""
        self.queue.started_job_registry.cleanup()  # moves jobs of dead workers to failed
        with closing(self.library.connect()) as con:
            todo = PdfRepo(con).unfinished() + ChunkRepo(con).unindexed(retrieval.INDEX)
        for pdf_id in dict.fromkeys(todo):
            try:
                self.submit(pdf_id)
            except Exception:  # one PDF's broken data mustn't stop the others from being re-enqueued
                log.exception("reconcile: pdf %s", pdf_id)
        self.forget_deleted()
        with closing(self.library.connect()) as con:
            queued = [e["id"] for e in ExtractionRepo(con).queued()]
        for extraction_id in queued:
            try:
                self.extract(extraction_id)
            except Exception:
                log.exception("reconcile: extraction %s", extraction_id)

    def forget_deleted(self) -> None:
        """Remove the jobs, waiting or ended, of documents and extractions that no longer exist: they hold text from them.
        One that is running ends within JOB_TIMEOUT; its result is dropped and the job goes after RESULT_TTL."""
        q = self.queue
        jobs = {*q.get_job_ids(), *q.failed_job_registry.get_job_ids(), *q.finished_job_registry.get_job_ids()}
        with closing(self.library.connect()) as con:
            gone = [j for j in jobs if not self._exists(con, j)]
        for job_id in gone:
            try:
                with self._lock:
                    self.forget(job_id)
            except Exception:  # one job's broken record mustn't stop the rest
                log.exception("can't remove job %s of a deleted document", job_id)
        if gone:
            log.info("removed %s jobs of deleted documents", len(gone))

    @staticmethod
    def _exists(con: sqlite3.Connection, job_id: str) -> bool:
        """Whether what the job is for is still there (chunk_job, index_job and extract_job make the ids)."""
        _, kind, what = job_id.split("-", 2)
        if kind == "ext":
            return ExtractionRepo(con).get(what.rpartition("-")[0]) is not None
        return PdfRepo(con).get(what.rpartition("-")[0] if kind == "seg" else what) is not None

    def extract(self, extraction_id: str) -> None:
        """Enqueue the extraction's current run unless it is in flight: the document's rows of text and the schema
        go with the job, so the worker never reads the database. Never raises on Redis errors: the reconciler
        retries."""
        with closing(self.library.connect()) as con:
            extraction = ExtractionRepo(con).get(extraction_id)
            if extraction is None or extraction["status"] != "queued" or PdfRepo(con).suspended(extraction["pdf_id"]):
                return
            schema = SchemaRepo(con).get(extraction["schema_id"])
            payload = rows_payload(rows(BlockRepo(con).list(extraction["pdf_id"], lines=True)))
        run = extraction["run"]
        args = (extraction_id, run, extraction["pdf_id"], payload, schema["json"])
        try:
            with self._lock:
                ok = self._enqueue(extract_job(extraction_id, run), EXTRACT, args)
        except redis.RedisError as e:
            log.warning("can't enqueue extraction %s yet (%s); the reconciler will retry", extraction_id, e)
            return
        if not ok:
            self.fail_extraction(extraction_id, run, f"failed {MAX_ATTEMPTS} times (the worker crashed or timed out)")

    def position(self, extraction_id: str, run: int) -> dict:
        """Where the run is: {"running": bool, "ahead": jobs before it in the queue}, or {} if Redis can't say."""
        try:
            job = fetch_job(self.r, extract_job(extraction_id, run))
            if job is None:
                return {}
            if job.get_status() == JobStatus.STARTED:
                return {"running": True, "ahead": 0}
            at = job.get_position()
            return {"running": False, "ahead": at} if at is not None else {}
        except redis.RedisError:
            return {}

    def fail_extraction(self, extraction_id: str, run: int | None, error: str) -> None:
        with closing(self.library.connect()) as con, con:
            ExtractionRepo(con).fail(extraction_id, run, error)
        log.error("extraction %s: %s", extraction_id, error)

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

    def _submit(self, pdf_id: str) -> None:
        """The PDF's indexing if it is segmented, and the next pages of its owner's documents whose turn it is: only
        ACTIVE_MAX of one user's are segmented at a time, so a large upload doesn't hold up everyone else."""
        with closing(self.library.connect()) as con:
            pdf = PdfRepo(con).get(pdf_id)
            active = PdfRepo(con).up_next(pdf_id, ACTIVE_MAX)
            suspended = PdfRepo(con).suspended(pdf_id)
        if pdf is None or suspended:
            return
        if pdf["done"] >= pdf["pages"] and not pdf["error"]:
            self._index(pdf_id)
        for p in active:
            self._segment_next(p)

    def _segment_next(self, pdf: dict) -> None:
        start = pdf["done"] + 1
        end = min(start + CHUNK - 1, pdf["pages"])
        if not self._enqueue(chunk_job(pdf["id"], start), SEGMENT_CHUNK, (pdf["id"], start, end)):
            self.fail(pdf["id"], f"pages {start}–{end} failed {MAX_ATTEMPTS} times (the worker crashed or timed out)")

    def _index(self, pdf_id: str) -> None:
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
        self.queue.enqueue_call(
            func,
            args=args,
            job_id=job_id,
            description=job_id,  # not RQ's default, the call with its arguments: the workers log it, and it's people's text
            timeout=JOB_TIMEOUT,
            result_ttl=RESULT_TTL,
            failure_ttl=FAILURE_TTL,
        )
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

    def fail(self, pdf_id: str, error: str) -> None:
        """Mark the PDF failed, so the user sees the error and can retry."""
        with closing(self.library.connect()) as con, con:
            if PdfRepo(con).get(pdf_id):
                PdfRepo(con).set_error(pdf_id, error)
        log.error("pdf %s: %s", pdf_id, error)
