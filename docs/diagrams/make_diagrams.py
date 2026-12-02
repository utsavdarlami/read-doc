"""Draws the README's pictures in docs/diagrams/: architecture.svg (how the parts connect) and one flow per
service: parser-flow.svg, search-flow.svg and extraction-flow.svg.

    python3 docs/diagrams/make_diagrams.py

Logos are from Simple Icons (https://simpleicons.org, CC0), copied into icons/ so this runs offline. Each is drawn as
an app-style tile: the brand colour behind a white mark. Edit the boxes and arrows below and run it again; the
SVGs are plain files, so GitHub shows them as images in both its light and dark themes (they carry their own white
background).
"""

import re
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT = "Inter, 'Segoe UI', Helvetica, Arial, sans-serif"
INK, MUTED, LINE, FILL = "#18181b", "#52525b", "#a1a1aa", "#ffffff"

# (tile background, mark colour). The mark is white unless the brand colour is too light to carry it.
BRANDS = {
    "redis": ("#FF4438", "#fff"),
    "sqlite": ("#003B57", "#fff"),
    "caddy": ("#1F88C0", "#fff"),
    "docker": ("#2496ED", "#fff"),
    "fastapi": ("#009688", "#fff"),
    "react": ("#20232A", "#61DAFB"),
    "huggingface": ("#FFD21E", "#18181b"),
    "pytorch": ("#EE4C2C", "#fff"),
    "python": ("#3776AB", "#fff"),
    "claude": ("#D97757", "#fff"),
    "modelcontextprotocol": ("#18181b", "#fff"),
    "typescript": ("#3178C6", "#fff"),
}


def icon(name: str, x: float, y: float, size: float = 30) -> str:
    """A logo tile with its top-left corner at (x, y)."""
    bg, fg = BRANDS[name]
    path = re.search(r'<path d="([^"]+)"', (HERE / "icons" / f"{name}.svg").read_text()).group(1)
    pad = size * 0.18
    scale = (size - 2 * pad) / 24
    return (
        f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{size * 0.24}" fill="{bg}"/>'
        f'<path d="{path}" fill="{fg}" transform="translate({x + pad} {y + pad}) scale({scale})"/>'
    )


def text(x, y, s, size=13, weight=400, color=INK, anchor="start", italic=False) -> str:
    style = ' font-style="italic"' if italic else ""
    return (
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{color}" '
        f'text-anchor="{anchor}"{style}>{escape(s)}</text>'
    )


def box(x, y, w, h, title, lines=(), icons=(), fill=FILL, stroke="#d4d4d8", title_size=15) -> str:
    """A card: logos and a bold title on the first line, then smaller lines of detail."""
    out = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>'
    ]
    ix = x + 14
    for name in icons:
        out.append(icon(name, ix, y + 13))
        ix += 36
    out.append(text(ix + (2 if icons else 0), y + 33, title, size=title_size, weight=600))
    for i, line in enumerate(lines):
        out.append(text(x + 14, y + 62 + i * 18, line, size=12.5, color=MUTED))
    return "".join(out)


def region(x, y, w, h, label, icons=(), dash="6 5") -> str:
    """A dashed area grouping boxes that run together (the Docker containers, the host workers)."""
    out = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="#f4f4f5" stroke="{LINE}" '
        f'stroke-width="1.2" stroke-dasharray="{dash}"/>'
    ]
    ix = x + 14
    for name in icons:
        out.append(icon(name, ix, y + 10, 22))
        ix += 28
    out.append(text(ix + 2, y + 26, label, size=12.5, weight=600, color=MUTED))
    return "".join(out)


