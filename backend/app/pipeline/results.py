"""Saves what the workers send back: the `db-writer` consumer group on the stream `pr:results`. This process is the
only writer to library.db; the workers never touch it.

An entry is acknowledged (XACK) only after it is committed, and saving is idempotent, so an entry read twice (after
a crash) does no harm. It is deleted with that: it holds people's text, which must not outlive the document it is from. Each saved result moves its PDF along through the scheduler.
"""

import json
import logging
import sqlite3
from contextlib import closing

import numpy as np
import redis

from app.core.db import Library
from app.features.documents.repo import BlockRepo, PdfRepo
from app.features.extract.repo import ExtractionRepo
from app.features.search import retrieval
from app.pipeline.jobqueue import GROUP, STREAM, record_drop
from app.pipeline.scheduler import Scheduler, chunk_job, extract_job, index_job

log = logging.getLogger(__name__)

CONSUMER = "api-1"  # one API process; a fixed name means a restart re-reads its own pending entries
BATCH = 10  # entries per read
MAX_DELIVERIES = 3  # an entry that keeps failing to save is dropped, so it can't block the stream
BINARY_FIELDS = {b"vecs"}  # raw float32 bytes; every other field is text


class ResultWriter:
    def __init__(self, library: Library, r: redis.Redis, scheduler: Scheduler):
        self.library, self.r, self.scheduler = library, r, scheduler
        self.backlog = True  # re-read our own unacknowledged entries first
        self.failed = False  # an entry failed to save in the last read
        self._deliveries: dict[str, int] = {}

    def ensure_group(self) -> None:
        try:  # from id 0, so results added before the group existed are read too
            self.r.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except redis.ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise
        self._clear_handled()

    def _clear_handled(self) -> None:
        """Delete what was handled before entries were deleted with their acknowledgement. Everything up to the last one
        read is handled, except what is still pending."""
        group = next(g for g in self.r.xinfo_groups(STREAM) if g["name"] == GROUP.encode())
        pending = self.r.xpending(STREAM, GROUP)["min"]
        last = group["last-delivered-id"].decode()
        if pending:
            self.r.xtrim(STREAM, minid=pending.decode(), approximate=False)
        else:
            self.r.xtrim(STREAM, minid=last, approximate=False)  # all before it
            self.r.xdel(STREAM, last)

    def consume(self, block_ms: int | None = None) -> int:
        """One read of the stream: our own pending entries (left by a crash, or that failed to save) while there are
        any, else new ones, waiting up to `block_ms`. Returns how many entries were handled."""
        entries = self._read("0") if self.backlog else []
        self.backlog = bool(entries)
        if not entries:
            entries = self._read(">", block_ms)
        for entry_id, fields in entries:
            self._handle(entry_id.decode(), decode(fields))
        return len(entries)

    def _read(self, after: str, block_ms: int | None = None) -> list:
        res = self.r.xreadgroup(GROUP, CONSUMER, {STREAM: after}, count=BATCH, block=block_ms)
        return res[0][1] if res else []

    def _handle(self, entry_id: str, entry: dict) -> None:
        try:
            pdf_id = self._save(entry_id, entry)
        except Exception:  # anything in one entry: retry it a few times, then drop it so the stream moves on
            if self._retry_later(entry_id):
                return
            log.exception("saving %s failed %s times; dropping it", entry_id, MAX_DELIVERIES)
            self._give_up(entry_id, entry)
            pdf_id = None
        with self.r.pipeline() as both:  # one transaction
            both.xack(STREAM, GROUP, entry_id)
            both.xdel(STREAM, entry_id)
            both.execute()
        self._deliveries.pop(entry_id, None)
        if pdf_id is not None:
            self.scheduler.submit(pdf_id)  # the next chunk, its indexing, or any text still missing a vector

    def _retry_later(self, entry_id: str) -> bool:
        n = self._deliveries[entry_id] = self._deliveries.get(entry_id, 0) + 1
        if n >= MAX_DELIVERIES:
            return False
        log.exception("saving %s failed (attempt %s); will retry", entry_id, n)
        self.backlog = self.failed = True  # it stays pending and is read again next time
        return True

    def _give_up(self, entry_id: str, entry: dict) -> None:
        record_drop(self.r, entry_id, entry, f"failed to save {MAX_DELIVERIES} times")
        if "extraction_id" in entry:
            self.scheduler.fail_extraction(entry["extraction_id"], None, "couldn't save the result")
        elif entry.get("type") != "embeddings" and "pdf_id" in entry:  # a failed index only leaves it unsearchable
            self.scheduler.fail(entry["pdf_id"], f"couldn't save pages {entry.get('start')}–{entry.get('end')}")

    def _save(self, entry_id: str, entry: dict) -> int | None:
        """Commit one result. Returns the PDF to move along afterwards, or None."""
        if entry["type"] == "embeddings":
            return self._save_vectors(entry_id, entry)
        if entry["type"] in ("extraction", "extraction_error"):
            return self._save_extraction(entry)
        return self._save_pages(entry)

    def _save_extraction(self, entry: dict) -> None:
        """A run's values, or its error. A result from an older run (the user re-ran meanwhile) changes nothing."""
        extraction_id, run = entry["extraction_id"], int(entry["run"])
        with closing(self.library.connect()) as con, con:
            repo = ExtractionRepo(con)
            if entry["type"] == "extraction":
                saved = repo.finish(
                    extraction_id, run, json.loads(entry["result"]), json.loads(entry["stats"]), entry["model"]
                )
            else:
                saved = repo.fail(extraction_id, run, entry["error"])
        self.scheduler.done(extract_job(extraction_id, run))
        log.info("extraction %s run %s: %s%s", extraction_id, run, entry["type"], "" if saved else " (stale, dropped)")
        return None

    def _save_pages(self, entry: dict) -> int | None:
        pdf_id, start, end = entry["pdf_id"], int(entry["start"]), int(entry["end"])
        with closing(self.library.connect()) as con, con:  # blocks and progress land together
            pdfs = PdfRepo(con)
            pdf = pdfs.get(pdf_id)
            if pdf is None or end <= pdf["done"] or start > pdf["done"] + 1:
                return None  # deleted meanwhile, a duplicate, or out of order (the reconciler fills any gap)
            if entry["type"] == "error":
                pdfs.set_error(pdf_id, entry["error"])
                log.warning("pdf %s: pages %s–%s failed in the worker: %s", pdf_id, start, end, entry["error"])
                return pdf_id  # nothing more for this one, but the owner's next document can start
            blocks = json.loads(entry["blocks"])
            BlockRepo(con).save_pages(pdf_id, start, end, blocks)  # a re-parse replaces the pages' old blocks
            pdfs.set_done(pdf_id, end)
        log.info("pdf %s: saved pages %s–%s of %s (%s blocks)", pdf_id, start, end, pdf["pages"], len(blocks))
        self.scheduler.done(chunk_job(pdf_id, start))
        return pdf_id

    def _save_vectors(self, entry_id: str, entry: dict) -> int | None:
        pdf_id = entry["pdf_id"]
        if entry["model"] != retrieval.MODEL:
            log.warning("pdf %s: vectors from %s, expected %s; dropped", pdf_id, entry["model"], retrieval.MODEL)
            record_drop(self.r, entry_id, entry, f"vectors from another model (expected {retrieval.MODEL})")
            return None
        hashes = json.loads(entry["hashes"])
        vecs = np.frombuffer(entry["vecs"], dtype=np.float32).reshape(len(hashes), retrieval.DIM)
        try:
            with closing(self.library.connect()) as con, con:
                missing = retrieval.index(con, pdf_id, {h: v.tobytes() for h, v in zip(hashes, vecs, strict=True)})
        except sqlite3.IntegrityError:
            return None  # deleted while it was being embedded
        if not missing:
            self.scheduler.done(index_job(pdf_id))
            log.info("pdf %s: indexed for search (%s new vectors)", pdf_id, len(hashes))
            return None
        # Text changed while it was embedded: embed what's still missing. The finished job goes, so the next one
        # isn't mistaken for a result on its way; its attempts carry over, so this can't loop forever.
        self.scheduler.drop_job(index_job(pdf_id))
        return pdf_id


def decode(fields: dict[bytes, bytes]) -> dict:
    return {k.decode(): v if k in BINARY_FIELDS else v.decode() for k, v in fields.items()}
