"""A document's blocks as rows of text in reading order, each piece remembering the block (and table cell) it came
from. The extractor reads a document this way (extractor/); search reads it as chunks (chunking.py), and picks the line that answers from these rows (lines.py). Both skip
docling's page headers and footers (documents/labels.py); only the chunker also drops running heads docling missed.

- Short blocks on one visual line are joined left to right, so a label and its value are read together: docling
  gives "Order total:" and "$14.71" as two blocks, the row is `Order total:  $14.71`.
- A tall block (a paragraph) is a row of its own, so paragraphs in two columns never merge.
- A table is one row per table row, each cell prefixed by its column header when it has one:
  `Account Number: 111-111111  Ending Value: $103,351.18`.
- A block docling built from several text cells (its `lines`: lines of text, or what OCR read) is read cell by cell,
  joined by spaces as docling joins them, so a value found in it points at its cell's box, as a table value does.
"""

from dataclasses import dataclass, field

from app.features.documents.labels import SKIP

LINE_MAX_HEIGHT = 0.03  # page fraction: a block this short is one line of text and may join others on its line
SAME_LINE_OVERLAP = 0.5  # two short blocks share a line if they overlap vertically by half the shorter one
GAP = "  "  # between blocks on a line and between table cells; "; " made the model take the previous row's value
SKIP_LABELS = SKIP | {"picture"}  # the chunker's page headers and footers, and pictures


@dataclass
class Row:
    """One row of text, and where each piece came from: spans [(start, end, block id, (row, col) or None, line or
    None)], the last two a table cell and an index into the block's `lines`."""

    text: str = ""
    spans: list = field(default_factory=list)
    table: str | None = None  # the table block this row belongs to
    one_line: bool = False  # made only of short blocks: a line of a list or a form, not a paragraph

    def add(
        self,
        piece: str,
        block_id: str,
        cell: tuple[int, int] | None = None,
        prefix: str = "",
        line: int | None = None,
        gap: str = GAP,
    ) -> None:
        """Append `piece` (after `gap`, and `prefix` such as a column header), remembering where it came from."""
        gap = gap if self.text else ""
        start = len(self.text) + len(gap) + len(prefix)
        self.text += gap + prefix + piece
        self.spans.append((start, start + len(piece), block_id, cell, line))


def _order(block: dict) -> int:
    """Reading position within the page: the index in the block id "pdf:page:index"."""
    return int(block["id"].split(":")[2])


def _height(block: dict) -> float:
    return block["box"][3] - block["box"][1]


def _is_short(block: dict) -> bool:
    return _height(block) <= LINE_MAX_HEIGHT


def _column_headers(header_cells: list[dict]) -> dict[int, str]:
    """Column -> header text, joining stacked header rows; a header spanning columns names each of them."""
    headers: dict[int, str] = {}
    for c in header_cells:
        for col in range(c["col"], c["col_end"]):
            headers[col] = f"{headers.get(col, '')} {c['text']}".strip()
    return headers


def table_rows(block: dict) -> list[Row]:
    """A table's body rows, each cell prefixed by its column header."""
    by_row: dict[int, list[dict]] = {}
    for c in block["cells"]:
        by_row.setdefault(c["row"], []).append(c)
    header_rows = [r for r, cells in by_row.items() if all(c["header"] for c in cells)]
    headers = _column_headers([c for r in header_rows for c in by_row[r]])
    rows = []
    for r in sorted(set(by_row) - set(header_rows)):
        row = Row(table=block["id"])
        for c in sorted(by_row[r], key=lambda c: c["col"]):
            header = headers.get(c["col"])
            row.add(c["text"], block["id"], (r, c["col"]), prefix=f"{header}: " if header else "")
        rows.append(row)
    return rows


def _on_line(line: list[dict], b: dict) -> bool:
    """Whether short block `b` sits on `line` (a line of short blocks)."""
    if not all(_is_short(x) for x in line):
        return False
    top, bottom = min(x["box"][1] for x in line), max(x["box"][3] for x in line)
    overlap = min(bottom, b["box"][3]) - max(top, b["box"][1])
    return overlap >= SAME_LINE_OVERLAP * min(bottom - top, _height(b))


def _visual_lines(blocks: list[dict]) -> list[list[dict]]:
    """One page's non-table blocks grouped by visual line, each line left to right."""
    lines: list[list[dict]] = []
    for b in sorted(blocks, key=lambda b: b["box"][1]):
        line = next((ln for ln in lines if _is_short(b) and _on_line(ln, b)), None)
        if line is None:
            lines.append([b])
        else:
            line.append(b)
    return [sorted(ln, key=lambda b: b["box"][0]) for ln in lines]


def _line_row(line: list[dict]) -> Row:
    row = Row(one_line=all(_is_short(b) for b in line))
    for b in line:
        if b.get("lines"):
            for i, ln in enumerate(b["lines"]):
                row.add(" ".join(ln["text"].split()), b["id"], line=i, gap=" " if i else GAP)
        else:
            row.add(" ".join(b["text"].split()), b["id"])
    return row


def _page_rows(blocks: list[dict]) -> list[Row]:
    """One page's rows in reading order: tables and visual lines interleave by their first block's position."""
    tables = [b for b in blocks if b.get("cells")]
    lines = _visual_lines([b for b in blocks if not b.get("cells")])
    units = [(_order(t), table_rows(t)) for t in tables] + [(min(map(_order, ln)), [_line_row(ln)]) for ln in lines]
    return [row for _, rows in sorted(units, key=lambda u: u[0]) for row in rows]


def rows(blocks: list[dict]) -> list[Row]:
    """The document as rows of text, in reading order. `blocks` as Document Reader stores them
    ({id, page, label, text, box}, box in page fractions), with `cells` on tables and `lines` on blocks made of
    several text cells (BlockRepo.list with lines=True)."""
    usable = [b for b in blocks if b["label"] not in SKIP_LABELS and (b["text"].strip() or b.get("cells"))]
    pages = sorted({b["page"] for b in usable})
    return [row for page in pages for row in _page_rows([b for b in usable if b["page"] == page])]


def as_text(doc_rows: list[Row]) -> tuple[str, list]:
    """The rows as one text, one per line, with their spans moved to document offsets."""
    text, spans = "", []
    for row in doc_rows:
        spans += [(s + len(text), e + len(text), block, cell, line) for s, e, block, cell, line in row.spans]
        text += row.text + "\n"
    return text, spans
