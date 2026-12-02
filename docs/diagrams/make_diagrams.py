"""Draws docs/diagrams/architecture.svg and docs/diagrams/document-flow.svg, the two pictures in the README.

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
            ["MCP server (Python SDK):", "tools that call the API", "as the caller"],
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
                "accounts and sign-in",
                "projects, documents, uploads",
                "highlights and notes",
                "search and Ask chats",
                "extraction schemas",
                "",
                "the only process that writes",
                "the database",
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
    b.append(arrow([(554, 386), (624, 386)], "HTTP,\ncaller's token", label_dy=-22))
    b.append(arrow([(759, 442), (759, 520)], "reads, writes", label_dx=44, label_dy=4, both=True))
    b.append(arrow([(894, 190), (964, 190)], "jobs", label_dy=-8))
    b.append(arrow([(964, 262), (894, 262)], "results", label_dy=-8))
    b.append(arrow([(1110, 296), (1110, 540)], "take jobs", label_at=(1068, 400)))
    b.append(arrow([(1190, 540), (1190, 296)], "send results", label_at=(1236, 430)))
    b.append(arrow([(958, 590), (894, 590)], "read PDFs", dashed=True, label_dy=-8))
    return svg(1310, 830, "".join(b), "Document Reader architecture")


def flow() -> str:
    b = [text(36, 48, "From a document to answers and extracted values", size=20, weight=600)]
    b.append(
        text(
            36,
            72,
            "What happens to an upload, and to a question, step by step. White boxes run in the backend; orange ones are models in the workers.",
            size=13,
            color=MUTED,
        )
    )
    model = "#fff7ed"  # a model's box
    lanes = [
        (100, "1  Upload and parse"),
        (290, "2  Index for search"),
        (450, "3  Ask a question"),
        (610, "4  Extract values"),
    ]
    for y, label in lanes:
        b.append(f'<line x1="36" y1="{y - 12}" x2="1494" y2="{y - 12}" stroke="#e4e4e7"/>')
        b.append(text(36, y + 12, label, size=13, weight=600, color=MUTED))

    # 1 Upload and parse
    y = 128
    b.append(
        box(
            36,
            y,
            200,
            120,
            "PDF or photo",
            ["a paper, a receipt, a scan", "(PNG, JPEG, WebP become", "one-page PDFs)"],
            icons=["react"],
            title_size=14,
        )
    )
    b.append(
        box(
            280,
            y,
            210,
            120,
            "backend",
            ["stores the file, queues", "10 pages at a time"],
            icons=["fastapi"],
            title_size=14,
        )
    )
    b.append(
        box(
            534,
            y,
            190,
            120,
            "queue gpu",
            ["Redis + RQ: one job", "at a time on the GPU"],
            icons=["redis"],
            title_size=14,
        )
    )
    b.append(
        box(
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
            icons=["huggingface"],
            fill=model,
            stroke="#fdba74",
            title_size=14,
        )
    )
    b.append(
        box(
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
            icons=["sqlite"],
            title_size=14,
        )
    )
    for x1, x2 in ((236, 280), (490, 534), (724, 768), (1068, 1112)):
        b.append(arrow([(x1, y + 60), (x2, y + 60)]))

    # 2 Index
    y = 318
    b.append(
        box(
            280,
            y,
            260,
            104,
            "chunking",
            ["blocks into paragraphs, each led", "by its section's heading path"],
            icons=["fastapi"],
            title_size=14,
        )
    )
    b.append(
        box(
            584,
            y,
            300,
            104,
            "EmbeddingGemma 2",
            ["each paragraph as 256 numbers", "that capture its meaning"],
            icons=["huggingface"],
            fill=model,
            stroke="#fdba74",
            title_size=14,
        )
    )
    b.append(
        box(
            928,
            y,
            300,
            104,
            "search index",
            ["vectors (meaning) and an FTS5", "keyword index, in library.db"],
            icons=["sqlite"],
            title_size=14,
        )
    )
    b.append(
        arrow([(1240, 248), (1240, 290), (410, 290), (410, y)], "once a document's blocks are in", label_at=(825, 284))
    )
    b.append(arrow([(540, y + 52), (584, y + 52)]))
    b.append(arrow([(884, y + 52), (928, y + 52)]))

    # 3 Ask
    y = 478
    b.append(
        box(
            36, y, 200, 104, "a question", ["from the Ask panel,", "or Claude via MCP"], icons=["claude"], title_size=14
        )
    )
    b.append(
        box(
            280,
            y,
            260,
            104,
            "EmbeddingGemma 2",
            ["the question as 256 numbers", "(query worker, CPU)"],
            icons=["huggingface"],
            fill=model,
            stroke="#fdba74",
            title_size=14,
        )
    )
    b.append(
        box(
            584,
            y,
            300,
            104,
            "hybrid ranking",
            ["by meaning (cosine) and by", "keyword (BM25), merged by rank"],
            icons=["sqlite"],
            title_size=14,
        )
    )
    b.append(
        box(
            928,
            y,
            300,
            104,
            "gte reranker",
            ["reads question + passage together,", "scores 0–1, drops weak matches"],
            icons=["huggingface"],
            fill=model,
            stroke="#fdba74",
            title_size=14,
        )
    )
    b.append(
        box(1272, y, 222, 104, "passages", ["best first, each citing", "its block ids"], icons=["react"], title_size=14)
    )
    for x1, x2 in ((236, 280), (540, 584), (884, 928), (1228, 1272)):
        b.append(arrow([(x1, y + 52), (x2, y + 52)]))
    b.append(arrow([(1078, y - 56), (1078, y - 30), (734, y - 30), (734, y)], dashed=True))

    # 4 Extract
    y = 640
    b.append(
        box(
            36,
            y,
            200,
            120,
            "a schema",
            ["the values to pull out:", "store, total, items…", "(JSON Schema)"],
            icons=["react"],
            title_size=14,
        )
    )
    b.append(
        box(
            280,
            y,
            260,
            120,
            "rows of text",
            ["blocks read line by line; a table", 'row as "Item: Croissant  Qty: 2",', "each piece citing its cell"],
            icons=["fastapi"],
            title_size=14,
        )
    )
    b.append(
        box(
            584,
            y,
            300,
            120,
            "GLiNER2.5",
            ["finds each field's text in the", "rows: nothing is generated, so", "every value is the document's own"],
            icons=["huggingface"],
            fill=model,
            stroke="#fdba74",
            title_size=14,
        )
    )
    b.append(
        box(
            928,
            y,
            300,
            120,
            "values with sources",
            ['{text: "$11.50", confidence: 0.99,', " source: block, table cell}", "saved; edits survive re-runs"],
            icons=["sqlite"],
            title_size=14,
        )
    )
    b.append(
        box(
            1272,
            y,
            222,
            120,
            "on the page",
            ["click a value: it is", "highlighted where it", "was found"],
            icons=["react"],
            title_size=14,
        )
    )
    for x1, x2 in ((236, 280), (540, 584), (884, 928), (1228, 1272)):
        b.append(arrow([(x1, y + 60), (x2, y + 60)]))
    b.append(
        arrow(
            [(1150, 248), (1150, 270), (1520, 270), (1520, 790), (410, 790), (410, y + 120)],
            "the same blocks",
            label_at=(965, 784),
        )
    )
    return svg(1540, 810, "".join(b), "Document Reader: from a document to answers and extracted values")


if __name__ == "__main__":
    (HERE / "architecture.svg").write_text(architecture())
    (HERE / "document-flow.svg").write_text(flow())
    print("wrote", HERE / "architecture.svg", "and", HERE / "document-flow.svg")
