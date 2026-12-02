"""Schema extraction with GLiNER2.5: a document's rows of text and a JSON Schema in, the schema's values out.

Input: the document as rows of text from the parser (backend/app/retrieval/layout.py), each piece of text remembering its block and table
cell, and a JSON Schema. Output: the schema's shape, each value `{"text", "confidence", "source": [{"block", "cell"}]}`.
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

import re
import time

from loguru import logger

from app.retrieval.layout import Row, as_text  # the backend's package: callers put backend/ on sys.path

CHUNK_WORDS, CHUNK_OVERLAP = 384, 64  # GLiNER2's long-document windows (its defaults)
LINES = "lines"  # the name of the array source made of one-line rows outside tables


def label(name: str) -> str:
    """customerName / customer_name -> 'customer name': GLiNER2 was trained on natural-language labels."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").lower()


def _labels(props: dict) -> dict[str, str]:
    """GLiNER2 labels for schema properties, each described by the property's description."""
    return {label(k): (p.get("description") or label(k)) for k, p in props.items()}


def _cite(entity: dict, spans: list) -> dict:
    """An extracted span as a value: its text, the model's confidence, and the blocks (and cells) it overlaps."""
    start, end = entity["start"], entity["end"]
    source = [
        {"block": block, "cell": list(cell) if cell else None} for s, e, block, cell in spans if s < end and start < e
    ]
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
        logger.debug("{}: {} rows, {} items", name, len(source_rows), len(items))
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
        logger.warning("nested objects aren't supported yet, skipped: {}", nested)
    return {k: p for k, p in props.items() if not _is_record_array(p) and k not in nested}


def extract(model, rows: list[Row], schema: dict, threshold: float = 0.5) -> tuple[dict, dict]:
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
