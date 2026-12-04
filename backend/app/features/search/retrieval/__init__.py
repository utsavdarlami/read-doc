"""Search over documents by meaning and by keyword.

Blocks are grouped into paragraph-sized chunks, each led by its section's heading path (chunking.py). The worker embeds
them with EmbeddingGemma 2 (worker/worker/search/embedder.py; this process loads no model) and they are stored in SQLite beside
an FTS5 keyword index (indexing.py). A search ranks chunks both ways and merges the two lists by rank (reciprocal rank
fusion), so exact terms and paraphrases both find their passage; without a query vector (the query worker is down or
slow) it ranks by keyword alone (ranking.py). The best go through the reranker, and weak ones are left out
(passages.py); a receipt's or table's passage also gets the one line that answers (lines.py). Results cite block ids.
"""

from app.features.search.retrieval.chunking import CHUNKER, HEADINGS, chunk, split_heading
from app.features.search.retrieval.indexing import DIM, INDEX, MODEL, embed_input, index
from app.features.search.retrieval.passages import QueryModels, find_passages
from app.features.search.retrieval.ranking import keywords, reranked, search

__all__ = [
    "CHUNKER",
    "DIM",
    "HEADINGS",
    "INDEX",
    "MODEL",
    "QueryModels",
    "chunk",
    "embed_input",
    "find_passages",
    "index",
    "keywords",
    "reranked",
    "search",
    "split_heading",
]
