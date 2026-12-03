"""What the queue and stream design promises: nothing is lost or saved twice, whatever crashes, and search keeps
working without the query worker."""

import json
import pickle
import sys
import threading
import time
from contextlib import closing

import pytest
import redis as redis_lib
from conftest import EMBEDDED, InlinePipeline, fake_blocks
from fastapi.testclient import TestClient
from rq.exceptions import DeserializationError
from rq.job import Job
from test_app import blank_pdf, block, owner_id, seed

from app import main as api
from app import pipeline, state
from app.core.http import ADMIN_HEADER
from app.features.documents.repo import BlockRepo, PdfRepo
from app.features.projects.repo import ProjectRepo
from app.features.search import retrieval
from app.pipeline import jobqueue, results, scheduler
from app.pipeline.jobqueue import GROUP, STREAM

ADMIN = {ADMIN_HEADER: "1"}  # what the admin site sends


def new_pdf(library, pages: int) -> int:
    with closing(library.connect()) as con, con:
        project = ProjectRepo(con).create(owner_id(con), "P")
        pdf = PdfRepo(con).create(project["id"], "x.pdf", pages)
    library.pdf_path(pdf["id"]).write_bytes(b"%PDF")
    return pdf["id"]


def pdf_state(library, pdf_id: int) -> tuple[dict, int]:
    """The PDF's row and how many blocks it has."""
    with closing(library.connect()) as con:
        return PdfRepo(con).get(pdf_id), len(BlockRepo(con).list(pdf_id))


def pending(r) -> int:
    return r.xpending(STREAM, GROUP)["pending"]


def crash(*_):
    """A job that dies instead of reporting an error, like an out-of-memory kill or a timeout."""
    raise MemoryError("CUDA out of memory")


def test_reconciler_requeues_work_redis_lost(library, redis, worker):
    pdf_id = new_pdf(library, pages=12)
    with TestClient(api.app):  # startup reconcile enqueues the unfinished PDF
        redis.flushall()  # Redis loses everything: the queued job is gone
        state.pipe.results.ensure_group()
        state.pipe.scheduler.reconcile()
        state.pipe.scheduler.reconcile()  # a second run doesn't enqueue it twice
        assert state.pipe.scheduler.queue.count == 1
        worker.drain()
    assert pdf_state(library, pdf_id)[0]["done"] == 12 and worker.calls == [(1, 10), (11, 12)]


def test_unacknowledged_results_are_saved_after_a_crash(library, redis, worker):
    pdf_id = new_pdf(library, pages=2)
    with TestClient(api.app):
        state.pipe.results.consume()  # the startup read of its own (empty) backlog
        worker.run_jobs()
        # The API read the entry, then died before saving it: it stays pending for this consumer.
        redis.xreadgroup(GROUP, results.CONSUMER, {STREAM: ">"})
        assert state.pipe.results.consume() == 0  # new entries only: the pending one isn't seen again...
    with TestClient(api.app):  # ...until a restart re-reads its own pending entries first
        worker.drain()
        assert pending(redis) == 0
    pdf, blocks = pdf_state(library, pdf_id)
    assert (pdf["done"], blocks) == (2, 4)


def test_duplicate_and_late_results_are_ignored(library, redis, worker):
    pdf_id = new_pdf(library, pages=2)
    with TestClient(api.app):
        worker.drain()
        entry = {
            "v": "1",
            "type": "blocks",
            "pdf_id": pdf_id,
            "start": 1,
            "end": 2,
            "blocks": json.dumps(fake_blocks(pdf_id, 1, 2)),
        }
        redis.xadd(STREAM, entry)  # the same chunk again, e.g. run twice after a worker crash
        redis.xadd(STREAM, {**entry, "pdf_id": 999})  # a PDF deleted while its chunk was in the worker
        assert state.pipe.results.consume() == 2
        assert pending(redis) == 0
    assert pdf_state(library, pdf_id)[1] == 4


def test_a_chunk_that_keeps_crashing_the_worker_gives_up(library, worker):
    pdf_id = new_pdf(library, pages=2)
    worker.convert = crash
    with TestClient(api.app) as c:
        for _ in range(scheduler.MAX_ATTEMPTS + 1):
            worker.run_jobs()
            state.pipe.scheduler.reconcile()
        pdf, _ = pdf_state(library, pdf_id)
        assert f"took too long {scheduler.MAX_ATTEMPTS} times" in pdf["error"]
        assert len(worker.calls) == scheduler.MAX_ATTEMPTS

        worker.convert = fake_blocks  # Retry after fixing it: a fresh set of attempts
        assert c.post(f"/pdfs/{pdf_id}/retry").status_code == 200
        worker.drain()
    assert pdf_state(library, pdf_id)[0]["done"] == 2


