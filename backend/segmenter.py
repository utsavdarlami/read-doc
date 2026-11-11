"""Segments stored PDFs into layout blocks with docling, in the background, a chunk of pages at a time, then
indexes them for search."""

import threading
from contextlib import closing

from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter
from docling_core.types.doc import CoordOrigin, DoclingDocument

import retrieval
from db import BlockRepo, Library, PdfRepo

CHUNK = 10  # pages per docling call, so blocks show up progressively

_converter: DocumentConverter | None = None
# ponytail: one conversion at a time; use a worker pool or task queue if several users share the server.
_lock = threading.Lock()


def converter() -> DocumentConverter:
    global _converter
    if _converter is None:  # model loading is slow, so do it once, on first use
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
            blocks.append({
                "id": f"{pdf_id}:{page}:{idx}",
                "page": page,
                "label": str(item.label.value),
                "text": getattr(item, "text", ""),
                "box": [b.l / size.width, b.t / size.height, b.r / size.width, b.b / size.height],
            })
    return blocks


def segment(library: Library, pdf_id: int) -> None:
    """Segment the PDF chunk by chunk from where it left off, committing each chunk."""
    with closing(library.connect()) as con:
        pdfs, blocks = PdfRepo(con), BlockRepo(con)
        pdf = pdfs.get(pdf_id)
        if pdf is None:
            return
        try:
            for start in range(pdf["done"] + 1, pdf["pages"] + 1, CHUNK):
                end = min(start + CHUNK - 1, pdf["pages"])
                with _lock:
                    doc = converter().convert(library.pdf_path(pdf_id), page_range=(start, end)).document
                with con:  # one transaction per chunk: blocks and progress land together
                    blocks.save(pdf_id, to_blocks(doc, pdf_id))
                    pdfs.set_done(pdf_id, end)
        except Exception as e:  # keep what was stored; surface the failure to the client
            with con:
                pdfs.set_error(pdf_id, str(e))
            return
    try:  # a failure here leaves the PDF readable but unsearchable; the next start retries it
        with _lock:  # the embedder and docling share the GPU
            retrieval.index(library, pdf_id)
    except Exception:
        retrieval.log.exception("indexing pdf %s failed", pdf_id)


def start(library: Library, pdf_id: int) -> None:
    threading.Thread(target=segment, args=(library, pdf_id), daemon=True).start()


def index_missing(library: Library) -> None:
    threading.Thread(target=retrieval.index_missing, args=(library, _lock), daemon=True).start()
