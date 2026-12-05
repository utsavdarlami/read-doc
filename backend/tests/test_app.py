import io
import os
import sqlite3
from contextlib import closing

import numpy as np
import pypdfium2
import pytest
from conftest import EMBEDDED, InlinePipeline, index_now
from fastapi.testclient import TestClient

from app import main as api
from app import state
from app.access import current_user
from app.core.db import Library
from app.features.accounts.repo import UserRepo
from app.features.documents.repo import BlockRepo, PdfRepo
from app.features.projects.repo import ProjectRepo
from app.features.search import retrieval
from app.features.search.repo import ChunkRepo
from app.features.search.retrieval import passages
from app.pipeline import scheduler


def blank_pdf(pages: int) -> bytes:
    pdf = pypdfium2.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(600, 800)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


@pytest.mark.usefixtures("library")
def test_upload_segments_through_the_queue_with_unique_ids(monkeypatch, worker):
    monkeypatch.setattr(scheduler, "CHUNK", 2)  # 3 pages -> chunks (1,2) and (3,3)

    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "Papers"}).json()
        assert c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", b"nope")}).status_code == 422
        assert c.post("/projects/999/pdfs", files={"file": ("x.pdf", blank_pdf(1))}).status_code == 404

        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        assert pdf["pages"] == 3
        assert state.pipe.scheduler.queue.count == 1  # only the first chunk; the next is queued once it is saved
        worker.drain()
        res = c.get(f"/pdfs/{pdf['id']}/blocks").json()

        assert res["pdf"]["error"] is None and res["pdf"]["done"] == 3 and worker.calls == [(1, 2), (3, 3)]
        ids = [b["id"] for b in res["blocks"]]
        assert ids == [f"{pdf['id']}:{p}:{i}" for p in (1, 2, 3) for i in (0, 1)]  # unique across chunks
        assert [b["page"] for b in c.get(f"/pdfs/{pdf['id']}/blocks?after_page=2").json()["blocks"]] == [3, 3]
        assert [p["name"] for p in c.get(f"/projects/{project['id']}/pdfs").json()] == ["x.pdf"]
        assert c.get(f"/pdfs/{pdf['id']}/file").content.startswith(b"%PDF")


def image(fmt: str, mode="RGB", size=(850, 1100), **save) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new(mode, size, "white" if mode == "RGB" else (0, 0, 0, 0)).save(buf, fmt, **save)
    return buf.getvalue()


@pytest.mark.usefixtures("library")
def test_images_are_stored_as_one_page_pdfs():
    with TestClient(api.app) as c:
        pid = c.post("/projects", json={"name": "Receipts"}).json()["id"]
        for name, data in [("r.png", image("PNG", "RGBA")), ("r.jpg", image("JPEG")), ("r.webp", image("WEBP"))]:
            pdf = c.post(f"/projects/{pid}/pdfs", files={"file": (name, data)}).json()
            assert (pdf["name"], pdf["pages"]) == (name, 1)
            res = c.get(f"/pdfs/{pdf['id']}/file")
            assert res.content.startswith(b"%PDF") and 'filename="r.pdf"' in res.headers["content-disposition"]
            page = pypdfium2.PdfDocument(res.content)[0]
            assert [round(x) for x in page.get_size()] == [612, 792]  # 850px over 8.5in: letter-sized
        assert c.post(f"/projects/{pid}/pdfs", files={"file": ("r.gif", image("GIF"))}).status_code == 422


def wait_finished(c, worker, pdf_id):
    worker.drain()
    return c.get(f"/pdfs/{pdf_id}/blocks").json()


@pytest.mark.usefixtures("library")
def test_retry_resumes_after_failure(monkeypatch, worker):
    monkeypatch.setattr(scheduler, "CHUNK", 2)
    from conftest import fake_blocks

    def convert(pdf_id, start, end):
        if len(worker.calls) == 2:  # second chunk fails once
            raise RuntimeError("model crashed")
        return fake_blocks(pdf_id, start, end)

    worker.convert = convert
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()
        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        res = wait_finished(c, worker, pdf["id"])
        assert res["pdf"]["error"] == "model crashed" and res["pdf"]["done"] == 2 and len(res["blocks"]) == 4

        assert c.post(f"/pdfs/{pdf['id']}/retry").json()["error"] is None
        res = wait_finished(c, worker, pdf["id"])
        assert res["pdf"]["error"] is None and res["pdf"]["done"] == 3 and len(res["blocks"]) == 6
        assert worker.calls == [(1, 2), (3, 3), (3, 3)]  # resumed at the failed chunk, didn't redo pages 1-2
        assert c.post(f"/pdfs/{pdf['id']}/retry").status_code == 409
        assert c.post("/pdfs/999/retry").status_code == 404


@pytest.mark.usefixtures("library")
def test_reparse_replaces_every_page_and_rebuilds_search(monkeypatch, worker):
    monkeypatch.setattr(scheduler, "CHUNK", 2)
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()
        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        assert c.post(f"/pdfs/{pdf['id']}/reparse").status_code == 409  # still being parsed
        assert len(wait_finished(c, worker, pdf["id"])["blocks"]) == 6

        def one_block(pdf_id, start, end):  # the new parser: one block per page, new text
            return [
                {"id": f"{pdf_id}:{p}:0", "page": p, "label": "paragraph", "text": f"new {p}", "box": [0, 0, 1, 1]}
                for p in range(start, end + 1)
            ]

        worker.convert, worker.calls = one_block, []
        res = c.post(f"/pdfs/{pdf['id']}/reparse")
        assert res.status_code == 200 and res.json()["done"] == 0
        assert len(c.get(f"/pdfs/{pdf['id']}/blocks").json()["blocks"]) == 6  # readable until new pages arrive
        res = wait_finished(c, worker, pdf["id"])
        assert res["pdf"]["done"] == 3 and [b["text"] for b in res["blocks"]] == ["new 1", "new 2", "new 3"]
        assert worker.calls == [(1, 2), (3, 3)]  # every chunk again, though they had finished
        with closing(state.library.connect()) as con:
            texts = [r[0] for r in con.execute("SELECT text FROM chunks WHERE pdf_id = ?", (pdf["id"],))]
        assert texts and all("new" in t for t in texts)  # search rebuilt from the new blocks
        assert c.post("/pdfs/999/reparse").status_code == 404


