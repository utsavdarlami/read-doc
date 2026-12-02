"""Storage: a SQLite database plus a folder of PDFs, with one repository class per table (or pair of tables).

Repositories wrap a connection and never commit on their own. Callers group writes in a transaction with `with con:`,
so related writes (a chunk's blocks and the PDF's progress) land together.
"""

from app.db.annotations import AnnotationRepo
from app.db.chats import AskRepo, SessionRepo
from app.db.chunks import ChunkRepo
from app.db.documents import BlockRepo, PdfRepo
from app.db.extractions import ExtractionRepo, SchemaRepo
from app.db.library import Library
from app.db.projects import ProjectRepo

__all__ = [
    "AnnotationRepo",
    "AskRepo",
    "BlockRepo",
    "ChunkRepo",
    "ExtractionRepo",
    "Library",
    "PdfRepo",
    "ProjectRepo",
    "SchemaRepo",
    "SessionRepo",
]
