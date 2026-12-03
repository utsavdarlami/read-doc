"""Parsing: the RQ job that runs docling on a PDF's pages, on the GPU (README.md has an example). A pure function
of the PDF file: it never touches library.db and never calls the API. Each result goes to the Redis Stream `pr:results`, which the API's `db-writer`
consumer saves (backend/app/pipeline/).

Run with `SimpleWorker` (see README): jobs run in the worker process itself, so models load once, on the first job,
and stay loaded. The default worker forks a child per job, which would reload them every time, and CUDA can't be
used in a forked child anyway.
"""

import json
import logging
import os
import sys
from pathlib import Path

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import InputFormat, Page
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.utils.text_normalization import cell_text_lines, normalize_extracted_text
from docling_core.types.doc import BoundingBox, CoordOrigin, DoclingDocument, Size, TableItem

from worker.results import publish

log = logging.getLogger(__name__)

DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[3] / "backend" / "data"))

GARBLED = "\ufffd"  # what docling puts for a character the PDF's text layer has no mapping for

_converters: dict[bool, DocumentConverter] = {}


def converter(force_ocr: bool = False) -> DocumentConverter:
    """docling, loaded once per process on first use (model loading is slow). A page whose whole text layer is
    broken (a font with no character mapping) is read with OCR instead: docling's own check,
    `replace_broken_text_layer`. With `force_ocr`, every page is read with OCR; that's for the few pages still
    garbled after docling's check (see parse), so it runs on the CPU: the GPU has no room for a second set of
    docling's models beside the first one and the embedder."""
    if force_ocr not in _converters:
        options = PdfPipelineOptions()
        options.ocr_options.replace_broken_text_layer = True
        if force_ocr:
            options.ocr_options.force_full_page_ocr = True
            options.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.CPU)
        _converters[force_ocr] = DocumentConverter(
            allowed_formats=[InputFormat.PDF],
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
        )
    return _converters[force_ocr]


def parse(path: Path, pdf_id: str, start: int = 1, end: int = sys.maxsize) -> list[dict]:
    """Pages start..end of the PDF as blocks. docling replaces a page whose text layer is broken throughout; a page
    with only a few broken characters keeps its layer, and those are often the numbers that matter (the brokerage
    statement's portfolio value read "$2��,222�20"). So a page still garbled is converted again with OCR."""
    res = converter().convert(path, page_range=(start, end))
    blocks = to_blocks(res.document, pdf_id, res.pages)
    for page in garbled_pages(blocks):
        log.info("pdf %s page %s: garbled text, converting again with OCR", pdf_id, page)
        res = converter(force_ocr=True).convert(path, page_range=(page, page))
        again = to_blocks(res.document, pdf_id, res.pages)
        blocks = [b for b in blocks if b["page"] != page] + again
    return sorted(blocks, key=lambda b: (b["page"], int(b["id"].rsplit(":", 1)[1])))


def garbled_pages(blocks: list[dict]) -> list[int]:
    """Pages whose text, or a table cell's, has characters the PDF's text layer couldn't map (U+FFFD)."""
    texts = ((b["page"], t) for b in blocks for t in [b["text"], *(c["text"] for c in b.get("cells", []))])
    return sorted({page for page, text in texts if GARBLED in text})