def test_rename_and_delete(library, worker):
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "Old"}).json()
        pid = project["id"]
        assert c.patch(f"/projects/{pid}", json={"name": "  New  "}).json() == {**project, "name": "New"}
        assert c.patch(f"/projects/{pid}", json={"name": " "}).status_code == 422
        assert c.patch("/projects/999", json={"name": "x"}).status_code == 404

        a = c.post(f"/projects/{pid}/pdfs", files={"file": ("a.pdf", blank_pdf(1))}).json()
        b = c.post(f"/projects/{pid}/pdfs", files={"file": ("b.pdf", blank_pdf(1))}).json()
        worker.drain()
        assert c.patch(f"/pdfs/{a['id']}", json={"name": "Paper A"}).json()["name"] == "Paper A"

        assert c.delete(f"/pdfs/{a['id']}").status_code == 204
        assert not library.pdf_path(a["id"]).exists()
        assert c.get(f"/pdfs/{a['id']}/blocks").status_code == 404
        assert [p["id"] for p in c.get(f"/projects/{pid}/pdfs").json()] == [b["id"]]
        assert c.delete(f"/pdfs/{a['id']}").status_code == 404

        assert c.delete(f"/projects/{pid}").status_code == 204
        assert c.get("/projects").json() == []
        assert not library.pdf_path(b["id"]).exists()
        with closing(library.connect()) as con:
            assert con.execute("SELECT COUNT(*) FROM blocks").fetchone()[0] == 0


def test_annotations(library):

    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "Papers"}).json()
        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        url = f"/pdfs/{pdf['id']}/annotations"

        # Spans two pages and two blocks; starts on page 2 at its topmost rect.
        lower = c.post(
            url,
            json={
                "note": "both",
                "quote": "a b",
                "anchors": [
                    {"page": 3, "block_id": "1:3:0", "rects": [[0.1, 0.05, 0.5, 0.07]]},
                    {"page": 2, "block_id": "1:2:4", "rects": [[0.1, 0.9, 0.5, 0.92], [0.1, 0.8, 0.5, 0.82]]},
                ],
            },
        ).json()
        assert (lower["page"], lower["top"], lower["color"], lower["kind"]) == (2, 0.8, "yellow", "highlight")
        upper = c.post(
            url, json={"kind": "underline", "color": "blue", "anchors": [{"page": 1, "rects": [[0, 0.5, 1, 0.6]]}]}
        ).json()
        assert [a["id"] for a in c.get(url).json()] == [upper["id"], lower["id"]]  # reading order

        bad = (
            [{"page": 4, "rects": [[0, 0, 1, 1]]}],
            [{"page": 1, "rects": [[0, 0, 1.5, 1]]}],
            [{"page": 1, "rects": []}],
            [],
        )
        for anchors in bad:
            assert c.post(url, json={"anchors": anchors}).status_code == 422
        assert c.post(url, json={"color": "red", "anchors": [{"page": 1, "rects": [[0, 0, 1, 1]]}]}).status_code == 422

        patched = c.patch(f"/annotations/{upper['id']}", json={"note": "why?", "color": "green"}).json()
        assert (patched["note"], patched["color"], patched["kind"]) == ("why?", "green", "underline")
        assert c.get("/projects").json() == [{**project, "documents": 1, "notes": 2}]  # the home page shows these
        assert c.delete(f"/annotations/{upper['id']}").status_code == 204
        assert c.patch(f"/annotations/{upper['id']}", json={"note": "x"}).status_code == 404

        assert c.delete(f"/pdfs/{pdf['id']}").status_code == 204  # takes its annotations with it
        with closing(library.connect()) as con:
            assert con.execute("SELECT count(*) FROM annotations").fetchone()[0] == 0


def test_created_backfilled_for_old_libraries(tmp_path):
    """A library from before `created` gets the column; old PDFs take their file's time, old projects their first PDF's."""
    (tmp_path / "pdfs").mkdir()
    with closing(sqlite3.connect(tmp_path / "library.db")) as con, con:
        con.executescript("""
            CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);
            CREATE TABLE pdfs (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id),
              name TEXT NOT NULL, pages INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, error TEXT);
            INSERT INTO projects (name) VALUES ('Old'), ('Empty');
            INSERT INTO pdfs (project_id, name, pages) VALUES (1, 'a.pdf', 1), (1, 'b.pdf', 1);""")
    for pdf_id, when in ((1, 1_700_000_000), (2, 1_700_086_400)):  # 2023-11-14 22:13:20 and a day later
        (tmp_path / "pdfs" / f"{pdf_id}.pdf").write_bytes(b"%PDF")
        os.utime(tmp_path / "pdfs" / f"{pdf_id}.pdf", (when, when))
    lib = Library(tmp_path)
    lib.init()
    lib.init()  # a second start changes nothing
    with closing(lib.connect()) as con:
        old, empty = [ProjectRepo(con).get(i) for (i,) in con.execute("SELECT id FROM projects ORDER BY rowid")]
    assert (old["created"], old["active"], old["documents"]) == ("2023-11-14 22:13:20", "2023-11-15 22:13:20", 2)
    assert (empty["created"], empty["active"]) == (None, None)


