"""Search reranking with gte-reranker-modernbert-base: an RQ job on queue `rerank`, served by the rerank worker.

`rerank(query, passages)` scores each (query, passage) pair with a cross-encoder: the model reads both together and
gives one logit, through a sigmoid -> 0..1. The API sends the ~20 best candidates of a search and re-sorts them by
these scores; the scores are the RQ job's result, which the API waits for (request/reply, like embed_query).

Runs in fp32: on the GTX 1660 (no tensor cores) fp16 was 3x slower with the same scores. GPU when there is one;
RERANK_DEVICE overrides. Benchmark and the choice over Qwen3-Reranker: NOTES.md, "Retrieval: findings and decisions".
"""

import base64
import logging
import os
import threading

import numpy as np

log = logging.getLogger(__name__)

MODEL = "Alibaba-NLP/gte-reranker-modernbert-base"
MAX_TOKENS = 1024  # per pair; our longest chunks are ~900 tokens, and the question comes first, so it's never cut
BATCH = 16

_model = None
_model_lock = threading.Lock()


def model():
    """(tokenizer, model, device), loaded once per worker process."""
    global _model
    with _model_lock:
        if _model is None:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            device = os.environ.get("RERANK_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
            tok = AutoTokenizer.from_pretrained(MODEL)
            net = AutoModelForSequenceClassification.from_pretrained(MODEL, dtype=torch.float32).to(device).eval()
            _model = (tok, net, device)
            log.info("reranker loaded on %s", device)
    return _model


def score(query: str, passages: list[str]) -> np.ndarray:
    """Relevance of each passage to the query, 0..1, in the passages' order."""
    import torch

    tok, net, device = model()
    out = []
    with torch.inference_mode():
        for i in range(0, len(passages), BATCH):
            batch = passages[i : i + BATCH]
            enc = tok(
                [query] * len(batch),
                batch,
                padding=True,
                truncation="only_second",
                max_length=MAX_TOKENS,
                return_tensors="pt",
            ).to(device)
            out.append(torch.sigmoid(net(**enc).logits.view(-1).float()).cpu().numpy())
    return np.concatenate(out) if out else np.zeros(0, np.float32)


def rerank(query: str, passages: list[str]) -> str:
    """The job: one float32 score per passage, in order, as base64, since a job's result is JSON."""
    return base64.b64encode(np.asarray(score(query, passages), dtype=np.float32).tobytes()).decode()
