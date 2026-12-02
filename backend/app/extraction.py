"""Schema extraction, the API's side: which JSON Schemas the extractor can fill, and the document as rows of text for
the worker, which runs GLiNER2.5 (worker/worker/extractor.py) and sends the values back through the results stream.

A schema is a JSON Schema object. Its properties are the fields, each one of:
- text `{"type": "string"}` (a date is `{"type": "string", "format": "date"}`), number `{"type": "number"}`;
- a list of text `{"type": "array", "items": {"type": "string"}}`;
- a table `{"type": "array", "items": {"type": "object", "properties": {...}, "required": [...]}}`, whose own
  properties are text or numbers. `required` drops rows missing those fields (section rows, totals).
Nested objects aren't supported (the extractor skips them), so they're refused here rather than silently ignored.
Values come back as raw text, as printed: a number field gives "$274,222.20".
"""

from app.retrieval.layout import Row

MAX_FIELDS = 60  # per schema, table columns included
MAX_NAME = 80
MAX_DESCRIPTION = 1000
SCALARS = {"string", "number", "integer"}


class BadSchema(ValueError):
    """The schema can't be extracted; the message says why, for the person who wrote it."""


def check_schema(schema: object) -> dict:
    """`schema` if the extractor can fill it, else BadSchema saying what's wrong."""
    if not isinstance(schema, dict) or schema.get("type") != "object" or not isinstance(schema.get("properties"), dict):
        raise BadSchema('A schema is a JSON object with "type": "object" and its fields under "properties".')
    props = schema["properties"]
    if not props:
        raise BadSchema("A schema needs at least one field.")
    count = 0
    for key, prop in props.items():
        _check_field(key, prop, where="")
        count += 1
        if _is_table(prop):
            columns = prop["items"].get("properties")
            if not isinstance(columns, dict) or not columns:
                raise BadSchema(f'Table "{key}" needs at least one column under "items" → "properties".')
            for col, sub in columns.items():
                _check_field(col, sub, where=f'in table "{key}"', table=False)
                count += 1
            required = prop["items"].get("required", [])
            if not isinstance(required, list) or any(r not in columns for r in required):
                raise BadSchema(f'Table "{key}": every "required" name must be one of its columns.')
    if count > MAX_FIELDS:
        raise BadSchema(f"A schema can have at most {MAX_FIELDS} fields, table columns included; this one has {count}.")
    return schema


def _is_table(prop: dict) -> bool:
    return prop.get("type") == "array" and isinstance(prop.get("items"), dict) and prop["items"].get("type") == "object"


def _check_field(key: str, prop: object, where: str, table: bool = True) -> None:
    named = f'"{key}"' + (f" {where}" if where else "")
    if not key.strip() or len(key) > MAX_NAME or "." in key:
        raise BadSchema(f"Field names must be 1–{MAX_NAME} characters without dots: {named}.")
    if not isinstance(prop, dict):
        raise BadSchema(f'Field {named} must be an object such as {{"type": "string"}}.')
    description = prop.get("description", "")
    if not isinstance(description, str) or len(description) > MAX_DESCRIPTION:
        raise BadSchema(f"Field {named}: the description must be text of at most {MAX_DESCRIPTION} characters.")
    kind = prop.get("type")
    if kind in SCALARS:
        return
    if kind == "object":
        raise BadSchema(
            f"Field {named} is a nested object, which isn't supported yet. Use a table, or separate fields."
        )
    if kind == "array" and table and _is_table(prop):
        return
    if kind == "array" and isinstance(prop.get("items"), dict) and prop["items"].get("type") in SCALARS:
        return
    allowed = "text, number, list of text or table" if table else "text or number"
    raise BadSchema(f"Field {named} has a type the extractor can't fill; use {allowed}.")


def rows_payload(rows: list[Row]) -> list[dict]:
    """Rows of text as the worker takes them: plain JSON, every piece's span citing its block and cell."""
    return [
        {
            "text": r.text,
            "spans": [[s, e, block, list(cell) if cell else None] for s, e, block, cell in r.spans],
            "table": r.table,
            "one_line": r.one_line,
        }
        for r in rows
    ]


def places(value: dict, blocks: dict[str, dict]) -> list[dict]:
    """Where a value is on the page, as exactly as its blocks allow: [{page, box}], box in page fractions.

    - From a table cell: the cell's own box, when the parser kept it.
    - From a block made of several text cells (`lines`: lines, or words read by OCR): the part of those that holds the
      value's text, narrowed within a line by the share of its characters.
    - Otherwise, or when the text isn't found there (an edit typed by hand): the whole block.
    `blocks` are `BlockRepo.with_lines`; a source block no longer there (re-parsed away) is left out."""
    out: list[dict] = []
    for source in value.get("source") or []:
        block = blocks.get(source["block"])
        if block is None:
            continue
        cell = source.get("cell")
        boxes = _cell_box(block, cell) if cell else _within(value.get("text") or "", block.get("lines") or [])
        for box in boxes or [block["box"]]:
            place = {"page": block["page"], "box": box}
            if place not in out:
                out.append(place)
    return out


def _cell_box(block: dict, cell: list[int]) -> list[list[float]]:
    row, col = cell
    for c in block.get("cells") or []:
        if c["row"] == row and c["col"] <= col < c["col_end"] and c.get("box"):
            return [c["box"]]
    return []


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _within(text: str, lines: list[dict]) -> list[list[float]]:
    """The boxes of the parts of `lines` that spell `text`: the whole of it if it's there, else each of its words
    that is (a value the model joined from two blocks has only some of them in each)."""
    joined, starts = "", []
    for line in lines:
        starts.append(len(joined) + (1 if joined else 0))
        joined += (" " if joined else "") + _norm(line["text"])
    want = _norm(text)
    if not want:
        return []
    spans = []
    if (at := joined.find(want)) >= 0:
        spans.append((at, at + len(want)))
    else:
        pos = 0
        for word in want.split():
            if (at := joined.find(word, pos)) >= 0:
                spans.append((at, at + len(word)))
                pos = at + len(word)
    boxes: list[list[float]] = []
    for a, b in spans:
        for line, start in zip(lines, starts, strict=True):
            n = len(_norm(line["text"]))
            lo, hi = max(a, start), min(b, start + n)
            if lo >= hi:
                continue
            x0, y0, x1, y1 = line["box"]
            box = [round(x0 + (x1 - x0) * (lo - start) / n, 5), y0, round(x0 + (x1 - x0) * (hi - start) / n, 5), y1]
            if boxes and boxes[-1][1] == y0 and boxes[-1][3] == y1 and abs(boxes[-1][2] - box[0]) < 0.02:
                boxes[-1][2] = box[2]  # words next to each other on one line: one box
            else:
                boxes.append(box)
    return boxes
