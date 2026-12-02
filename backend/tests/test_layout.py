"""A document as rows of text: lines joined, tables as header-prefixed rows, every piece citing its block or cell."""

from app.features.extract.layout import as_text, rows


def block(id_: str, text: str, box: tuple[float, float, float, float], label: str = "text", **extra) -> dict:
    return {"id": id_, "page": int(id_.split(":")[1]), "label": label, "text": text, "box": list(box), **extra}


def cell(row: int, col: int, text: str, header: bool = False, col_end: int | None = None) -> dict:
    return {"row": row, "col": col, "col_end": col_end or col + 1, "text": text, "header": header}


def test_short_blocks_on_one_line_join_left_to_right():
    out = rows(
        [
            block("D:1:1", "$14.71", (0.7, 0.50, 0.8, 0.52)),
            block("D:1:0", "Order  total:", (0.1, 0.505, 0.3, 0.525)),
            block("D:1:2", "Thank you", (0.1, 0.60, 0.3, 0.62)),
        ]
    )
    assert [r.text for r in out] == ["Order total:  $14.71", "Thank you"]
    assert out[0].one_line
    assert out[0].spans == [(0, 12, "D:1:0", None, None), (14, 20, "D:1:1", None, None)]


def test_a_block_with_lines_is_read_line_by_line():
    """docling built "Wages, tips, other comp. 44629.35" from two OCR'd cells: each piece cites its line."""
    wages = block("D:1:0", "Wages, tips, other comp. 44629.35", (0.06, 0.02, 0.18, 0.04))
    wages["lines"] = [
        {"text": "Wages, tips, other comp.", "box": [0.06, 0.02, 0.17, 0.03]},
        {"text": "44629.35", "box": [0.12, 0.03, 0.18, 0.04]},
    ]
    (row,) = rows([wages, block("D:1:1", "7631.62", (0.3, 0.02, 0.4, 0.04))])
    assert row.text == "Wages, tips, other comp. 44629.35  7631.62"  # a block's lines joined as docling joins them
    assert [(row.text[s:e], line) for s, e, _, _, line in row.spans] == [
        ("Wages, tips, other comp.", 0),
        ("44629.35", 1),
        ("7631.62", None),
    ]


def test_a_paragraph_is_a_row_of_its_own():
    out = rows(
        [
            block("D:1:0", "Left column paragraph.", (0.05, 0.1, 0.45, 0.4)),
            block("D:1:1", "Right column paragraph.", (0.55, 0.1, 0.95, 0.4)),
        ]
    )
    assert [r.text for r in out] == ["Left column paragraph.", "Right column paragraph."]
    assert not any(r.one_line for r in out)


def test_table_rows_carry_their_column_headers():
    cells = [
        cell(0, 0, "Account", header=True),
        cell(0, 1, "Value", header=True, col_end=3),  # spans two columns: names both
        cell(1, 1, "Begin", header=True),
        cell(1, 2, "End", header=True),
        cell(2, 0, "111-111"),
        cell(2, 1, "$88.00"),
        cell(2, 2, "$103.00"),
    ]
    table = block("D:1:0", "| Account | Value |", (0.1, 0.1, 0.9, 0.3), label="table", cells=cells)
    (row,) = rows([table])
    assert row.text == "Account: 111-111  Value Begin: $88.00  Value End: $103.00"
    assert row.table == "D:1:0"
    assert [(row.text[s:e], c) for s, e, _, c, _ in row.spans] == [
        ("111-111", (2, 0)),
        ("$88.00", (2, 1)),
        ("$103.00", (2, 2)),
    ]


def test_furniture_and_pictures_are_skipped_and_pages_stay_in_order():
    out = rows(
        [
            block("D:1:0", "Running head", (0.1, 0.01, 0.5, 0.03), label="page_header"),
            block("D:1:1", "Page one.", (0.1, 0.1, 0.5, 0.3)),
            block("D:1:2", "", (0.1, 0.4, 0.5, 0.6), label="picture"),
            block("D:2:0", "Page two.", (0.1, 0.1, 0.5, 0.3)),
            block("D:2:1", "3", (0.5, 0.97, 0.52, 0.99), label="page_footer"),
        ]
    )
    assert [r.text for r in out] == ["Page one.", "Page two."]


def test_as_text_moves_spans_to_document_offsets():
    out = rows([block("D:1:0", "First.", (0.1, 0.1, 0.5, 0.3)), block("D:1:1", "Second.", (0.1, 0.4, 0.5, 0.6))])
    text, spans = as_text(out)
    assert text == "First.\nSecond.\n"
    assert [text[s:e] for s, e, *_ in spans] == ["First.", "Second."]
