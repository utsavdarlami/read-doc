"""Search chunks: their text, embedding and keyword index."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import json
import sqlite3


class ChunkRepo:
    """Search chunks: runs of blocks under one heading, each with an embedding and a keyword index (chunks_fts)."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def vectors_by_hash(self, pdf_id: str, model: str) -> dict[str, bytes]:
        rows = self.con.execute("SELECT hash, vec FROM chunks WHERE pdf_id = ? AND model = ?", (pdf_id, model))
        return {r["hash"]: r["vec"] for r in rows}

    def replace(self, pdf_id: str, model: str, chunks: list[dict]) -> None:
        """Swap the PDF's chunks for `chunks` of the form {page, top, block_ids, text, hash, vec}."""
        self.con.execute("DELETE FROM chunks WHERE pdf_id = ?", (pdf_id,))
        self.con.executemany(
            "INSERT INTO chunks (pdf_id, page, top, block_ids, text, hash, model, vec)"
            " VALUES (:pdf_id, :page, :top, :block_ids, :text, :hash, :model, :vec)",
            [{**c, "pdf_id": pdf_id, "model": model, "block_ids": json.dumps(c["block_ids"])} for c in chunks],
        )

    def _scope(self, project_id: str, pdf_id: str | None) -> tuple[str, tuple]:
        return ("p.project_id = ? AND (? IS NULL OR c.pdf_id = ?)", (project_id, pdf_id, pdf_id))

    def vectors(self, project_id: str, model: str, pdf_id: str | None = None) -> tuple[list[int], list[bytes]]:
        where, args = self._scope(project_id, pdf_id)
        rows = self.con.execute(
            f"SELECT c.id, c.vec FROM chunks c JOIN pdfs p ON p.id = c.pdf_id WHERE {where} AND c.model = ?",
            (*args, model),
        ).fetchall()
        return [r[0] for r in rows], [r[1] for r in rows]

    def keyword(self, project_id: str, match: str, pdf_id: str | None = None, limit: int = 50) -> list[int]:
        """Chunk ids matching an FTS5 `match` expression, best BM25 first."""
        where, args = self._scope(project_id, pdf_id)
        rows = self.con.execute(
            f"SELECT c.id FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid JOIN pdfs p ON p.id = c.pdf_id"
            f" WHERE chunks_fts MATCH ? AND {where} ORDER BY chunks_fts.rank LIMIT ?",
            (match, *args, limit),
        )
        return [r[0] for r in rows]

    def get_many(self, ids: list[int]) -> dict[int, dict]:
        rows = self.con.execute(
            f"SELECT c.id, c.pdf_id, p.name AS pdf_name, c.page, c.block_ids, c.text FROM chunks c"
            f" JOIN pdfs p ON p.id = c.pdf_id WHERE c.id IN ({','.join('?' * len(ids))})",
            ids,
        )
        return {r["id"]: {**dict(r), "block_ids": json.loads(r["block_ids"])} for r in rows}

    def unindexed(self, model: str, project_id: str | None = None) -> list[str]:
        """Ids of PDFs with no chunks from `model`: still segmenting, failed, not yet indexed, or with no text."""
        rows = self.con.execute(
            "SELECT id FROM pdfs p WHERE (? IS NULL OR project_id = ?)"
            " AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.pdf_id = p.id AND c.model = ?) ORDER BY p.rowid",
            (project_id, project_id, model),
        )
        return [r[0] for r in rows]