def test_table_cells_stored_and_added_to_old_libraries(tmp_path):
    """A library from before `cells` gets the column; a table keeps its cells, other blocks have none."""
    (tmp_path / "pdfs").mkdir()
    with closing(sqlite3.connect(tmp_path / "library.db")) as con, con:
        con.execute(
            "CREATE TABLE blocks (id TEXT PRIMARY KEY, pdf_id INTEGER NOT NULL, page INTEGER NOT NULL,"
            " label TEXT NOT NULL, text TEXT NOT NULL, box TEXT NOT NULL)"
        )
        con.execute("INSERT INTO blocks VALUES ('1:1:0', 1, 1, 'table', '', '[0, 0, 1, 1]')")
    lib = Library(tmp_path)
    lib.init()
    lib.init()  # a second start changes nothing
    cells = [{"row": 0, "col": 0, "col_end": 1, "text": "Total", "header": True}]
    with closing(lib.connect()) as con, con:
        repo = BlockRepo(con)
        repo.save(1, [{**block("1:1:1", "table", "| Total |"), "cells": cells}, block("1:1:2", "text", "Hi")])
        old, table, text = repo.list(1)
        by_id = repo.get_many(["1:1:1"])
    assert "cells" not in old and "cells" not in text
    assert table["cells"] == cells and table["text"] == "| Total |"
    assert by_id["1:1:1"]["cells"] == cells


def block(id, label, text, page=1, top=0.1):
    return {"id": id, "page": page, "label": label, "text": text, "box": [0, top, 1, top + 0.05]}


def test_chunk_groups_blocks_under_headings():
    blocks = [
        block("1:1:0", "page_header", "CHI 2019"),
        block("1:1:1", "title", "Vistribute"),
        block("1:1:2", "section_header", "Tom Horak"),  # docling calls author names headings
        block("1:1:3", "text", "Abstract text."),
        block("1:1:4", "picture", ""),
        block("1:1:5", "section_header", "1 Introduction", top=0.5),
        block("1:2:0", "text", "x" * 1500 + ".", page=2),
        block("1:2:1", "text", "y" * 800 + ".", page=2, top=0.6),  # too long together: a new chunk, path repeated
        block("1:2:2", "text", "y" * 800 + ".", page=2, top=0.6),  # the same paragraph's other column: id only
        block("1:3:0", "section_header", "2 Study", page=3),
        block("1:3:1", "section_header", "2.1 Design", page=3),  # no body yet: the same chunk, deeper path
        block("1:3:2", "text", "z" * 1990 + " and the", page=3),
        block("1:3:3", "page_footer", "Manuscript", page=3),
        block("1:3:4", "text", "rest of the sentence.", page=3),  # too long, but mid-sentence: kept together
        block("1:3:5", "section_header", "Case 1: tiles", page=3),  # unnumbered in a numbered paper: text
        block("1:3:6", "text", "Tiles.", page=3),
        block("1:3:7", "section_header", "2.2 Results", page=3),  # replaces 2.1 and its case
        block("1:3:8", "text", "Found.", page=3),
        *[block(f"1:{p}:9", "footnote", "Submitted to ACM", page=p) for p in (1, 2, 3)],  # furniture: dropped
    ]
    chunks = retrieval.chunk(blocks)
    assert [c["block_ids"] for c in chunks] == [
        ["1:1:1", "1:1:2", "1:1:3"],
        ["1:1:5", "1:2:0"],
        ["1:2:1", "1:2:2"],
        ["1:3:0", "1:3:1", "1:3:2", "1:3:4"],
        ["1:3:5", "1:3:6"],
        ["1:3:7", "1:3:8"],
    ]
    assert chunks[0]["text"] == "Vistribute\nTom Horak\nAbstract text."
    assert (chunks[1]["page"], chunks[1]["top"]) == (1, 0.5)
    assert chunks[2]["text"] == "1 Introduction\n" + "y" * 800 + "." and chunks[2]["page"] == 2
    assert chunks[3]["text"].startswith("2 Study > 2.1 Design\nzzz") and chunks[3]["text"].endswith("the sentence.")
    assert chunks[4]["text"] == "2 Study > 2.1 Design\nCase 1: tiles\nTiles."  # too long for chunk 3
    assert chunks[5]["text"] == "2 Study > 2.2 Results\nFound."

    # Paragraphs: each big enough block is its own chunk under the section path; small pieces join until MIN_CHARS,
    # and a small piece left at the end of a section joins the chunk before it.
    para = lambda c: c * 300 + "."
    paras = retrieval.chunk(
        [
            block("3:1:0", "section_header", "Methods"),
            block("3:1:1", "text", para("a")),
            block("3:1:2", "text", para("b")),
            block("3:1:3", "list_item", "first item"),
            block("3:1:4", "list_item", "second item"),
            block("3:1:5", "text", para("c")),
            block("3:1:6", "caption", "Fig. 1. A figure."),
            block("3:1:7", "section_header", "Results"),
            block("3:1:8", "text", "Short."),
        ]
    )
    assert [c["block_ids"] for c in paras] == [
        ["3:1:0", "3:1:1"],
        ["3:1:2"],
        ["3:1:3", "3:1:4", "3:1:5", "3:1:6"],
        ["3:1:7", "3:1:8"],
    ]
    assert paras[1]["text"] == "Methods\n" + para("b")  # every paragraph carries its section path
    assert paras[2]["text"] == "Methods\nfirst item\nsecond item\n" + para("c") + "\nFig. 1. A figure."
    assert paras[3]["text"] == "Results\nShort."  # never joined across a heading

    # A one-page document has no front matter: its headings are its sections, so a receipt isn't one big chunk.
    receipt = retrieval.chunk(
        [
            block("2:1:0", "text", "We do not include paper receipts."),
            block("2:1:1", "section_header", "Order summary"),
            block("2:1:2", "text", "Order total: $14.71"),
            block("2:1:3", "section_header", "Item details (1)"),
            block("2:1:4", "text", "2 Tier Dish Drying Rack $10.85"),
        ]
    )
    assert [c["text"] for c in receipt] == [
        "We do not include paper receipts.",
        "Order summary\nOrder total: $14.71",
        "Item details (1)\n2 Tier Dish Drying Rack $10.85",
    ]

    # For display, each chunk's heading path is split from its body, by looking at its first block.
    first = {b["id"]: b for b in blocks}
    split = [retrieval.split_heading(c["text"], first[c["block_ids"][0]]) for c in chunks]
    assert split[0] == ("Vistribute", "Tom Horak\nAbstract text.")  # the title starts the chunk
    assert split[2] == ("1 Introduction", "y" * 800 + ".")  # a later chunk of a section repeats its path
    assert split[3][0] == "2 Study > 2.1 Design" and split[3][1].startswith("zzz")
    assert retrieval.split_heading("Plain text.\nMore.", block("1:1:0", "text", "Plain text.")) == (
        None,
        "Plain text.\nMore.",
    )
    assert retrieval.split_heading("Gone.\nMore.", None) == (None, "Gone.\nMore.")