def test_an_entry_that_wont_save_is_dropped_after_a_few_tries(library, redis):
    pdf_id = new_pdf(library, pages=2)
    with TestClient(api.app) as c:
        entry = redis.xadd(
            STREAM, {"v": "1", "type": "blocks", "pdf_id": pdf_id, "start": 1, "end": 2, "blocks": "not json"}
        )
        state.pipe.results.consume()
        stream = c.get("/status", headers=ADMIN).json()["stream"]  # failed once: still pending, to be retried
        assert stream["pending"] == 1 and stream["undelivered"] == 0 and stream["oldest_pending_s"] >= 0
        for _ in range(results.MAX_DELIVERIES - 1):
            state.pipe.results.consume()
        assert pending(redis) == 0
        status = c.get("/status", headers=ADMIN).json()
    assert pdf_state(library, pdf_id)[0]["error"] == "couldn't save pages 1–2"
    assert status["stream"]["pending"] == 0
    assert status["dropped"]["count"] == 1
    drop = status["dropped"]["recent"][0]
    assert drop["id"] == entry.decode() and drop["type"] == "blocks" and drop["pdf_id"] == str(pdf_id)
    assert "blocks" not in drop  # the payload isn't kept
    assert status["documents"]["failed"] == [{"id": pdf_id, "name": "x.pdf", "error": "couldn't save pages 1–2"}]


def test_uploads_still_work_while_redis_is_down(library, monkeypatch, worker):
    def refused(*_, **__):
        raise redis_lib.ConnectionError("Connection refused")

    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()["id"]
        with monkeypatch.context() as m:
            m.setattr(Job, "fetch", refused)
            res = c.post(f"/projects/{project}/pdfs", files={"file": ("x.pdf", blank_pdf(1))})
        assert res.status_code == 200 and state.pipe.scheduler.queue.count == 0
        state.pipe.scheduler.reconcile()  # Redis is back: the reconciler enqueues what the upload couldn't
        worker.drain()
    assert pdf_state(library, res.json()["id"])[0]["done"] == 1


def test_status_follows_an_upload_through_the_pipeline(library, worker):
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()["id"]
        pdf = c.post(f"/projects/{project}/pdfs", files={"file": ("x.pdf", blank_pdf(12))}).json()["id"]
        status = c.get("/status", headers=ADMIN).json()
        assert status["redis"] == {"ok": True}
        assert status["queues"]["gpu"]["queued"] == 1 and status["queues"]["query"]["queued"] == 0
        assert status["documents"]["processing"] == [{"id": pdf, "name": "x.pdf", "done": 0, "pages": 12}]
        worker.run_jobs()  # the first chunk is in the stream, not yet saved
        assert c.get("/status", headers=ADMIN).json()["stream"]["undelivered"] == 1
        worker.drain()
        status = c.get("/status", headers=ADMIN).json()
    assert status["stream"]["group"] and status["stream"]["undelivered"] == 0 and status["stream"]["pending"] == 0
    assert status["queues"]["gpu"]["queued"] == 0 and status["documents"] == {"processing": [], "failed": []}
    assert status["dropped"] == {"count": 0, "recent": []}


def test_status_answers_while_redis_is_down(library, monkeypatch):
    pdf_id = new_pdf(library, pages=3)
    with TestClient(api.app) as c:

        def refused(*_, **__):
            raise redis_lib.ConnectionError("Connection refused")

        monkeypatch.setattr(state.pipe.r, "xlen", refused)
        status = c.get("/status", headers=ADMIN).json()
    assert status["redis"] == {"ok": False, "error": "ConnectionError: Connection refused"}
    assert "stream" not in status and status["documents"]["processing"][0]["id"] == pdf_id


def test_reconciler_survives_rq_failing_to_delete_an_abandoned_job(library, monkeypatch, worker):
    """Found running it for real: after `kill -9` on the worker, RQ 3's Job.delete() raises ValueError (the execution
    was never recorded). The reconciler must still re-enqueue that PDF, and the others."""
    a, b = new_pdf(library, pages=2), new_pdf(library, pages=2)
    worker.convert = crash
    with TestClient(api.app):
        worker.run_jobs()  # both jobs fail, like ones a dead worker abandoned

        def execution_not_found(job, *_, **__):
            raise ValueError(f"Execution for {job.id} not found in Redis")

        monkeypatch.setattr(Job, "delete", execution_not_found)
        worker.convert = fake_blocks
        state.pipe.scheduler.reconcile()
        assert state.pipe.scheduler.queue.count == 2
        worker.drain()
    assert pdf_state(library, a)[0]["done"] == 2 and pdf_state(library, b)[0]["done"] == 2