def arrow(
    points, label=None, at=0.5, dashed=False, color="#71717a", label_dx=0, label_dy=-6, both=False, label_at=None
) -> str:
    """A line through `points` with an arrowhead at the end (and the start, with `both`), and an optional label
    placed on the first segment at fraction `at` of the way, or at `label_at`."""
    d = "M " + " L ".join(f"{px} {py}" for px, py in points)
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    start = ' marker-start="url(#head-start)"' if both else ""
    out = [f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash}{start} marker-end="url(#head)"/>']
    if label:
        (x1, y1), (x2, y2) = points[0], points[1]
        lx, ly = x1 + (x2 - x1) * at + label_dx, y1 + (y2 - y1) * at + label_dy
        if label_at:
            lx, ly = label_at
        for i, part in enumerate(label.split("\n")):
            out.append(
                f'<text x="{lx}" y="{ly + i * 15}" font-family="{FONT}" font-size="12" fill="{INK}" '
                f'text-anchor="middle" paint-order="stroke" stroke="#ffffff" stroke-width="5" '
                f'stroke-linejoin="round">{escape(part)}</text>'
            )
    return "".join(out)


def svg(w, h, body, title) -> str:
    defs = (
        "<defs>"
        '<marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M0 0 L10 5 L0 10 z" fill="#71717a"/></marker>'
        '<marker id="head-start" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" '
        'orient="auto"><path d="M10 0 L0 5 L10 10 z" fill="#71717a"/></marker>'
        "</defs>"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
        f'aria-label="{escape(title)}"><title>{escape(title)}</title>{defs}'
        f'<rect width="{w}" height="{h}" rx="18" fill="#ffffff"/>{body}</svg>\n'
    )


def architecture() -> str:
    b = [text(36, 48, "Document Reader: how the parts connect", size=20, weight=600)]
    b.append(
        text(
            36,
            72,
            "The web, mcp, backend and redis containers run in Docker Compose; the models run on the host, on its GPU.",
            size=13,
            color=MUTED,
        )
    )

    # Who uses it
    b.append(text(36, 120, "PEOPLE AND AGENTS", size=11.5, weight=600, color=MUTED))
    b.append(box(36, 134, 220, 112, "Browser", ["The reader: React +", "TypeScript, pdf.js"], icons=["react"]))
    b.append(
        box(36, 330, 220, 112, "Claude", ["Claude Code or the Agent", "SDK, with an access token"], icons=["claude"])
    )

    # Docker Compose
    b.append(region(300, 100, 970, 370, "Docker Compose", icons=["docker"]))
    b.append(box(324, 146, 230, 100, "web", ["Caddy: serves the app;", "/api → backend, /mcp → mcp"], icons=["caddy"]))
    b.append(
        box(
            324,
            330,
            230,
            112,
            "mcp",
            ["MCP server (Python SDK):", "each tool is an API call;", "no database access"],
            icons=["modelcontextprotocol"],
        )
    )
    b.append(
        box(
            624,
            146,
            270,
            296,
            "backend",
            [
                "FastAPI, Python 3.12",
                "",
                "one API, for the app and mcp:",
                "accounts and sign-in",
                "projects, documents, uploads",
                "highlights and notes",
                "search and Ask chats",
                "extraction schemas",
            ],
            icons=["fastapi"],
        )
    )
    b.append(
        box(
            964,
            146,
            262,
            150,
            "redis",
            [
                "RQ job queues:",
                "  gpu · query · rerank",
                "stream pr:results: what the",
                "workers send back",
            ],
            icons=["redis"],
        )
    )

    # Storage
    b.append(
        box(
            624,
            520,
            270,
            130,
            "Library on disk",
            [
                "library.db (SQLite): blocks, notes,",
                "chunks and their vectors, FTS5",
                "keyword index, users, extractions",
                "pdfs/: the uploaded files",
            ],
            icons=["sqlite"],
        )
    )

    # Workers
    b.append(region(940, 500, 330, 300, "On the host (GPU)", icons=["pytorch", "huggingface"]))
    b.append(
        box(
            958,
            540,
            274,
            82,
            "gpu worker",
            ["docling (layout, tables, OCR),", "EmbeddingGemma 2, GLiNER2.5"],
            title_size=14,
        )
    )
    b.append(box(958, 630, 274, 70, "query worker", ["EmbeddingGemma 2 on the CPU"], title_size=14))
    b.append(box(958, 708, 274, 70, "rerank worker", ["gte-reranker-modernbert-base"], title_size=14))

    # Arrows
    b.append(arrow([(256, 190), (324, 190)], "HTTPS", label_dy=-8))
    b.append(arrow([(256, 386), (290, 386), (290, 222), (324, 222)], "HTTPS", label_at=(290, 300)))
    b.append(arrow([(554, 180), (624, 180)], "/api", label_dy=-8))
    b.append(arrow([(440, 246), (440, 330)], "/mcp", label_dx=22, label_dy=4))
    b.append(arrow([(554, 386), (624, 386)], "API calls,\ncaller's token", label_dy=-22))
    b.append(arrow([(759, 442), (759, 520)], "reads, writes:\nthe only writer", label_at=(822, 475), both=True))
    b.append(arrow([(894, 190), (964, 190)], "jobs", label_dy=-8))
    b.append(arrow([(964, 262), (894, 262)], "results", label_dy=-8))
    b.append(arrow([(1110, 296), (1110, 540)], "take jobs", label_at=(1068, 400)))
    b.append(arrow([(1190, 540), (1190, 296)], "send results", label_at=(1236, 430)))
    b.append(arrow([(958, 590), (894, 590)], "read PDFs", dashed=True, label_dy=-8))
    return svg(1310, 830, "".join(b), "Document Reader architecture")