def owner_id(con) -> str:
    """The id of the user the `library` fixture makes."""
    return con.execute("SELECT id FROM users WHERE name = 'tester'").fetchone()[0]


def seed(library, project_name, pdf_name, blocks):
    """A fully segmented PDF with the given blocks, indexed. Returns (project id, pdf id)."""
    from app.features.documents.repo import BlockRepo
    from app.features.projects.repo import ProjectRepo

    with closing(library.connect()) as con, con:
        user_id = owner_id(con)
        project = next((p for p in ProjectRepo(con).list(user_id) if p["name"] == project_name), None) or ProjectRepo(
            con
        ).create(user_id, project_name)
        pdf = PdfRepo(con).create(project["id"], pdf_name, 2)
        PdfRepo(con).set_done(pdf["id"], 2)
        BlockRepo(con).save(pdf["id"], [{**b, "id": b["id"].replace("P", str(pdf["id"]))} for b in blocks])
    index_now(library, pdf["id"])
    return project["id"], pdf["id"]


def test_keywords_drop_stopwords_unless_nothing_is_left():
    assert retrieval.keywords("How do people arrange documents in space?") == [
        "people",
        "arrange",
        "documents",
        "space",
    ]
    assert retrieval.keywords("the who") == ["the", "who"]


def test_keyword_matches_need_a_median_cosine(library):
    """A keyword hit counts only if the meaning ranking finds it at least averagely similar."""
    unit = lambda *xs: (np.eye(retrieval.DIM)[list(xs)].sum(axis=0) / np.sqrt(len(xs))).astype(np.float32)
    with closing(library.connect()) as con, con:
        project = ProjectRepo(con).create(owner_id(con), "P")
        pdf = PdfRepo(con).create(project["id"], "a.pdf", 1)
        ChunkRepo(con).replace(
            pdf["id"],
            retrieval.INDEX,
            [
                {
                    "page": 1,
                    "top": 0,
                    "block_ids": [f"{pdf['id']}:1:{i}"],
                    "text": text,
                    "hash": str(i),
                    "vec": vec.tobytes(),
                }
                for i, (text, vec) in enumerate(
                    [("alpha", unit(0)), ("beta tablets", unit(1)), ("gamma tablets", unit(0, 1))]
                )
            ],
        )
        res = {r["text"]: r for r in retrieval.search(con, project["id"], "tablets", unit(0))}
    # cosines 1, 0, 0.71: median 0.71. "beta tablets" matches the word but sits below it, so only its meaning rank
    # (3rd) counts; "gamma tablets" keeps its keyword rank too.
    assert res["beta tablets"]["similarity"] == 0 and res["beta tablets"]["score"] == round(1 / 63, 5)
    assert res["gamma tablets"]["score"] > res["alpha"]["score"]
    assert res["alpha"]["similarity"] == 1


def test_search_ranks_by_meaning_and_keyword_and_cites_blocks(library):
    p, a = seed(
        library,
        "Vis",
        "Vistribute.pdf",
        [
            block("P:1:0", "section_header", "Heuristics"),
            block("P:1:1", "text", "Views are distributed across devices by heuristics H1 to H6."),
            block("P:2:0", "section_header", "Study", page=2),
            block("P:2:1", "text", "Participants created layouts in a user study.", page=2),
        ],
    )
    _, b = seed(library, "Vis", "Other.pdf", [block("P:1:0", "text", "Participants rated tablets.")])
    seed(library, "Elsewhere", "Hidden.pdf", [block("P:1:0", "text", "Participants elsewhere.")])

    with TestClient(api.app) as c:
        res = c.get(f"/projects/{p}/search", params={"q": "participants study"}).json()
        assert res["unindexed"] == [] and res["semantic"]
        top = res["results"][0]
        assert (top["pdf_id"], top["pdf_name"], top["page"]) == (a, "Vistribute.pdf", 2)
        assert top["block_ids"] == [f"{a}:2:0", f"{a}:2:1"] and 0 < top["similarity"] <= 1
        assert (top["heading"], top["body"]) == ("Study", "Participants created layouts in a user study.")
        assert next(r for r in res["results"] if r["pdf_id"] == b)["heading"] is None
        assert {r["pdf_id"] for r in res["results"]} == {a, b}  # never the other project's PDF

        only = c.get(f"/projects/{p}/search", params={"q": "participants", "pdf_id": b}).json()["results"]
        assert [r["pdf_id"] for r in only] == [b]
        # Quotes, operators and stray punctuation are words, not FTS5 syntax.
        assert c.get(f"/projects/{p}/search", params={"q": 'H1 "AND" (NEAR* -'}).status_code == 200
        assert c.get(f"/projects/{p}/search", params={"q": ""}).status_code == 422
        assert c.get("/projects/999/search", params={"q": "x"}).status_code == 404
        # POST takes the same fields in the body (the question stays out of the access log).
        posted = c.post(f"/projects/{p}/search", json={"q": "participants", "pdf_id": b}).json()["results"]
        assert posted == only
        assert c.post(f"/projects/{p}/search", json={"q": ""}).status_code == 422
        assert c.post(f"/projects/{p}/search", json={"q": "x", "limit": 0}).status_code == 422

        # Indexing again embeds only text that changed; deleting a PDF drops its chunks.
        with closing(library.connect()) as con:
            assert retrieval.index(con, a) == []  # nothing left to embed
        assert c.delete(f"/pdfs/{b}").status_code == 204
        assert {
            r["pdf_id"] for r in c.get(f"/projects/{p}/search", params={"q": "participants"}).json()["results"]
        } == {a}
        with closing(library.connect()) as con:
            assert con.execute("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'tablets'").fetchone()[0] == 0


