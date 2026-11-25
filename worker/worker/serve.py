"""Start a worker: `python -m worker.serve gpu` (docling + document embeddings, the only GPU user) or
`python -m worker.serve query` (search queries only: the embedder, on CPU by default).

Models load before the first job, so the first search after a restart doesn't time out while the embedder loads.
Jobs run with SimpleWorker, in this process: the models stay loaded, and CUDA can't be used in a forked child.
Redis comes from REDIS_HOST, REDIS_PORT and REDIS_PASSWORD (the app's `.env`), never the command line.
"""

import argparse
import logging
import os

import redis
from rq import Queue, SimpleWorker

QUEUES = {"gpu": ["gpu"], "query": ["query"]}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one of Document Reader's workers.")
    parser.add_argument("kind", choices=QUEUES, help="gpu: docling and document embeddings; query: search queries")
    kind = parser.parse_args().kind
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if kind == "query":
        os.environ.setdefault("EMBED_DEVICE", "cpu")  # one query is fast on CPU; the 6 GB GPU stays docling's
    from worker import embedder
    embedder.model()
    if kind == "gpu":
        from worker import jobs
        from docling.datamodel.base_models import InputFormat
        jobs.converter().initialize_pipeline(InputFormat.PDF)  # loads docling's layout and OCR models now
    r = redis.Redis(
        host=os.environ.get("REDIS_HOST", "localhost"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        password=os.environ.get("REDIS_PASSWORD") or None,
    )
    # No fixed name: a worker killed with -9 stays registered for minutes and would block a restart under its name.
    SimpleWorker([Queue(q, connection=r) for q in QUEUES[kind]], connection=r).work(logging_level="INFO")


if __name__ == "__main__":
    main()
