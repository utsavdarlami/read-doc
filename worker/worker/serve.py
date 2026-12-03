"""Start a worker: `python -m worker.serve gpu|query|rerank`.

- gpu: docling and document embeddings, one job at a time.
- query: search query embeddings, on CPU by default, so a search never waits behind docling.
- rerank: re-scores a search's candidates with the reranker, on the GPU (~1 GB), in its own queue for the same reason.

Models load before the first job, so the first search after a restart doesn't time out while a model loads.
Jobs run with SimpleWorker, in this process: the models stay loaded, and CUDA can't be used in a forked child.
Redis comes from REDIS_HOST, REDIS_PORT and REDIS_PASSWORD (the app's `.env`), never the command line; or from the
socket REDIS_SOCKET, which is how the systemd services reach it: their sandbox has no network.
"""

import argparse
import logging
import os

import redis
from rq import Queue, SimpleWorker

QUEUES = {"gpu": ["gpu"], "query": ["query"], "rerank": ["rerank"]}


def connect() -> redis.Redis:
    password = os.environ.get("REDIS_PASSWORD") or None
    if path := os.environ.get("REDIS_SOCKET"):
        return redis.Redis(unix_socket_path=path, password=password)
    return redis.Redis(
        host=os.environ.get("REDIS_HOST", "localhost"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        password=password,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one of Document Reader's workers.")
    parser.add_argument(
        "kind",
        choices=QUEUES,
        help="gpu: docling and document embeddings; query: search queries; rerank: search reranking",
    )
    kind = parser.parse_args().kind
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if kind == "query":
        os.environ.setdefault("EMBED_DEVICE", "cpu")  # one query is fast on CPU; the 6 GB GPU stays docling's
    if kind == "rerank":
        from worker.search import reranker

        reranker.model()
    else:
        from worker.search import embedder

        embedder.model()
    if kind == "gpu":
        from docling.datamodel.base_models import InputFormat

        from worker.parse import segment

        segment.converter().initialize_pipeline(InputFormat.PDF)  # loads docling's layout and OCR models now
    r = connect()
    # No fixed name: a worker killed with -9 stays registered for minutes and would block a restart under its name.
    SimpleWorker([Queue(q, connection=r) for q in QUEUES[kind]], connection=r).work(logging_level="INFO")


if __name__ == "__main__":
    main()