def test_search_reranks_its_best_candidates(library, monkeypatch):
    p, a = seed(library, "Vis", "A.pdf", [block("P:1:0", "text", "Participants arranged layouts on tablets.")])
    _, b = seed(library, "Vis", "B.pdf", [block("P:1:0", "text", "Participants arranged layouts.")])
    with TestClient(api.app) as c:
        plain = c.get(f"/projects/{p}/search", params={"q": "participants arranged layouts"}).json()
        assert plain["reranked"] is False and all(r["relevance"] is None for r in plain["results"])

        # The reranker prefers the passage about tablets, whatever the fused order was.
        monkeypatch.setattr(
            InlinePipeline,
            "rerank",
            lambda self, q, passages: np.array([0.9 if "tablets" in t else 0.2 for t in passages], np.float32),
        )
        res = c.get(f"/projects/{p}/search", params={"q": "participants arranged layouts", "limit": 1}).json()
        assert res["reranked"] is True
        assert [(r["pdf_id"], r["relevance"]) for r in res["results"]] == [(a, pytest.approx(0.9))]

        # Below MIN_RELEVANCE (0.5 by default, env) a result isn't returned at all, only counted.
        res = c.get(f"/projects/{p}/search", params={"q": "participants arranged layouts"}).json()
        assert [r["pdf_id"] for r in res["results"]] == [a] and (res["weak"], res["min_relevance"]) == (1, 0.5)
        monkeypatch.setattr(passages, "MIN_RELEVANCE", 0.1)
        res = c.get(f"/projects/{p}/search", params={"q": "participants arranged layouts"}).json()
        assert [r["pdf_id"] for r in res["results"]] == [a, b] and res["weak"] == 0
        # A single hit is judged too.
        only_b = c.get(f"/projects/{p}/search", params={"q": "participants arranged layouts", "pdf_id": b}).json()
        assert only_b["reranked"] and only_b["results"][0]["relevance"] == pytest.approx(0.2)

        off = c.get(f"/projects/{p}/search", params={"q": "participants arranged layouts", "rerank": False}).json()
        assert off["reranked"] is False and [r["pdf_id"] for r in off["results"]] == [
            r["pdf_id"] for r in plain["results"]
        ]


def test_search_points_at_the_line_that_answers(library, monkeypatch):
    """A receipt without headings is one passage; its result names the line asked about, and where it is."""
    cell = lambda row, col, text, x: {
        **{"row": row, "col": col, "col_end": col + 1, "text": text, "header": False},
        "box": [x, 0.3 + row / 10, x + 0.2, 0.35 + row / 10],
    }
    table = block("P:1:1", "table", "| BREAD | $3.84 |\n| CABLE | $14.99 |", top=0.3) | {
        "cells": [
            cell(0, 0, "BREAD", 0.1),
            cell(0, 1, "$3.84", 0.7),
            cell(1, 0, "CABLE", 0.1),
            cell(1, 1, "$14.99", 0.7),
        ]
    }
    small = lambda i, text, x, y: block(f"P:1:{i}", "text", text) | {"box": [x, y, x + 0.2, y + 0.02]}
    p, a = seed(
        library,
        "Bills",
        "receipt.png",
        [block("P:1:0", "text", "EXAMPLE STORE"), table, small(2, "ACCOUNT", 0.1, 0.8), small(3, "1234", 0.7, 0.8)],
    )
    asked = []

    def rerank(self, q, passages):
        asked.append(passages)
        return np.array([0.6 if "\n" in t else 0.9 if q.upper() in t else 0.8 for t in passages], np.float32)

    monkeypatch.setattr(InlinePipeline, "rerank", rerank)
    with TestClient(api.app) as c:
        find = lambda q, **kw: c.get(f"/projects/{p}/search", params={"q": q, **kw}).json()["results"][0]["line"]
        bread = find("bread")
        assert asked[-1] == ["BREAD  $3.84", "CABLE  $14.99", "ACCOUNT  1234"]  # not the store: it has no value
        assert (bread["text"], bread["block_ids"], bread["page"]) == ("BREAD  $3.84", [f"{a}:1:1"], 1)
        assert bread["box"] == pytest.approx([0.1, 0.3, 0.9, 0.35]) and bread["relevance"] == pytest.approx(0.9)
        account = find("account")  # a label and its value are two blocks
        assert (account["text"], account["block_ids"]) == ("ACCOUNT  1234", [f"{a}:1:2", f"{a}:1:3"])
        assert find("store") is None  # no line is a clear answer: the passage is
        assert find("bread", rerank=False) is None
        kept = c.post(f"/projects/{p}/asks", json={"q": "bread"}).json()["result"]["results"][0]
        assert kept["line"] == bread