@pytest.mark.usefixtures("library")
def test_an_upload_becomes_searchable_through_the_worker(worker):
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()["id"]
        pdf = c.post(f"/projects/{project}/pdfs", files={"file": ("notes.pdf", blank_pdf(12))}).json()["id"]
        assert c.get(f"/projects/{project}/search", params={"q": "P11"}).json()["unindexed"] == [pdf]
        worker.drain()  # two chunks, then one embed job
        res = c.get(f"/projects/{project}/search", params={"q": "P11"}).json()
        assert res["unindexed"] == [] and res["results"][0]["page"] == 11
        assert any(t.startswith("title: notes | text: ") for t in EMBEDDED)
        embedded = len(EMBEDDED)
        state.pipe.scheduler.reconcile()  # indexed: nothing is queued again
        assert state.pipe.scheduler.queue.count == 0 and len(EMBEDDED) == embedded


def test_vectors_from_another_model_are_not_saved(library, redis):
    pdf_id = new_pdf(library, pages=1)
    with TestClient(api.app) as c:
        redis.xadd(
            STREAM,
            {
                "v": "1",
                "type": "embeddings",
                "pdf_id": pdf_id,
                "model": "some/other-model",
                "hashes": json.dumps(["h"]),
                "vecs": bytes(4 * retrieval.DIM),
            },
        )
        state.pipe.results.consume()
        assert pending(redis) == 0
        with closing(library.connect()) as con:
            assert con.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
        assert "another model" in c.get("/status", headers=ADMIN).json()["dropped"]["recent"][0]["reason"]


def test_search_uses_the_query_worker_and_falls_back_to_keywords(library, redis, monkeypatch, worker):
    monkeypatch.setattr(InlinePipeline, "embed_query", pipeline.Pipeline.embed_query)  # the real request/reply
    monkeypatch.setattr(jobqueue, "QUERY_WAIT", 1)
    p, a = seed(library, "Vis", "A.pdf", [block("P:1:0", "text", "Participants arranged layouts.")])
    query_queue = jobqueue.open_queue(jobqueue.QUERY_QUEUE, redis)
    with TestClient(api.app) as c:
        # No query worker running: after QUERY_WAIT the search answers by keyword, and says so.
        res = c.get(f"/projects/{p}/search", params={"q": "participants"}).json()
        assert res["semantic"] is False and res["results"][0]["pdf_id"] == a

        # A query worker picks the job up while the API waits for its result. (The search runs in a thread: RQ's
        # worker installs signal handlers, so it has to run on the main thread.)
        redis.delete(query_queue.key)  # the first search's job, expired unanswered
        out = {}
        search = threading.Thread(
            target=lambda: out.update(c.get(f"/projects/{p}/search", params={"q": "participants"}).json())
        )
        search.start()
        while not query_queue.count:
            pass
        worker.run_jobs(jobqueue.QUERY_QUEUE)
        search.join()
        assert out["semantic"] is True and out["results"][0]["pdf_id"] == a


def test_search_reranks_through_the_rerank_worker_or_keeps_its_order(library, redis, monkeypatch, worker):
    monkeypatch.setattr(InlinePipeline, "rerank", pipeline.Pipeline.rerank)  # the real request/reply
    monkeypatch.setattr(jobqueue, "RERANK_WAIT", 1)
    p, _ = seed(library, "Vis", "A.pdf", [block("P:1:0", "text", "Participants arranged layouts.")])
    seed(library, "Vis", "B.pdf", [block("P:1:0", "text", "Participants rated tablets.")])
    rerank_queue = jobqueue.open_queue(jobqueue.RERANK_QUEUE, redis)
    with TestClient(api.app) as c:
        # No rerank worker: after RERANK_WAIT the search answers in its own order, and says so.
        res = c.get(f"/projects/{p}/search", params={"q": "participants rated"}).json()
        assert res["reranked"] is False and len(res["results"]) == 2

        redis.delete(rerank_queue.key)  # that search's job, expired unanswered
        out = {}
        search = threading.Thread(
            target=lambda: out.update(c.get(f"/projects/{p}/search", params={"q": "participants rated"}).json())
        )
        search.start()
        while not rerank_queue.count:
            pass
        worker.run_jobs(jobqueue.RERANK_QUEUE)
        search.join()
        assert out["reranked"] is True
        assert [r["relevance"] for r in out["results"]] == [1.0, 0.5]  # fake_rerank: share of the query's words
        assert out["results"][0]["text"] == "Participants rated tablets."