def to_blocks(doc: DoclingDocument, pdf_id: str, pages: list[Page] | None = None) -> list[dict]:
    """Flatten body items into blocks with id "pdf:page:index"; `box` is [x0, y0, x1, y1] as page fractions. A table's
    text is docling's Markdown of it, and its `cells` are docling's: {row, col, col_end, text, header, box}, empty
    ones left out. A block made of several text cells (lines, or words read by OCR) keeps them as `lines`
    [{text, box}], from the conversion's `pages`, so a value inside it can be pointed at exactly."""
    clusters = _clusters(pages or [])
    blocks, seen = [], {}
    for item, _ in doc.iterate_items():
        for prov in getattr(item, "prov", None) or []:
            page = prov.page_no
            size = doc.pages[page].size
            b = prov.bbox
            if b.coord_origin == CoordOrigin.BOTTOMLEFT:
                b = b.to_top_left_origin(size.height)
            idx = seen[page] = seen.get(page, -1) + 1
            block = {
                "id": f"{pdf_id}:{page}:{idx}",
                "page": page,
                "label": str(item.label.value),
                "text": getattr(item, "text", ""),
                "box": [b.l / size.width, b.t / size.height, b.r / size.width, b.b / size.height],
            }
            if isinstance(item, TableItem):
                block["text"] = item.export_to_markdown(doc)
                block["cells"] = [
                    {
                        "row": c.start_row_offset_idx,
                        "col": c.start_col_offset_idx,
                        "col_end": c.end_col_offset_idx,
                        "text": " ".join(c.text.split()),
                        "header": c.column_header,
                        **({"box": _fraction(c.bbox, size)} if c.bbox else {}),
                    }
                    for c in item.data.table_cells
                    if c.text.strip()
                ]
            elif lines := _lines(clusters.get(page, []), block["box"]):
                block["lines"] = lines
            blocks.append(block)
    return blocks


def _fraction(b: BoundingBox, size: Size) -> list[float]:
    """A box in page points as [x0, y0, x1, y1] page fractions from the top left, rounded to keep results small."""
    if b.coord_origin == CoordOrigin.BOTTOMLEFT:
        b = b.to_top_left_origin(size.height)
    return [
        round(b.l / size.width, 5),
        round(b.t / size.height, 5),
        round(b.r / size.width, 5),
        round(b.b / size.height, 5),
    ]


def _clusters(pages: list[Page]) -> dict[int, list[tuple[list[float], list[dict]]]]:
    """By page number (`Page.page_no` counts from 1, like `prov.page_no`): each layout cluster's box and its text
    cells [{text, box}], in docling's order (the order its text is joined in)."""
    out: dict[int, list] = {}
    for p in pages:
        if p.assembled is None or p.size is None:
            continue
        for el in p.assembled.elements:
            # docling's own reading of the cells: the ones it keeps (cell_text_lines), cleaned the way it cleans a
            # block's text (normalize_extracted_text); it joins them with spaces into the block's text.
            kept = [c for c in el.cluster.cells if c.text.strip()]
            cells = [
                {"text": normalize_extracted_text(text), "box": _fraction(c.rect.to_bounding_box(), p.size)}
                for c, text in zip(kept, cell_text_lines(kept), strict=True)
            ]
            if cells:
                out.setdefault(p.page_no, []).append((_fraction(el.cluster.bbox, p.size), cells))
    return out


def _lines(clusters: list[tuple[list[float], list[dict]]], box: list[float], tolerance: float = 0.002) -> list[dict]:
    """The text cells of the cluster a block was made from (the one with its box), when there are several: a block of
    one cell already says where its text is."""
    for cluster_box, cells in clusters:
        if len(cells) > 1 and all(abs(a - b) <= tolerance for a, b in zip(cluster_box, box, strict=True)):
            return cells
    return []


def segment_chunk(pdf_id: str, start: int, end: int) -> int:
    """Segment pages start..end of the stored PDF and publish the blocks, or the error, to `pr:results`. Returns the
    number of blocks. A crash or timeout is left to RQ and the API's reconciler, which re-enqueues the chunk."""
    path = DATA_DIR / "pdfs" / f"{pdf_id}.pdf"
    if not path.exists():  # deleted after it was queued: nothing to do
        log.info("pdf %s is gone; skipping pages %s–%s", pdf_id, start, end)
        return 0
    try:
        blocks = parse(path, pdf_id, start, end)
    except Exception:  # any docling failure means a bad PDF: report it, so the user sees it and can retry
        log.exception("pdf %s pages %s–%s failed", pdf_id, start, end)
        publish("error", pdf_id, start=start, end=end, error=f"couldn't read pages {start}–{end}")  # the log has why
        return 0
    publish("blocks", pdf_id, start=start, end=end, blocks=json.dumps(blocks))
    return len(blocks)
