"""Parse the sample documents with docling into Document Reader's blocks, with table cells.

The converter settings are the worker's (worker/worker/jobs.py), with two additions the extractor needs:
- `cells` on table blocks: docling's table structure (row, columns, header flags), which the worker doesn't store yet.
- An OCR fallback: if the PDF's text layer has U+FFFD (a font with no usable text mapping, as in the brokerage
  statement, where "$274,222.20" reads "$2��,222�20"), convert again with full-page OCR.

Each sample's blocks go to samples/<name>/blocks.json, so the experiment needs no docling. Runs in the worker's
environment (it has docling), on the CPU so it leaves the GPU workers alone:
    cd worker && CUDA_VISIBLE_DEVICES= uv run --with loguru python ../extractor/parse.py
"""

import json
import time
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import CoordOrigin, DoclingDocument, TableItem
from loguru import logger

HERE = Path(__file__).resolve().parent
LIBRARY = HERE.parent / "backend" / "data" / "pdfs"  # uploaded images are stored here as one-page PDFs


def converter(ocr: bool) -> DocumentConverter:
    options = PdfPipelineOptions()
    if ocr:
        options.do_ocr = True
        options.ocr_options.force_full_page_ocr = True
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def to_blocks(doc: DoclingDocument, pdf_id: int) -> list[dict]:
    """As the worker's to_blocks (ids "pdf:page:index", boxes as page fractions), plus `cells` on tables."""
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
                "text": getattr(item, "text", "") or "",
                "box": [b.l / size.width, b.t / size.height, b.r / size.width, b.b / size.height],
            }
            if isinstance(item, TableItem):
                block["cells"] = [
                    {
                        "row": c.start_row_offset_idx,
                        "col": c.start_col_offset_idx,
                        "col_end": c.end_col_offset_idx,
                        "text": " ".join(c.text.split()),
                        "header": bool(c.column_header),
                    }
                    for c in item.data.table_cells
                    if c.text.strip()
                ]
            blocks.append(block)
    return blocks


def garbled(blocks: list[dict]) -> int:
    texts = [b["text"] for b in blocks] + [c["text"] for b in blocks for c in b.get("cells", [])]
    return sum(t.count("�") for t in texts)


def parse(name: str, pdf_id: int) -> dict:
    path = LIBRARY / f"{pdf_id}.pdf"
    t = time.perf_counter()
    blocks = to_blocks(converter(ocr=False).convert(path).document, pdf_id)
    bad = garbled(blocks)
    if bad:
        logger.info("{}: {} garbled characters in the text layer, converting again with OCR", name, bad)
        blocks = to_blocks(converter(ocr=True).convert(path).document, pdf_id)
    seconds = time.perf_counter() - t
    logger.info("{}: {} blocks, {} tables, {:.1f}s", name, len(blocks), sum("cells" in b for b in blocks), seconds)
    return {
        "source": f"backend/data/pdfs/{pdf_id}.pdf",
        "ocr_fallback": bool(bad),
        "garbled_chars": bad,
        "parse_seconds": round(seconds, 1),
        "blocks": blocks,
    }


if __name__ == "__main__":
    for sample in json.loads((HERE / "samples" / "samples.json").read_text()):
        out = HERE / "samples" / sample["name"] / "blocks.json"
        out.write_text(json.dumps(parse(sample["name"], sample["pdf"]), indent=1, ensure_ascii=False))
