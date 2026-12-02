"""Schema extraction, the API's side: which JSON Schemas the extractor can fill, and the document as rows of text for
the worker, which runs GLiNER2.5 (worker/worker/extract/extractor.py) and sends the values back through the results stream.

A schema is a JSON Schema object. Its properties are the fields, each one of:
- text `{"type": "string"}` (a date is `{"type": "string", "format": "date"}`), number `{"type": "number"}`;
- a list of text `{"type": "array", "items": {"type": "string"}}`;
- a table `{"type": "array", "items": {"type": "object", "properties": {...}, "required": [...]}}`, whose own
  properties are text or numbers. `required` drops rows missing those fields (section rows, totals).
Nested objects aren't supported (the extractor skips them), so they're refused here rather than silently ignored.
Values come back as raw text, as printed: a number field gives "$274,222.20".
"""

from app.features.extract.layout import Row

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
    """Rows of text as the worker takes them: plain JSON, every piece's span citing its block, and its table cell or
    line in the block."""
    return [
        {
            "text": r.text,
            "spans": [[s, e, block, list(cell) if cell else None, line] for s, e, block, cell, line in r.spans],
            "table": r.table,
            "one_line": r.one_line,
        }
        for r in rows
    ]


def places(value: dict, blocks: dict[str, dict]) -> list[dict]:
    """Where a value is on the page: [{page, box}], box in page fractions. Only boxes the parser gave, never guessed:

    - a value set from a selection keeps the selection's own rectangles (pdf.js's, saved with the edit);
    - else each source's table cell, or line of its block, as docling boxed it (the extractor cites the piece of
      text GLiNER's span fell in: layout.py reads those blocks piece by piece);
    - else the whole block: documents parsed before cells and lines had boxes, and values typed by hand.
    `blocks` are `BlockRepo.with_lines`; a source block no longer there (re-parsed away) is left out."""
    if value.get("places"):
        return value["places"]
    out: list[dict] = []
    for source in value.get("source") or []:
        block = blocks.get(source["block"])
        if block is None:
            continue
        box = _part(block, source.get("cell"), source.get("line")) or block["box"]
        place = {"page": block["page"], "box": box}
        if place not in out:
            out.append(place)
    return out


def _part(block: dict, cell: list[int] | None, line: int | None) -> list[float] | None:
    """The box of a table cell [row, col] or of line `line` of the block, when the parser kept one."""
    if cell:
        row, col = cell
        found = next((c for c in block.get("cells") or [] if c["row"] == row and c["col"] <= col < c["col_end"]), None)
        return found.get("box") if found else None
    lines = block.get("lines") or []
    return lines[line]["box"] if line is not None and line < len(lines) else None
