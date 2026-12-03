"""Schema extraction with GLiNER2.5: a document's rows of text and a JSON Schema in, the schema's values out.

`extract_job` (queue `gpu`, the GPU worker) runs it for the app: the API sends the rows and the schema, and the values
go to `pr:results` for the API's db-writer to save. GLiNER2.5-base loads on the first job and stays, beside docling and
the embedder; jobs in this worker run one at a time, so their memory peaks never overlap (docs/extract-ui.md).
`extract` is the extractor itself; extractor/ runs it on fixed samples for the experiment.

Input: the document as rows of text from the parser (backend/app/features/extract/layout.py), each piece of text remembering
its block, and its table cell or line in the block, and a JSON Schema. Output: the schema's shape, each value
`{"text", "confidence", "source": [{"block", "cell", "line"?}]}`: the pieces GLiNER's span overlaps.
Nothing is generated: every value is a span of the document's text, so it always points at where it came from. Values
are raw text, as printed: "$274,222.20", not 274222.2.

- Single fields (strings, numbers, lists of strings): one GLiNER2 entity label per field ("customerName" ->
  "customer name"), described by the schema's description, over the whole text. The most confident span wins; ties
  go to the earliest in the document.
- Arrays of objects: one row is one item. Each table, and the one-line rows outside tables (a receipt's items), are
  read row by row with the item's fields as labels. In a table each field keeps to the column most rows took it
  from; rows missing a required field are dropped (section rows, totals). The source giving the most items wins.

Not handled yet: nested objects, and long documents (it reads the whole text; on a paper the reference list wins).
"""

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass

from worker.results import publish

log = logging.getLogger(__name__)

MODEL = "fastino/gliner2.5-base-v1"  # 31/48 on the samples; small 15/48, multi 20/48 (extractor/README.md)
THRESHOLD = 0.5
CHUNK_WORDS, CHUNK_OVERLAP = 384, 64  # GLiNER2's long-document windows (its defaults)
LINES = "lines"  # the name of the array source made of one-line rows outside tables


@dataclass
class Row:
    """One row of text and where each piece came from: spans [(start, end, block id, [row, col] or None, line or
    None)]; older rows (the experiment's samples) have no line. Built by backend/app/features/extract/layout.py, which has
    the same fields; this side only reads them."""

    text: str
    spans: list
    table: str | None = None  # the table block this row belongs to
    one_line: bool = False  # made only of short blocks: a line of a list or a form, not a paragraph


def as_text(rows: list[Row]) -> tuple[str, list]:
    """The rows as one text, one per line, with their spans moved to document offsets (as layout.as_text)."""
    text, spans = "", []
    for row in rows:
        spans += [(s + len(text), e + len(text), *rest) for s, e, *rest in row.spans]
        text += row.text + "\n"
    return text, spans


_model = None
_model_lock = threading.Lock()


