# search: vectors for meaning, and reranking

The two models that let search find a passage by what it means, not only by its words. The backend does the rest:
it groups blocks into paragraph-sized chunks, keeps the keyword index, ranks and merges
(`backend/app/features/search/retrieval/`). This folder only runs models.

| Job | Queue (worker) | In | Out |
|---|---|---|---|
| `worker.search.embedder.embed_texts(pdf_id, items)` | `gpu` | a document's new chunks, as `(hash, text)` | 256 numbers per chunk, sent to `pr:results` |
| `worker.search.embedder.embed_query(q)` | `query` (CPU) | a question | 256 numbers, as the job's result; the backend waits up to 2 s |
| `worker.search.reranker.rerank(q, passages)` | `rerank` | a question and the ~30 best passages | a score from 0 to 1 for each, as the job's result; the backend waits up to 5 s |

- `embedder.py`: [EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2), text encoder only, vectors cut to
  256 dimensions and scaled to length 1. `MODEL` and `DIM` must match the backend's `indexing.py` (the worker's tests
  check), since stored vectors and question vectors have to come from the same model.
- `reranker.py`: [gte-reranker-modernbert-base](https://huggingface.co/Alibaba-NLP/gte-reranker-modernbert-base), a
  cross-encoder: it reads the question and a passage together, which is slower than comparing vectors but judges
  far better.

Questions go to their own workers so a search never waits behind a document being parsed.

## Example: embedding

**In:** `embed_texts("k3x9p2qa7m", items)` for the receipt in [`../parse/`](../parse/README.md). It is short, so the
backend makes it one chunk, prefixed with the document's title:

```python
[
    (
        "<sha1 of the text>",
        "title: corner-bakery-receipt | text: Corner Bakery\n"
        "Thank you for shopping with us. Receipt for order 1042, 2 December 2026.\n"
        "| Item           |   Qty | Price   |\n|----------------|-------|---------|\n"
        "| Sourdough loaf |     1 | $6.50   |\n| Croissant      |     2 | $5.00   |\n"
        "Total: $11.50",
    )
]
```

**Out:** one row of 256 float32s, of length 1: `[-0.006, -0.037, -0.0045, -0.0744, …]`, sent as
`{"v": "1", "type": "embeddings", "pdf_id": "k3x9p2qa7m", "model": "google/embeddinggemma-2", "hashes": "[\"…\"]", "vecs": <1024 bytes per chunk>}`.

`embed_query("how much was the croissant")` returns 1024 bytes: 256 float32s, `[0.077, -0.034, -0.0456, -0.0534, …]`.

How close the receipt's vector is to three questions' (cosine similarity; real output):

| Question | Similarity |
|---|---|
| how much was the croissant | 0.825 |
| opening hours of the bakery | 0.713 |
| transformer attention heads | 0.551 |

Only the order matters: a question about the receipt scores higher than one about something else.

## Example: reranking

**In:** `rerank("how much was the croissant", passages)` with three passages. **Out:** one float32 each, in the same
order (real output):

| Passage | Score |
|---|---|
| Item: Croissant  Qty: 2  Price: $5.00 | 0.929 |
| Total: $11.50 | 0.777 |
| Thank you for shopping with us. Receipt for order 1042, 2 December 2026. | 0.616 |

The backend re-sorts a search's results by this score and leaves out weak matches.

## Try it

```bash
cd worker
CUDA_VISIBLE_DEVICES= uv run python -c '
import numpy as np; from worker.search import embedder, reranker
q = np.frombuffer(embedder.embed_query("how much was the croissant"), np.float32)
d = embedder.embed(["title: receipt | text: Croissant  2  $5.00"])[0]
print("similarity", float(q @ d))
print("scores", np.frombuffer(reranker.rerank("how much was the croissant", ["Croissant  2  $5.00", "Total: $11.50"]), np.float32))'
```
