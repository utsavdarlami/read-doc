"""The library on disk: `dir/library.db` and `dir/pdfs/{id}.pdf`."""

import sqlite3
from pathlib import Path

from app.db import migrations
from app.db.schema import SCHEMA

# Tables whose integer ids older libraries made without AUTOINCREMENT (see schema.py for why it matters).
AUTOINCREMENT_TABLES = ("projects", "pdfs", "annotations")


class Library:
    """Everything stored on disk: `dir/library.db` and `dir/pdfs/{id}.pdf`."""

    def __init__(self, dir: Path):
        self.dir = dir

    def init(self) -> None:
        """Creates the folder and tables, and upgrades a library made by an older version."""
        (self.dir / "pdfs").mkdir(parents=True, exist_ok=True)
        con = self.connect()
        try:
            con.execute("PRAGMA journal_mode = WAL")  # readers poll while the results consumer writes
            for table in AUTOINCREMENT_TABLES:
                migrations.add_autoincrement(con, table)
            con.executescript(SCHEMA)  # creates what's missing, including indexes dropped by a rebuild
            migrations.add_created(con, self.pdf_path)
            migrations.add_sessions(con)
            migrations.add_block_cells(con)
            migrations.add_block_lines(con)
        finally:
            con.close()

    def connect(self) -> sqlite3.Connection:
        # check_same_thread=False: FastAPI may open a request's connection on one worker thread and use it
        # on another. Each connection is still used by one request or one pipeline task at a time.
        con = sqlite3.connect(self.dir / "library.db", timeout=30, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def pdf_path(self, pdf_id: int) -> Path:
        return self.dir / "pdfs" / f"{pdf_id}.pdf"
