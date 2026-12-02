"""Storage: a SQLite database plus a folder of PDFs. `Library` opens it and brings its schema up to date; each feature
keeps the repository classes for its own tables (features/*/repo.py).

Repositories wrap a connection and never commit on their own. Callers group writes in a transaction with `with con:`,
so related writes (a chunk's blocks and the PDF's progress) land together.
"""

from app.core.db.library import Library

__all__ = ["Library"]