def test_asks_are_saved_in_chats_with_what_search_found(library, monkeypatch):
    p, a = seed(
        library,
        "Vis",
        "A.pdf",
        [
            block("P:1:0", "section_header", "Study"),
            block("P:1:1", "text", "Participants arranged layouts on tablets."),
        ],
    )
    _, b = seed(library, "Vis", "B.pdf", [block("P:1:0", "text", "Participants rated phones.")])
    other, elsewhere = seed(library, "Elsewhere", "C.pdf", [block("P:1:0", "text", "Participants elsewhere.")])
    with TestClient(api.app) as c:
        assert c.get(f"/projects/{p}/sessions").json() == []
        # A question without a chat starts one, titled after it.
        first = c.post(f"/projects/{p}/asks", json={"q": " participants   tablets "}).json()
        assert (first["q"], first["pdf_id"], first["pdf_name"]) == ("participants   tablets", None, None)
        assert len(first["id"]) == 36 and first["created"] == first["searched"]
        found = next(r for r in first["result"]["results"] if r["pdf_id"] == a)
        assert (found["heading"], found["body"], found["gone"]) == (
            "Study",
            "Participants arranged layouts on tablets.",
            False,
        )
        assert "text" not in found and "id" not in found  # stored once, as heading and body
        chat = first["session_id"]
        [listed] = c.get(f"/projects/{p}/sessions").json()
        assert (listed["id"], listed["title"], listed["asks"]) == (chat, "participants tablets", 1)

        only_b = c.post(f"/projects/{p}/asks", json={"q": "participants", "pdf_id": b, "session_id": chat}).json()
        assert only_b["session_id"] == chat and only_b["pdf_name"] == "B.pdf"
        assert {r["pdf_id"] for r in only_b["result"]["results"]} == {b}
        assert [x["id"] for x in c.get(f"/sessions/{chat}/asks").json()] == [first["id"], only_b["id"]]
        second = c.post(f"/projects/{p}/asks", json={"q": "phones " * 30}).json()["session_id"]
        chats = c.get(f"/projects/{p}/sessions").json()
        assert [(x["id"], x["asks"]) for x in chats] == [(second, 1), (chat, 2)]  # most recently active first
        assert chats[0]["title"].endswith("phones…") and len(chats[0]["title"]) <= 81

        # Refused: another project's document or chat, a blank question, a missing project.
        assert c.post(f"/projects/{p}/asks", json={"q": "x", "pdf_id": elsewhere}).status_code == 404
        assert c.post(f"/projects/{other}/asks", json={"q": "x", "session_id": chat}).status_code == 404
        assert c.post(f"/projects/{p}/asks", json={"q": "x", "session_id": "nope"}).status_code == 404
        assert c.post(f"/projects/{p}/asks", json={"q": "  "}).status_code == 422
        assert c.post("/projects/999/asks", json={"q": "x"}).status_code == 404
        assert c.get(f"/projects/{other}/sessions").json() == [] and c.get("/sessions/nope/asks").status_code == 404

        # Searching again keeps the question in its place, replaces its passages and makes its chat the latest.
        monkeypatch.setattr(InlinePipeline, "rerank", lambda self, q, passages: np.full(len(passages), 0.9, np.float32))
        with closing(library.connect()) as con, con:  # so the chat order can't come from equal timestamps
            con.execute("UPDATE sessions SET active = '2000-01-01 00:00:00'")
        again = c.post(f"/asks/{first['id']}/rerun").json()
        assert again["id"] == first["id"] and again["result"]["reranked"] and len(again["result"]["results"]) == 2
        assert [x["id"] for x in c.get(f"/sessions/{chat}/asks").json()] == [first["id"], only_b["id"]]
        assert c.get(f"/projects/{p}/sessions").json()[0]["id"] == chat
        assert c.post("/asks/nope/rerun").status_code == 404

        # Renaming a chat; a blank title is refused.
        assert c.patch(f"/sessions/{chat}", json={"title": "  Tablets \n study "}).json()["title"] == "Tablets study"
        assert c.patch(f"/sessions/{chat}", json={"title": " "}).status_code == 422

        # Passages show their document's current name. Deleting a document drops the questions asked of it alone
        # (and a chat left empty) and marks its passages in the others as gone.
        assert c.patch(f"/pdfs/{a}", json={"name": "Renamed.pdf"}).status_code == 200
        assert c.delete(f"/pdfs/{b}").status_code == 204
        [kept] = c.get(f"/sessions/{chat}/asks").json()
        assert kept["id"] == first["id"]
        assert {(r["pdf_id"], r["pdf_name"], r["gone"]) for r in kept["result"]["results"]} == {
            (a, "Renamed.pdf", False),
            (b, "B.pdf", True),
        }
        assert [x["id"] for x in c.get(f"/projects/{p}/sessions").json()] == [chat, second]

        assert c.delete(f"/sessions/{second}").status_code == 204 and c.delete(f"/sessions/{second}").status_code == 404
        assert [x["id"] for x in c.get(f"/projects/{p}/sessions").json()] == [chat]
        assert c.post(f"/projects/{other}/asks", json={"q": "participants"}).status_code == 200
        assert c.delete(f"/projects/{other}").status_code == 204  # takes its chats with it
        with closing(library.connect()) as con:
            assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1
            assert con.execute("SELECT count(*) FROM asks").fetchone()[0] == 1


