"""Where the worker's jobs send what they produce: the Redis Stream `pr:results`, read by the API's `db-writer`
consumer group (backend/app/pipeline/results.py). Every entry carries `v` (format version), `type` and `pdf_id`."""

from rq import get_current_job

STREAM = "pr:results"
STREAM_LEN = 1000  # entries are only in transit; the database is the truth
VERSION = "1"


def publish(kind: str, pdf_id: str, **fields) -> None:
    """Add one result to the stream, on the running job's Redis connection."""
    job = get_current_job()
    if job is None:
        raise RuntimeError("publish() sends a job's result, so it must run inside an RQ job")
    entry = {"v": VERSION, "type": kind, "pdf_id": pdf_id, **fields}
    job.connection.xadd(STREAM, entry, maxlen=STREAM_LEN, approximate=True)