MODEL_FILL, MODEL_STROKE = "#fff7ed", "#fdba74"  # a model's box (orange); the backend's are white
STEPS = ((236, 280), (540, 584), (884, 928), (1228, 1272))  # the gaps between the five columns


def header(title: str) -> list[str]:
    return [
        text(36, 48, title, size=20, weight=600),
        text(36, 72, "White boxes run in the backend; orange ones are models in the workers.", size=13, color=MUTED),
    ]


def model_box(x, y, w, h, title, lines) -> str:
    return box(x, y, w, h, title, lines, icons=["huggingface"], fill=MODEL_FILL, stroke=MODEL_STROKE, title_size=14)


def step(x, y, w, h, title, lines, icon) -> str:
    return box(x, y, w, h, title, lines, icons=[icon], title_size=14)


def parser_flow() -> str:
    """The parser service: a file in, blocks out."""
    b, y = header("Parser service: from a file to blocks"), 100
    b.append(
        step(
            36,
            y,
            200,
            120,
            "PDF or photo",
            ["a paper, a receipt, a scan", "(PNG, JPEG, WebP become", "one-page PDFs)"],
            "react",
        )
    )
    b.append(step(280, y, 210, 120, "backend", ["stores the file, queues", "10 pages at a time"], "fastapi"))
    b.append(step(534, y, 190, 120, "queue gpu", ["Redis + RQ: one job", "at a time on the GPU"], "redis"))
    b.append(
        model_box(
            768,
            y,
            300,
            120,
            "docling",
            [
                "Heron: finds each block's kind/box",
                "TableFormer: table rows and cells",
                "RapidOCR: text of scans and photos",
            ],
        )
    )
    b.append(
        step(
            1112,
            y,
            382,
            120,
            "blocks → library.db",
            [
                "id k3x9p2qa7m:1:2 (document:page:index)",
                "label (heading, text, table…), text,",
                "box on the page, table cells",
            ],
            "sqlite",
        )
    )
    for x1, x2 in ((236, 280), (490, 534), (724, 768), (1068, 1112)):
        b.append(arrow([(x1, y + 60), (x2, y + 60)]))
    return svg(1530, 250, "".join(b), "Parser service: from a file to blocks")