def test_questions_from_before_chats_get_one_per_project(tmp_path):
    """Libraries from before chats existed: each project's questions go in one chat named after its first."""
    with closing(sqlite3.connect(tmp_path / "library.db")) as con, con:
        con.executescript("""
            CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created TEXT);
            CREATE TABLE pdfs (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id),
              name TEXT NOT NULL, pages INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, error TEXT, created TEXT);
            CREATE TABLE asks (id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
              pdf_id INTEGER REFERENCES pdfs(id), q TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL, searched TEXT NOT NULL);
            INSERT INTO projects (name) VALUES ('A'), ('B');
            INSERT INTO asks VALUES ('a2', 1, NULL, 'second', '{}', '2026-11-25 10:00:00', '2026-11-25 12:00:00'),
                                    ('a1', 1, NULL, 'first', '{}', '2026-11-25 09:00:00', '2026-11-25 09:00:00');
        """)
    lib = Library(tmp_path)
    lib.init()
    lib.init()  # twice: nothing more to do
    with closing(lib.connect()) as con:
        [s] = [dict(r) for r in con.execute("SELECT * FROM sessions")]
        project = con.execute("SELECT name FROM projects WHERE id = ?", (s["project_id"],)).fetchone()[0]
        assert (project, s["title"], s["created"], s["active"]) == (
            "A",
            "first",
            "2026-11-25 09:00:00",
            "2026-11-25 12:00:00",
        )
        assert {r[0] for r in con.execute("SELECT session_id FROM asks")} == {s["id"]}


def test_startup_indexes_segmented_pdfs_without_chunks(library, worker):
    p, a = seed(library, "Vis", "A.pdf", [block("P:1:0", "text", "Old paper text.")])
    with closing(library.connect()) as con, con:
        con.execute("UPDATE chunks SET model = 'old-model'")  # as if indexed with a previous model
        assert ChunkRepo(con).unindexed(retrieval.INDEX) == [a]
    EMBEDDED.clear()
    with TestClient(api.app) as c:
        assert c.get(f"/projects/{p}/search", params={"q": "old"}).json()["unindexed"] == [a]
        worker.drain()  # the startup reconcile queued it for the worker
        assert c.get(f"/projects/{p}/search", params={"q": "old"}).json()["unindexed"] == []
        assert EMBEDDED == ["title: A | text: Old paper text."]
        assert c.get(f"/projects/{p}/search", params={"q": "old"}).json()["results"][0]["pdf_id"] == a


def test_old_libraries_get_random_ids_everywhere_they_are_kept(tmp_path, monkeypatch, worker):
    """A library from before random ids: projects, documents and annotations get random ones, and every block id that
    began with a document's number begins with its new id instead, in blocks, notes' anchors, search chunks, saved Ask
    results and extracted values (but not in a value's text). Files are renamed, the old database is kept as a
    backup, and the first admin then owns the old projects. Older libraries without AUTOINCREMENT go through too."""
    import json

    old = sqlite3.connect(tmp_path / "library.db")
    old.executescript("""
        CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE pdfs (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
          pages INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, error TEXT);
        CREATE TABLE blocks (id TEXT PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id), page INTEGER NOT NULL,
          label TEXT NOT NULL, text TEXT NOT NULL, box TEXT NOT NULL);
        INSERT INTO projects VALUES (1, 'P'), (2, 'Q');
        INSERT INTO pdfs VALUES (1, 1, 'a.pdf', 1, 1, NULL), (2, 1, 'b.pdf', 1, 1, NULL);
        INSERT INTO blocks VALUES ('1:1:0', 1, 1, 'text', 'A', '[0,0,1,1]'), ('2:1:0', 2, 1, 'text', 'B', '[0,0,1,1]');
        CREATE TABLE annotations (id INTEGER PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id), kind TEXT NOT NULL,
          color TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', quote TEXT NOT NULL DEFAULT '', anchors TEXT NOT NULL,
          page INTEGER NOT NULL, top REAL NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO annotations (id, pdf_id, kind, color, note, anchors, page, top) VALUES
          (1, 2, 'highlight', 'yellow', 'kept', '[{"page": 1, "block_id": "2:1:0", "rects": [[0, 0, 1, 1]]}]', 1, 0);
    """)
    old.commit()
    old.close()
    (tmp_path / "pdfs").mkdir()
    for n in (1, 2):
        (tmp_path / "pdfs" / f"{n}.pdf").write_bytes(blank_pdf(1))
    lib = Library(tmp_path)
    lib.init()  # the oldest kind: no AUTOINCREMENT, no chats, no search; checked through the API below

    # One from just before random ids, with every table that holds an id.
    full = tmp_path / "full"
    (full / "pdfs").mkdir(parents=True)
    (full / "pdfs" / "7.pdf").write_bytes(blank_pdf(1))
    con = sqlite3.connect(full / "library.db")
    con.executescript(OLD_SCHEMA)
    result = {
        "results": [
            {"pdf_id": 7, "block_ids": ["7:1:0"], "pdf_name": "a.pdf"},
            {"pdf_id": 9, "block_ids": ["9:1:0"], "pdf_name": "gone.pdf"},  # deleted since
        ],
        "unindexed": [7],
    }
    extracted = {"time": {"text": "10:30:00", "source": [{"block": "7:1:0", "cell": None}]}}
    con.executescript(f"""
        INSERT INTO projects VALUES (3, 'P', '2026-01-01 00:00:00');
        INSERT INTO pdfs VALUES (7, 3, 'a.pdf', 1, 1, NULL, '2026-01-01 00:00:00');
        INSERT INTO blocks VALUES ('7:1:0', 7, 1, 'text', 'At 10:30:00', '[0,0,1,1]', NULL, NULL);
        INSERT INTO chunks (pdf_id, page, top, block_ids, text, hash, model, vec)
          VALUES (7, 1, 0, '["7:1:0"]', 'At 10:30:00', 'h', 'm', x'00');
        INSERT INTO sessions VALUES ('s', 3, 'q', '2026-01-01', '2026-01-01');
        INSERT INTO asks VALUES ('a', 3, 's', 7, 'q', '{json.dumps(result)}', '2026-01-01', '2026-01-01');
        INSERT INTO schemas VALUES ('k', 3, 'S', '{{"type": "object", "properties": {{}}}}', '2026-01-01', '2026-01-01');
        INSERT INTO extractions VALUES ('e', 7, 'k', 1, 'h', 'done', '{json.dumps(extracted)}', NULL, NULL, NULL,
          '{json.dumps({"time": extracted["time"]})}', '2026-01-01', NULL);
    """)
    con.commit()
    con.close()
    Library(full).init()

    with closing(Library(full).connect()) as con:
        [project] = [r[0] for r in con.execute("SELECT id FROM projects")]
        [pdf] = [r[0] for r in con.execute("SELECT id FROM pdfs")]
        assert len(pdf) == 10 and not pdf.isdigit() and (full / "pdfs" / f"{pdf}.pdf").exists()
        assert not (full / "pdfs" / "7.pdf").exists() and list(full.glob("library.before-random-ids-*.db"))
        assert tuple(con.execute("SELECT id, pdf_id FROM blocks").fetchone()) == (f"{pdf}:1:0", pdf)
        assert json.loads(con.execute("SELECT block_ids FROM chunks").fetchone()[0]) == [f"{pdf}:1:0"]
        assert con.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH '10'").fetchone() is not None
        assert con.execute("SELECT project_id FROM sessions").fetchone()[0] == project
        ask = con.execute("SELECT project_id, pdf_id, result FROM asks").fetchone()
        saved = json.loads(ask[2])
        assert (ask[0], ask[1]) == (project, pdf) and saved["unindexed"] == [pdf]
        assert [(r["pdf_id"], r["block_ids"]) for r in saved["results"]] == [(pdf, [f"{pdf}:1:0"]), ("9", ["9:1:0"])]
        assert con.execute("SELECT project_id FROM schemas").fetchone()[0] == project
        e = con.execute("SELECT pdf_id, result, edits FROM extractions").fetchone()
        assert e[0] == pdf
        for value in (json.loads(e[1])["time"], json.loads(e[2])["time"]):
            assert value == {"text": "10:30:00", "source": [{"block": f"{pdf}:1:0", "cell": None}]}

    # The first library, through the API, once its admin exists.
    monkeypatch.setattr(state, "library", lib)
    with closing(lib.connect()) as con, con:
        admin = UserRepo(con).create("admin", "admin@example.com", "x", admin=True)
    api.app.dependency_overrides[current_user] = lambda: admin | {"token_id": None}
    try:
        with TestClient(api.app) as c:
            p, q = c.get("/projects").json()
            assert (p["name"], q["name"]) == ("P", "Q") and p["id"] != q["id"] and not p["id"].isdigit()
            a, b = c.get(f"/projects/{p['id']}/pdfs").json()
            assert c.get(f"/pdfs/{b['id']}/blocks").json()["blocks"][0]["id"] == f"{b['id']}:1:0"
            [note] = c.get(f"/pdfs/{b['id']}/annotations").json()
            assert note["note"] == "kept" and note["anchors"][0]["block_id"] == f"{b['id']}:1:0"
            assert c.get(f"/pdfs/{a['id']}/file").content.startswith(b"%PDF")
            assert c.get("/projects/1/pdfs").status_code == 404  # old numbers lead nowhere
            new = c.post(f"/projects/{p['id']}/pdfs", files={"file": ("c.pdf", blank_pdf(1))}).json()
            assert len(new["id"]) == 10 and new["id"] not in (a["id"], b["id"])
    finally:
        api.app.dependency_overrides.pop(current_user, None)


