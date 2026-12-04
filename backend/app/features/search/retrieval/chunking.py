"""Grouping a document's blocks into search chunks: paragraphs, each led by its section's heading path."""

import re

from app.features.documents.labels import SKIP

# Bump CHUNKER when chunk() or indexing.embed_input() changes. Chunks are stored under indexing.INDEX, which includes
# it, so after a bump every PDF counts as unindexed and the reconciler re-chunks and re-embeds it once.
CHUNKER = 4  # 2: heading paths, furniture dropped, sentences whole; 3: one-page documents keep sections; 4: paragraphs
# A chunk is a paragraph: one docling text block, with blocks too small to mean much alone (labels, prices, list
# items, one-line captions) joined to their neighbours until it reaches MIN_CHARS. A join never makes a chunk longer
# than MAX_CHARS; a single longer block stays whole.
MIN_CHARS = 200
MAX_CHARS = 2000
HEADINGS = {"title", "section_header"}
# Headings. docling labels every heading section_header with no level, so the level comes from the text: "4.2 …" is
# level 2, "Abstract" or "References" level 1. In a paper with numbered sections, other unnumbered headings ("Case 1:
# …", but also figure labels docling calls headings) stay text; in a paper without numbers, every heading is level 1.
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*|[A-Z](?:\.\d+)+)\.?(?:\s|$)")
TOP_LEVEL = frozenset(
    """abstract introduction relatedwork background method methods methodology results discussion conclusion
    conclusions limitations futurework acknowledgments acknowledgements references bibliography appendix appendices
    keywords ccsconcepts""".split()
)
# Page furniture docling misses ("Manuscript submitted to ACM" as a footnote, the running title as a heading): short
# text repeated on this many pages of a document.
FURNITURE_PAGES = 3
FURNITURE_LEN = 120
SENTENCE_END = re.compile(r"[.!?:;)\]\"”']$")


def furniture(blocks: list[dict]) -> set[str]:
    """Texts that repeat on FURNITURE_PAGES or more pages: running heads and footers, not content."""
    pages: dict[str, set[int]] = {}
    for b in blocks:
        text = b["text"].strip()
        if text and len(text) <= FURNITURE_LEN:
            pages.setdefault(text, set()).add(b["page"])
    return {t for t, p in pages.items() if len(p) >= FURNITURE_PAGES}


def heading_level(text: str, path: list[tuple[int, str]], front: bool, numbered_doc: bool) -> int | None:
    """The heading's level (1 = top) given the headings above it as (level, text), or None for a heading
    that names no section and is kept as text: on the first page of a multi-page document (`front`), the title and
    author names before the first real section; and in a document with numbered sections (`numbered_doc`), every other unnumbered heading,
    because docling also labels figure labels and stray lines as headings."""
    if m := NUMBERED.match(text):
        return m.group(1).count(".") + 1
    if re.sub(r"[^a-z]", "", text.lower()) in TOP_LEVEL:
        return 1
    if numbered_doc or (front and not path):
        return None
    return 1


def chunk(blocks: list[dict]) -> list[dict]:
    """Groups blocks (in reading order) into paragraph-sized chunks {page, top, block_ids, text}.

    Each chunk is one paragraph under its section's heading path ("4 Results > 4.2 Strategies"), which starts its
    text, so the embedder and reranker know where it sits. A block becomes its own chunk once the current one has
    MIN_CHARS; smaller pieces are joined (a price to its item, list items to each other), and a short piece left at
    the end of a section joins the chunk before it. Chunks never cross a heading, and never split a sentence (docling
    splits a paragraph at a page or column break; those halves are joined, up to 2x MAX_CHARS). A heading's own
    block goes into the first chunk under it. Headings that name no section (see heading_level) are kept as text.
    Page furniture is dropped. docling gives a paragraph split across columns as several blocks with the same text;
    the repeats only add their ids, so the text appears once."""
    skip = furniture(blocks)
    numbered_doc = sum(1 for b in blocks if b["label"] in HEADINGS and NUMBERED.match(b["text"].strip())) >= 2
    # Front matter (title, authors) is a multi-page document's first page. A one-page document (a receipt, a letter)
    # has only a first page, and its headings are its sections ("Order summary", "Item details").
    multi_page = bool(blocks) and blocks[-1]["page"] != blocks[0]["page"]
    out: list[dict] = []
    cur: dict | None = None
    path: list[tuple[int, str]] = []
    section = 0  # bumped at each heading: chunks of different sections never merge
    last = ""

    def start(b: dict) -> dict:
        c = {
            "page": b["page"],
            "top": b["box"][1],
            "block_ids": [],
            "head": " > ".join(t for _, t in path),
            "body": [],
            "size": 0,
            "section": section,
        }
        out.append(c)
        return c

    for b in blocks:
        text = b["text"].strip()
        if b["label"] in SKIP or not text or text in skip:
            continue
        if text == last and cur:
            cur["block_ids"].append(b["id"])
            continue
        last = text
        level = (
            heading_level(text, path, multi_page and b["page"] == blocks[0]["page"], numbered_doc)
            if b["label"] in HEADINGS
            else None
        )
        if level is not None:
            path = [p for p in path if p[0] < level] + [(level, text)]
            section += 1
            if cur is None or cur["body"]:
                cur = start(b)
            cur["head"], cur["section"] = " > ".join(t for _, t in path), section
            cur["block_ids"].append(b["id"])
            continue
        if cur is not None and cur["body"] and _ends(cur, text):
            cur = None
        if cur is None:
            cur = start(b)
        cur["body"].append(text)
        cur["size"] += len(text)
        cur["block_ids"].append(b["id"])
    return [_finished(c) for c in _merge_short(out)]


def _ends(cur: dict, text: str) -> bool:
    """Whether the chunk `cur` ends before a paragraph starting with `text`. It goes on while it is shorter than
    MIN_CHARS, or when `text` finishes its sentence (a paragraph split at a page or column break); never past
    MAX_CHARS, or twice that for a split sentence."""
    continues = not SENTENCE_END.search(cur["body"][-1]) and text[:1].islower()
    limit = MAX_CHARS * (2 if continues else 1)
    return not (continues or cur["size"] < MIN_CHARS) or cur["size"] + len(text) > limit


def _merge_short(chunks: list[dict]) -> list[dict]:
    """Chunks with a short one at the end of a section joined to the chunk before it, within MAX_CHARS."""
    merged: list[dict] = []
    for c in chunks:
        prev = merged[-1] if merged else None
        fits = prev and prev["section"] == c["section"] and prev["size"] + c["size"] <= MAX_CHARS
        if fits and c["size"] < MIN_CHARS and c["body"]:
            prev["body"] += c["body"]
            prev["size"] += c["size"]
            prev["block_ids"] += c["block_ids"]
        else:
            merged.append(c)
    return merged


def _finished(c: dict) -> dict:
    """A chunk as stored: its heading path and paragraphs as one text."""
    return {
        "page": c["page"],
        "top": c["top"],
        "block_ids": c["block_ids"],
        "text": "\n".join(filter(None, [c["head"], *c["body"]])),
    }


def split_heading(text: str, first: dict | None) -> tuple[str | None, str]:
    """A chunk's text as (heading path, body). chunk() puts the path on the first line when the section has one; it
    is there if the chunk's first block is a heading, or if the text doesn't start with that block's own text (a long
    section's later chunks repeat the path). `first` is the chunk's first block, None if it's gone."""
    head, _, body = text.partition("\n")
    if first is None or not body:
        return None, text
    if first["label"] in HEADINGS or not text.startswith(first["text"].strip()):
        return head, body
    return None, text