def search_flow() -> str:
    """The search and ranking service: indexing a document, then answering a question."""
    b = header("Search and ranking service: indexing a document, and answering a question")
    for y, label in ((100, "Once per document"), (290, "For each question")):
        b.append(text(36, y + 4, label.upper(), size=11.5, weight=600, color=MUTED))
    y = 116
    b.append(step(36, y, 200, 104, "blocks", ["from the parser,", "in reading order"], "sqlite"))
    b.append(
        step(
            280,
            y,
            260,
            104,
            "chunking",
            ["blocks into paragraphs, each led", "by its section's heading path"],
            "fastapi",
        )
    )
    b.append(
        model_box(
            584, y, 300, 104, "EmbeddingGemma 2", ["each paragraph as 256 numbers", "that capture its meaning (gpu)"]
        )
    )
    b.append(
        step(
            928,
            y,
            300,
            104,
            "search index",
            ["vectors (meaning) and an FTS5", "keyword index, in library.db"],
            "sqlite",
        )
    )
    for x1, x2 in STEPS[:3]:
        b.append(arrow([(x1, y + 52), (x2, y + 52)]))
    y = 306
    b.append(step(36, y, 200, 104, "a question", ["from the Ask panel,", "or Claude via MCP"], "claude"))
    b.append(
        model_box(280, y, 260, 104, "EmbeddingGemma 2", ["the question as 256 numbers", "(query worker, on the CPU)"])
    )
    b.append(
        step(
            584,
            y,
            300,
            104,
            "hybrid ranking",
            ["by meaning (cosine) and by", "keyword (BM25), merged by rank"],
            "sqlite",
        )
    )
    b.append(
        model_box(
            928, y, 300, 104, "gte reranker", ["reads question + passage together,", "scores 0–1, drops weak matches"]
        )
    )
    b.append(step(1272, y, 222, 104, "passages", ["best first, each citing", "its block ids"], "react"))
    for x1, x2 in STEPS:
        b.append(arrow([(x1, y + 52), (x2, y + 52)]))
    b.append(arrow([(1078, 220), (1078, 262), (734, 262), (734, y)], "looked up in", label_at=(906, 256), dashed=True))
    return svg(1530, 440, "".join(b), "Search and ranking service: indexing a document, and answering a question")


def extraction_flow() -> str:
    """The extraction service: a schema and a document's blocks in, values pointing at the page out."""
    b = header("Extraction service: from a schema to values on the page")
    b.append(
        step(584, 96, 300, 96, "a schema", ["the values to pull out: store,", "total, items… (JSON Schema)"], "react")
    )
    y = 236
    b.append(step(36, y, 200, 120, "blocks", ["from the parser, with", "table cells and lines"], "sqlite"))
    b.append(
        step(
            280,
            y,
            260,
            120,
            "rows of text",
            ["blocks read line by line; a table", 'row as "Item: Croissant  Qty: 2",', "each piece citing its cell"],
            "fastapi",
        )
    )
    b.append(
        model_box(
            584,
            y,
            300,
            120,
            "GLiNER2.5",
            ["finds each field's text in the", "rows: nothing is generated, so", "every value is the document's own"],
        )
    )
    b.append(
        step(
            928,
            y,
            300,
            120,
            "values with sources",
            ['{text: "$11.50", confidence: 0.99,', " source: block, table cell}", "saved; edits survive re-runs"],
            "sqlite",
        )
    )
    b.append(
        step(1272, y, 222, 120, "on the page", ["click a value: it is", "highlighted where it", "was found"], "react")
    )
    for x1, x2 in STEPS:
        b.append(arrow([(x1, y + 60), (x2, y + 60)]))
    b.append(arrow([(734, 192), (734, y)]))
    return svg(1530, 386, "".join(b), "Extraction service: from a schema to values on the page")


if __name__ == "__main__":
    for name, draw in (
        ("architecture", architecture),
        ("parser-flow", parser_flow),
        ("search-flow", search_flow),
        ("extraction-flow", extraction_flow),
    ):
        (HERE / f"{name}.svg").write_text(draw())
        print("wrote", HERE / f"{name}.svg")
