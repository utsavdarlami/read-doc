"""Search embeddings with EmbeddingGemma 2: RQ jobs, pure functions like parse/segment.py.

- `embed_texts` (queue `gpu`, the GPU worker): vectors for a PDF's new search chunks, added to `pr:results` for the
  API's db-writer to save. The API builds the chunks and sends only text it has no vector for.
- `embed_query` (queue `query`, the small CPU worker): one search query; the vector is the RQ job's result, which the
  API waits for (request/reply, so not the stream).

MODEL and DIM must match backend/app/features/search/retrieval/indexing.py: stored vectors and query vectors have to come from the same model.
"""

import base64
import json
import logging
import os
import threading

import numpy as np

from worker.results import publish

log = logging.getLogger(__name__)

MODEL = "google/embeddinggemma-2"
DIM = 256  # Matryoshka truncation: near full quality (68.5 -> 67.8 on English MTEB) at a third of the size
BATCH = 4  # small: docling's models share the GPU in the same worker, and long chunks in big batches ran out of 6 GB

_model = None
_model_lock = threading.Lock()


def model():
    """Loaded once per worker process: text encoder only (270M of 740M parameters), float32 (the model card rules
    out float16, and CPUs and older GPUs have no fast bfloat16). GPU when there is one; EMBED_DEVICE overrides."""
    global _model
    with _model_lock:
        if _model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            device = os.environ.get("EMBED_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
            _model = SentenceTransformer(
                MODEL,
                device=device,
                model_kwargs={"dtype": torch.float32},
                config_kwargs={"vision_config": None, "audio_config": None},
            )
            log.info("embedder loaded on %s", device)
    return _model


def embed(texts: list[str], query: bool = False) -> np.ndarray:
    """Unit-length float32 vectors, one row per text. Documents come already formatted ("title: … | text: …")."""
    vecs = model().encode(
        texts,
        prompt_name="SearchQuery" if query else None,  # the model's own query prompt; documents carry their title
        prompt=None if query else "",
        truncate_dim=DIM,
        normalize_embeddings=True,
        convert_to_numpy=True,
        batch_size=BATCH,
    )
    return np.asarray(vecs, dtype=np.float32)


def embed_texts(pdf_id: str, items: list[tuple[str, str]]) -> int:
    """Embed a PDF's search chunks, given as (hash, text), and add the vectors to `pr:results`. A crash is left to
    RQ and the API's reconciler, which re-enqueues the job."""
    hashes = [h for h, _ in items]
    vecs = embed([t for _, t in items]) if items else np.zeros((0, DIM), np.float32)
    publish("embeddings", pdf_id, model=MODEL, hashes=json.dumps(hashes), vecs=np.ascontiguousarray(vecs).tobytes())
    return len(hashes)


def embed_query(q: str) -> str:
    """One search query's vector: DIM float32s as base64, since a job's result is JSON."""
    return base64.b64encode(embed([q], query=True)[0].tobytes()).decode()
