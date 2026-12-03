"""The library on disk: `dir/library.db` and `dir/pdfs/{id}.pdf`."""

import sqlite3
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from app.core.db import migrations
from app.core.db.schema import SCHEMA

# Tables whose integer ids older libraries made without AUTOINCREMENT, so a deleted row's id could be given again. Done
# before random_ids, which then replaces those ids altogether.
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
            migrations.add_user_status(con)
            migrations.add_page_limit(con)
            migrations.add_guest_until(con)
            migrations.add_storage_limit(con)  # after guest_until: guests get less
            migrations.add_sample_project(con)
            migrations.add_sample_schemas(con)
            stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
            migrations.random_ids(con, self.pdf_path, self.dir / f"library.before-random-ids-{stamp}.db")
        finally:
            con.close()

    def connect(self) -> sqlite3.Connection:
        # check_same_thread=False: FastAPI may open a request's connection on one worker thread and use it
        # on another. Each connection is still used by one request or one pipeline task at a time.
        con = sqlite3.connect(self.dir / "library.db", timeout=30, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def pdf_path(self, pdf_id: str) -> Path:
        return self.dir / "pdfs" / f"{pdf_id}.pdf"

    def size(self, pdf_ids: list[str]) -> int:
        """The bytes these documents' files take. One without a file (being added or deleted right now) takes none."""
        total = 0
        for pdf_id in pdf_ids:
            with suppress(FileNotFoundError):
                total += self.pdf_path(pdf_id).stat().st_size
        return total