def model():
    """GLiNER2.5-base, loaded once per worker process on the first extraction. GPU when there is one;
    EXTRACT_DEVICE overrides."""
    global _model
    with _model_lock:
        if _model is None:
            import torch
            from gliner2 import AutoExtractor

            device = os.environ.get("EXTRACT_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
            _model = AutoExtractor.from_pretrained(MODEL, map_location=device)
            log.info("extractor %s loaded on %s", MODEL, device)
    return _model


def extract_job(extraction_id: str, run: int, pdf_id: str, rows: list[dict], schema: dict) -> int:
    """Fill `schema` from the document's rows (as the API sends them) and add the values, or the error, to
    `pr:results`, tagged with the run so the API can drop a stale one. Returns the number of fields filled."""
    tag = {"extraction_id": extraction_id, "run": run}
    try:
        result, stats = extract(model(), [Row(**r) for r in rows], schema, THRESHOLD)
    except Exception:  # out of GPU memory, a schema the model chokes on: report it, so the user can retry
        log.exception("extraction %s run %s (pdf %s) failed", extraction_id, run, pdf_id)
        publish("extraction_error", pdf_id, **tag, error="the model couldn't process this document")  # the log has why
        return 0
    stats = {k: round(v, 3) if isinstance(v, float) else v for k, v in stats.items()}
    publish("extraction", pdf_id, **tag, result=json.dumps(result), stats=json.dumps(stats), model=MODEL)
    log.info(
        "extraction %s run %s (pdf %s): %s words in %.2fs", extraction_id, run, pdf_id, stats["words"], stats["total"]
    )
    return sum(v is not None and v != [] for v in result.values())


def label(name: str) -> str:
    """customerName / customer_name -> 'customer name': GLiNER2 was trained on natural-language labels."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").lower()


def _labels(props: dict) -> dict[str, str]:
    """GLiNER2 labels for schema properties, each described by the property's description."""
    return {label(k): (p.get("description") or label(k)) for k, p in props.items()}


def _cite(entity: dict, spans: list) -> dict:
    """An extracted span as a value: its text, the model's confidence, and the pieces of text it overlaps (block,
    and table cell or line), so the app can point at exactly those."""
    start, end = entity["start"], entity["end"]
    source = []
    for s, e, block, cell, *line in spans:
        if s < end and start < e:
            piece = {"block": block, "cell": list(cell) if cell else None}
            if line and line[0] is not None:
                piece["line"] = line[0]
            source.append(piece)
    return {"text": entity["text"], "confidence": round(entity.get("confidence", 0.0), 3), "source": source}


# ---------- single fields ----------


def extract_fields(model, text: str, spans: list, props: dict, threshold: float) -> dict:
    """Single fields: entity spans over the whole text. A list field keeps every span, in document order."""
    found = model.extract_entities_long(
        text,
        _labels(props),
        threshold=threshold,
        chunk_size=CHUNK_WORDS,
        chunk_overlap=CHUNK_OVERLAP,
        include_spans=True,
        include_confidence=True,
    )["entities"]
    out = {}
    for key, prop in props.items():
        hits = found.get(label(key), [])
        if prop.get("type") == "array":
            out[key] = [_cite(h, spans) for h in sorted(hits, key=lambda h: h["start"])]
        else:
            best = min(hits, key=lambda h: (-round(h["confidence"], 2), h["start"]), default=None)
            out[key] = _cite(best, spans) if best else None
    return out


# ---------- arrays of objects ----------


def _array_sources(rows: list[Row]) -> dict[str, list[Row]]:
    """Candidate lists of items: each table's rows, then the one-line rows outside tables."""
    sources: dict[str, list[Row]] = {}
    for row in rows:
        if row.table:
            sources.setdefault(row.table, []).append(row)
    sources[LINES] = [row for row in rows if row.one_line]
    return sources


def _read_rows(model, rows: list[Row], labels: dict, threshold: float) -> list[dict]:
    """Each row read on its own: per label, the row's most confident span."""
    outs = model.batch_extract_entities(
        [r.text for r in rows], labels, threshold=threshold, include_spans=True, include_confidence=True
    )
    return [
        {
            lab: _cite(max(hits, key=lambda h: h["confidence"]), row.spans)
            for lab, hits in out["entities"].items()
            if hits
        }
        for row, out in zip(rows, outs, strict=True)
    ]


def _column(value: dict) -> int | None:
    cell = value["source"][0]["cell"] if value["source"] else None
    return cell[1] if cell else None


def _keep_columns(picked: list[dict]) -> list[dict]:
    """In a table, each field keeps to the column most rows took it from: a total or section row can't pass another
    column's value off as this field."""
    columns = {}
    for lab in {lab for values in picked for lab in values}:
        cols = [_column(values[lab]) for values in picked if lab in values]
        columns[lab] = max(set(cols), key=cols.count)
    return [{lab: v for lab, v in values.items() if _column(v) == columns[lab]} for values in picked]


def extract_items(model, rows: list[Row], item: dict, threshold: float) -> tuple[list[dict], str | None]:
    """An array of objects, one row per item. Returns the items of the source that gives the most (tables win ties),
    and that source: a table's block id or "lines"."""
    props = item["properties"]
    required = [label(k) for k in (item.get("required") or props)]
    best: tuple[list[dict], str | None] = ([], None)
    for name, source_rows in _array_sources(rows).items():
        if not source_rows:
            continue
        picked = _read_rows(model, source_rows, _labels(props), threshold)
        if name != LINES:
            picked = _keep_columns(picked)
        items = [{k: v[label(k)] for k in props if label(k) in v} for v in picked if all(r in v for r in required)]
        log.debug("%s: %s rows, %s items", name, len(source_rows), len(items))
        if len(items) > len(best[0]):
            best = (items, name)
    return best


# ---------- all together ----------


def _is_record_array(prop: dict) -> bool:
    return prop.get("type") == "array" and prop.get("items", {}).get("type") == "object"


def _single_fields(props: dict) -> dict:
    """Properties read as single fields; nested objects are skipped (not supported yet)."""
    nested = [k for k, p in props.items() if p.get("type") == "object"]
    if nested:
        log.warning("nested objects aren't supported yet, skipped: %s", nested)
    return {k: p for k, p in props.items() if not _is_record_array(p) and k not in nested}


def extract(model, rows: list[Row], schema: dict, threshold: float = THRESHOLD) -> tuple[dict, dict]:
    """Fill `schema` (a JSON Schema object) from the document's `rows`. Returns the result, in the schema's order,
    and stats: seconds for single fields, arrays and both, the text's word count, and each array's source."""
    text, spans = as_text(rows)
    props = schema["properties"]
    t0 = time.perf_counter()
    fields = _single_fields(props)
    result = extract_fields(model, text, spans, fields, threshold) if fields else {}
    t1 = time.perf_counter()
    sources = {}
    for key, prop in props.items():
        if _is_record_array(prop):
            result[key], sources[key] = extract_items(model, rows, prop["items"], threshold)
    t2 = time.perf_counter()
    stats = {
        "fields": t1 - t0,
        "arrays": t2 - t1,
        "total": t2 - t0,
        "words": len(text.split()),
        "array_sources": sources,
    }
    return {k: result[k] for k in props if k in result}, stats
