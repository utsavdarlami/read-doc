"""The one line of a passage that answers a question: a receipt's "GV WHITE E BREAD  $3.84", a table's row.

A receipt or a form without headings is a single passage, so finding the passage only finds the receipt. Its lines, as
the extractor reads them (extract/layout.py: a label joined to its value, a table row by row), go through the reranker
too, and a passage gets its best one when that is a clear answer. Paragraphs are not split: they are the answer.
"""

import re
import sqlite3
from collections.abc import Callable

import numpy as np

from app.features.documents.repo import BlockRepo
from app.features.extract.layout import Row, rows
from app.features.extract.rules import places
from app.features.search.retrieval.chunking import HEADINGS

# A line is shown from this score up, and only if it beats its whole passage. Judged by eye on ~35 questions over the
# sample bills and a paper: right lines mostly scored 0.85-0.98, wrong ones (the account number for "store phone
# number", when the phone number is in no line of its own) up to 0.84.
MIN_LINE = 0.85
LINES_MAX = 200  # lines scored for one search, the best passages' first: ~0.3 s for 50 on the GTX 1660


def add_lines(con: sqlite3.Connection, results: list[dict], score: Callable[[list[str]], np.ndarray | None]) -> None:
    """Sets `line` on each reranked result: {text, block_ids, page, box, relevance} of the line that answers, box in
    page fractions, or None. `score` is the reranker for this question; when it doesn't answer, every `line` is None."""
    found = []  # (result, row, its place)
    for r in results:
        r["line"] = None
        blocks = BlockRepo(con).with_lines(r["pdf_id"], r["block_ids"])
        lines = rows([blocks[b] for b in r["block_ids"] if b in blocks and blocks[b]["label"] not in HEADINGS])
        if len(lines) > 1:  # else the passage is that line
            found += [(r, row, blocks) for row in lines if _is_answer(row)]
    found = found[:LINES_MAX]
    scores = score([row.text for _, row, _ in found]) if found else None
    if scores is None:
        return
    for (r, row, blocks), s in zip(found, scores.tolist(), strict=True):
        if s >= max(MIN_LINE, r["relevance"], r["line"]["relevance"] if r["line"] else 0):
            r["line"] = _line(row, blocks) | {"relevance": round(s, 4)}


def _is_answer(row: Row) -> bool:
    """Whether a line can answer by itself: a table row of two cells or more, or a line of a form or receipt with both
    words and a number. Not a label without its value ("AMOUNT DUE"), nor a number without its label ("45%")."""
    if row.table:
        return len(row.spans) > 1
    return row.one_line and bool(re.search(r"\d", row.text) and re.search(r"[^\W\d_]{2}", row.text))


def _line(row: Row, blocks: dict[str, dict]) -> dict:
    """The row with one box round all its pieces."""
    source = [{"block": block, "cell": cell, "line": line} for _, _, block, cell, line in row.spans]
    found = places({"source": source}, blocks)
    boxes = [p["box"] for p in found]
    return {
        "text": row.text,
        "block_ids": list(dict.fromkeys(s["block"] for s in source)),
        "page": found[0]["page"],
        "box": [*(min(b[i] for b in boxes) for i in (0, 1)), *(max(b[i] for b in boxes) for i in (2, 3))],
    }