def test_a_result_from_a_hijacked_worker_cant_run_code_here(redis, tmp_path):
    """A pickle runs code when it is read, so jobs and results are JSON: one put in Redis is refused, never loaded."""
    mark = tmp_path / "ran"

    class Evil:
        def __reduce__(self):
            return (mark.touch, ())

    q = jobqueue.open_queue(jobqueue.QUERY_QUEUE, redis)
    job = q.enqueue("worker.search.embedder.embed_query", "q")
    redis.hset(job.key, "data", pickle.dumps(Evil()))
    redis.hset(job.key, "meta", pickle.dumps(Evil()))
    with pytest.raises(DeserializationError):
        _ = jobqueue.fetch_job(redis, job.id).args
    assert not mark.exists()


def job_keys(redis) -> list[bytes]:
    return list(redis.scan_iter("rq:job:*"))


def test_a_saved_result_is_gone_from_the_stream(library, redis, worker):
    with TestClient(api.app):
        pdf_id = new_pdf(library, 12)
        state.pipe.submit(pdf_id)
        worker.run_jobs()
        assert redis.xlen(STREAM) == 1
        worker.drain()
    assert pdf_state(library, pdf_id)[0]["done"] == 12
    assert redis.xlen(STREAM) == pending(redis) == 0
    assert job_keys(redis) and all(0 < redis.ttl(k) <= 120 for k in job_keys(redis))


def test_results_handled_by_an_older_version_are_cleared_but_not_the_waiting_ones(library, redis):
    entries = [redis.xadd(STREAM, {"n": i}) for i in range(5)]
    redis.xgroup_create(STREAM, GROUP, id="0")
    redis.xreadgroup(GROUP, results.CONSUMER, {STREAM: ">"}, count=4)
    redis.xack(STREAM, GROUP, *entries[:2])
    writer = results.ResultWriter(library, redis, None)
    writer.ensure_group()
    assert [i for i, _ in redis.xrange(STREAM)] == entries[2:]  # two pending, and one not read yet
    redis.xack(STREAM, GROUP, *entries[2:4])
    for _ in "12":
        writer.ensure_group()
        assert [i for i, _ in redis.xrange(STREAM)] == entries[4:]


def test_jobs_of_deleted_documents_are_removed(library, redis, worker):
    def broken(*_):
        raise ValueError("a crash, with text from the page in it")

    with TestClient(api.app) as c:
        failed = new_pdf(library, 1)
        sys.modules["worker.parse.segment"].segment_chunk = broken
        state.pipe.submit(failed)
        worker.run_jobs()
        state.pipe.scheduler.fail(failed, "crashed")
        waiting, kept = new_pdf(library, 1), new_pdf(library, 1)
        state.pipe.submit(waiting)
        state.pipe.submit(kept)
        assert len(job_keys(redis)) == 3
        for pdf_id in (failed, waiting):
            assert c.delete(f"/pdfs/{pdf_id}").status_code == 204
        state.pipe.scheduler.forget_deleted()
    assert job_keys(redis) == [f"rq:job:{scheduler.chunk_job(kept, 1)}".encode()]
    assert state.pipe.scheduler.queue.job_ids == [scheduler.chunk_job(kept, 1)]


def test_what_people_read_and_ask_stays_out_of_the_workers_logs(library, redis, worker, caplog):
    worker.convert = lambda pdf_id, start, end: [
        *fake_blocks(pdf_id, start, end),
        block(f"{pdf_id}:1:99", "text", "quibblefrost " * 20),
    ]
    with TestClient(api.app), caplog.at_level("DEBUG"):
        pdf_id = new_pdf(library, 1)
        state.pipe.submit(pdf_id)
        worker.drain()
        for queue, func, args in (
            (jobqueue.QUERY_QUEUE, jobqueue.EMBED_QUERY, ("quibblefrost",)),
            (jobqueue.RERANK_QUEUE, jobqueue.RERANK, ("quibblefrost", ["quibblefrost"])),
        ):
            asking = threading.Thread(target=jobqueue.ask, args=(redis, queue, func, args, 5, "an answer"))
            asking.start()
            deadline = time.monotonic() + 5
            while not jobqueue.open_queue(queue, redis).count and time.monotonic() < deadline:
                time.sleep(0.01)
            worker.run_jobs(queue)
            asking.join()
    assert "pr-emb-" in caplog.text and "an answer" in caplog.text
    assert "quibblefrost" not in caplog.text
