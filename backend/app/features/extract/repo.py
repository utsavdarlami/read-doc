"""Extraction schemas (per project) and extractions (one document read with one schema)."""

from __future__ import annotations  # lets `list[dict]` annotations sit beside methods named `list`

import hashlib
import json
import sqlite3
import uuid


def schema_hash(schema: dict) -> str:
    """Identifies a schema's content, so an extraction can tell it was made with an older version."""
    return hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()[:16]


class SchemaRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        schema = json.loads(r["json"])
        return {**dict(r), "json": schema, "hash": schema_hash(schema)}

    def list(self, project_id: str) -> list[dict]:
        rows = self.con.execute("SELECT * FROM schemas WHERE project_id = ? ORDER BY created, rowid", (project_id,))
        return [self._row(r) for r in rows]

    def get(self, schema_id: str) -> dict | None:
        row = self.con.execute("SELECT * FROM schemas WHERE id = ?", (schema_id,)).fetchone()
        return self._row(row) if row else None

    def create(self, project_id: str, name: str, schema: dict) -> dict:
        schema_id = str(uuid.uuid4())
        self.con.execute(
            "INSERT INTO schemas (id, project_id, name, json, created, updated) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (schema_id, project_id, name, json.dumps(schema)),
        )
        return self.get(schema_id)

    def update(self, schema_id: str, name: str, schema: dict) -> None:
        self.con.execute(
            "UPDATE schemas SET name = ?, json = ?, updated = CURRENT_TIMESTAMP WHERE id = ?",
            (name, json.dumps(schema), schema_id),
        )

    def delete(self, schema_id: str) -> None:
        """The schema and every extraction made with it."""
        self.con.execute("DELETE FROM extractions WHERE schema_id = ?", (schema_id,))
        self.con.execute("UPDATE pdfs SET schema_id = NULL WHERE schema_id = ?", (schema_id,))
        self.con.execute("DELETE FROM schemas WHERE id = ?", (schema_id,))


class ExtractionRepo:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        out = dict(r)
        for key in ("result", "stats"):
            out[key] = json.loads(out[key]) if out[key] is not None else None
        out["edits"] = json.loads(out["edits"])
        return out

    def get(self, extraction_id: str) -> dict | None:
        row = self.con.execute("SELECT * FROM extractions WHERE id = ?", (extraction_id,)).fetchone()
        return self._row(row) if row else None

    def find(self, pdf_id: str, schema_id: str) -> dict | None:
        row = self.con.execute(
            "SELECT * FROM extractions WHERE pdf_id = ? AND schema_id = ?", (pdf_id, schema_id)
        ).fetchone()
        return self._row(row) if row else None

    def for_pdf(self, pdf_id: str) -> list[dict]:
        """The document's extractions, one per schema it was run with."""
        rows = self.con.execute("SELECT * FROM extractions WHERE pdf_id = ? ORDER BY created, rowid", (pdf_id,))
        return [self._row(r) for r in rows]

    def for_schema(self, schema_id: str) -> list[dict]:
        """Every document's extraction with this schema, in document order (the project table)."""
        rows = self.con.execute(
            "SELECT e.* FROM extractions e JOIN pdfs d ON d.id = e.pdf_id WHERE e.schema_id = ? ORDER BY d.rowid",
            (schema_id,),
        )
        return [self._row(r) for r in rows]

    def start(self, pdf_id: str, schema: dict) -> dict:
        """A new run of `schema` (a SchemaRepo row) on the document: queued, with the previous result kept until the
        new one arrives (the panel shows it as stale) and the user's edits kept for good."""
        existing = self.find(pdf_id, schema["id"])
        if existing is None:
            extraction_id = str(uuid.uuid4())
            self.con.execute(
                "INSERT INTO extractions (id, pdf_id, schema_id, run, schema_hash, status, edits, created)"
                " VALUES (?, ?, ?, 1, ?, 'queued', '{}', CURRENT_TIMESTAMP)",
                (extraction_id, pdf_id, schema["id"], schema["hash"]),
            )
        else:
            extraction_id = existing["id"]
            self.con.execute(
                "UPDATE extractions SET run = run + 1, schema_hash = ?, status = 'queued', error = NULL,"
                " created = CURRENT_TIMESTAMP, finished = NULL WHERE id = ?",
                (schema["hash"], extraction_id),
            )
        return self.get(extraction_id)

    def queued(self) -> list[dict]:
        """Runs asked for and not finished: the reconciler makes sure each has a job."""
        return [self._row(r) for r in self.con.execute("SELECT * FROM extractions WHERE status = 'queued'")]

    def finish(self, extraction_id: str, run: int, result: dict, stats: dict, model: str) -> bool:
        """Save run `run`'s result. False if a newer run was asked for meanwhile (or the extraction is gone)."""
        cur = self.con.execute(
            "UPDATE extractions SET status = 'done', result = ?, stats = ?, model = ?, error = NULL,"
            " finished = CURRENT_TIMESTAMP WHERE id = ? AND run = ?",
            (json.dumps(result), json.dumps(stats), model, extraction_id, run),
        )
        return cur.rowcount == 1

    def fail(self, extraction_id: str, run: int | None, error: str) -> bool:
        """Mark the run failed (any run when `run` is None). The previous result, if any, stays."""
        cur = self.con.execute(
            "UPDATE extractions SET status = 'failed', error = ?, finished = CURRENT_TIMESTAMP"
            " WHERE id = ? AND status = 'queued' AND (? IS NULL OR run = ?)",
            (error, extraction_id, run, run),
        )
        return cur.rowcount == 1

    def set_edit(self, extraction_id: str, path: str, value: dict | None) -> None:
        """Set the user's value for `path` ({text, source}), or remove it (None) to go back to the model's."""
        edits = self.get(extraction_id)["edits"]
        if value is None:
            edits.pop(path, None)
        else:
            edits[path] = value
        self.con.execute("UPDATE extractions SET edits = ? WHERE id = ?", (json.dumps(edits), extraction_id))