# A library as the version before random ids made it, with every table that holds an id.
OLD_SCHEMA = """
CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created TEXT);
CREATE TABLE pdfs (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL, pages INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, error TEXT, created TEXT);
CREATE TABLE blocks (id TEXT PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id), page INTEGER NOT NULL,
  label TEXT NOT NULL, text TEXT NOT NULL, box TEXT NOT NULL, cells TEXT, lines TEXT);
CREATE TABLE annotations (id INTEGER PRIMARY KEY AUTOINCREMENT, pdf_id INTEGER NOT NULL REFERENCES pdfs(id),
  kind TEXT NOT NULL, color TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', quote TEXT NOT NULL DEFAULT '',
  anchors TEXT NOT NULL, page INTEGER NOT NULL, top REAL NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE chunks (id INTEGER PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id), page INTEGER NOT NULL,
  top REAL NOT NULL, block_ids TEXT NOT NULL, text TEXT NOT NULL, hash TEXT NOT NULL, model TEXT NOT NULL,
  vec BLOB NOT NULL);
CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='chunks', content_rowid='id', tokenize='porter unicode61');
CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TABLE sessions (id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), title TEXT NOT NULL,
  created TEXT NOT NULL, active TEXT NOT NULL);
CREATE TABLE asks (id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
  session_id TEXT REFERENCES sessions(id), pdf_id INTEGER REFERENCES pdfs(id), q TEXT NOT NULL, result TEXT NOT NULL,
  created TEXT NOT NULL, searched TEXT NOT NULL);
CREATE TABLE schemas (id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
  json TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE extractions (id TEXT PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id),
  schema_id TEXT NOT NULL REFERENCES schemas(id), run INTEGER NOT NULL, schema_hash TEXT NOT NULL,
  status TEXT NOT NULL, result TEXT, stats TEXT, model TEXT, error TEXT, edits TEXT NOT NULL, created TEXT NOT NULL,
  finished TEXT, UNIQUE (pdf_id, schema_id));
"""


@pytest.mark.usefixtures("library")
def test_crash_returns_readable_500_with_cors(monkeypatch):
    def boom(*_):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(ProjectRepo, "list", boom)
    with TestClient(api.app, raise_server_exceptions=False) as c:
        res = c.get("/projects", headers={"Origin": "http://localhost:5173"})
        detail = res.json()["detail"]
        assert res.status_code == 500 and "(ref " in detail and "disk on fire" not in detail  # that's for the log
        assert res.headers["access-control-allow-origin"] == "http://localhost:5173"
