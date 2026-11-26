"""Document Reader's worker: RQ jobs that run docling on the GPU. A pure function of the PDF file: it never touches
library.db and never calls the API. Each result goes to the Redis Stream `pr:results`, which the API's `db-writer`
consumer saves (backend/app/pipeline/).

Run with `SimpleWorker` (see README): jobs run in the worker process itself, so models load once, on the first job,
and stay loaded. The default worker forks a child per job, which would reload them every time, and CUDA can't be
used in a forked child anyway.
"""

import json
import logging
import os
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter
from docling_core.types.doc import CoordOrigin, DoclingDocument

from worker.results import publish

log = logging.getLogger(__name__)

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[2] / "backend" / "data"))

_converter: DocumentConverter | None = None


def converter() -> DocumentConverter:
    global _converter
    if _converter is None:  # model loading is slow, so do it once per process, on first use
        _converter = DocumentConverter(allowed_formats=[InputFormat.PDF])
    return _converter


def to_blocks(doc: DoclingDocument, pdf_id: int) -> list[dict]:
    """Flatten body items into blocks with id "pdf:page:index"; `box` is [x0, y0, x1, y1] as page fractions."""
    blocks, seen = [], {}
    for item, _ in doc.iterate_items():
        for prov in getattr(item, "prov", None) or []:
            page = prov.page_no
            size = doc.pages[page].size
            b = prov.bbox
            if b.coord_origin == CoordOrigin.BOTTOMLEFT:
                b = b.to_top_left_origin(size.height)
            idx = seen[page] = seen.get(page, -1) + 1
            blocks.append(
                {
                    "id": f"{pdf_id}:{page}:{idx}",
                    "page": page,
                    "label": str(item.label.value),
                    "text": getattr(item, "text", ""),
                    "box": [b.l / size.width, b.t / size.height, b.r / size.width, b.b / size.height],
                }
            )
    return blocks


def segment_chunk(pdf_id: int, start: int, end: int) -> int:
    """Segment pages start..end of the stored PDF and publish the blocks, or the error, to `pr:results`. Returns the
    number of blocks. A crash or timeout is left to RQ and the API's reconciler, which re-enqueues the chunk."""
    path = DATA_DIR / "pdfs" / f"{pdf_id}.pdf"
    if not path.exists():  # deleted after it was queued: nothing to do
        log.info("pdf %s is gone; skipping pages %s–%s", pdf_id, start, end)
        return 0
    try:
        blocks = to_blocks(converter().convert(path, page_range=(start, end)).document, pdf_id)
    except Exception as e:  # any docling failure means a bad PDF: report it, so the user sees it and can retry
        log.exception("pdf %s pages %s–%s failed", pdf_id, start, end)
        publish("error", pdf_id, start=start, end=end, error=str(e) or type(e).__name__)
        return 0
    publish("blocks", pdf_id, start=start, end=end, blocks=json.dumps(blocks))
    return len(blocks)
