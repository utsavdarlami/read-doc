"""What the pipeline is doing right now, for GET /status: the results stream and its consumer group, the RQ queues and
workers, results the API dropped, and documents still in progress or failed. Read-only and cheap, so it can be
polled. A Redis outage is reported in the answer, never raised: the database part still answers."""

import json
import time
from contextlib import closing

import redis
from rq import Queue, Worker

from app.core.db import Library
from app.pipeline.jobqueue import DROPPED, GPU_QUEUE, GROUP, QUERY_QUEUE, RERANK_QUEUE, STREAM

RECENT_DROPS = 5


def snapshot(library: Library, r: redis.Redis) -> dict:
    out = {"redis": {"ok": True}}
    try:
        out |= {"stream": stream(r), "queues": queues(r), "workers": workers(r), "dropped": dropped(r)}
    except redis.RedisError as e:
        out["redis"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return out | {"documents": documents(library)}


def stream(r: redis.Redis) -> dict:
    """`undelivered`: added but not yet read by the API. `pending`: read but not yet saved (XACK), normally 0 between
    reads; a pending entry that ages is one that keeps failing to save."""
    group = next((g for g in r.xinfo_groups(STREAM) if g["name"].decode() == GROUP), None) if r.exists(STREAM) else None
    out = {
        "length": r.xlen(STREAM),
        "group": group is not None,
        "undelivered": 0,
        "pending": 0,
        "oldest_pending_s": None,
    }
    if group is None:
        return out
    summary = r.xpending(STREAM, GROUP)
    out |= {
        "undelivered": group.get("lag") or 0,
        "pending": summary["pending"],
        "consumers": {c["name"].decode(): c["pending"] for c in summary["consumers"]},
    }
    if summary["min"]:  # an entry id starts with the time it was added, in ms
        out["oldest_pending_s"] = round(time.time() - int(summary["min"].split(b"-")[0]) / 1000, 1)
    return out


def queues(r: redis.Redis) -> dict:
    out = {}
    for name in (GPU_QUEUE, QUERY_QUEUE, RERANK_QUEUE):
        q = Queue(name, connection=r)
        out[name] = {
            "queued": q.count,
            "started": q.started_job_registry.count,
            "failed": q.failed_job_registry.count,
            "scheduled": q.scheduled_job_registry.count,
            "deferred": q.deferred_job_registry.count,
        }
    return out


def workers(r: redis.Redis) -> list[dict]:
    """Every worker registered in Redis. `last_seen_s` grows during a long job: SimpleWorker doesn't heartbeat then."""
    now = time.time()
    return [
        {
            "name": w.name,
            "queues": w.queue_names(),
            "state": str(w.get_state()),
            "job": w.get_current_job_id(),
            "last_seen_s": round(now - w.last_heartbeat.timestamp(), 1) if w.last_heartbeat else None,
        }
        for w in Worker.all(connection=r)
    ]


def dropped(r: redis.Redis) -> dict:
    """Results the API gave up saving, newest first (the last 100 are kept)."""
    return {"count": r.llen(DROPPED), "recent": [json.loads(e) for e in r.lrange(DROPPED, 0, RECENT_DROPS - 1)]}


def documents(library: Library) -> dict:
    with closing(library.connect()) as con:
        processing = con.execute(
            "SELECT id, name, done, pages FROM pdfs WHERE done < pages AND error IS NULL ORDER BY rowid"
        ).fetchall()
        failed = con.execute("SELECT id, name, error FROM pdfs WHERE error IS NOT NULL ORDER BY rowid").fetchall()
    return {"processing": [dict(row) for row in processing], "failed": [dict(row) for row in failed]}
