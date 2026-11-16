import io
import os
import sqlite3
from contextlib import closing
import time
import zlib
from types import SimpleNamespace

import numpy as np
import pypdfium2
import pytest
from docling_core.types.doc import BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument, ProvenanceItem, Size
from fastapi.testclient import TestClient

import app as api
import retrieval
import segmenter
from db import ChunkRepo, Library, ProjectRepo


EMBEDDED: list[str] = []


@pytest.fixture(autouse=True)
def fake_embedder(monkeypatch):
    """Hashed bag of words instead of the real model: texts sharing words point the same way."""
    def embed(texts, query=False):
        EMBEDDED.extend([] if query else texts)
        out = np.zeros((len(texts), retrieval.DIM), dtype=np.float32)
        for row, text in zip(out, texts):
            for w in text.lower().split():
                row[zlib.crc32(w.encode()) % retrieval.DIM] += 1  # stable, unlike hash(), so runs agree
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)
    EMBEDDED.clear()
    monkeypatch.setattr(retrieval, "embed", embed)


def fake_doc(pages: range) -> DoclingDocument:
    """Two blocks per page: a title (bottom-left origin) and a paragraph."""
    doc = DoclingDocument(name="t")
    for p in pages:
        doc.add_page(page_no=p, size=Size(width=600, height=800))
        bbox = BoundingBox(l=60, t=760, r=300, b=720, coord_origin=CoordOrigin.BOTTOMLEFT)
        doc.add_text(label=DocItemLabel.TITLE, text=f"T{p}", prov=ProvenanceItem(page_no=p, bbox=bbox, charspan=(0, 2)))
        bbox = BoundingBox(l=0, t=100, r=600, b=200, coord_origin=CoordOrigin.TOPLEFT)
        doc.add_text(label=DocItemLabel.TEXT, text=f"P{p}", prov=ProvenanceItem(page_no=p, bbox=bbox, charspan=(0, 2)))
    doc.add_text(label=DocItemLabel.TEXT, text="no prov")  # skipped: nothing to draw
    return doc


def blank_pdf(pages: int) -> bytes:
    pdf = pypdfium2.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(600, 800)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_to_blocks_ids_and_boxes():
    blocks = segmenter.to_blocks(fake_doc(range(3, 5)), pdf_id=7)
    assert [b["id"] for b in blocks] == ["7:3:0", "7:3:1", "7:4:0", "7:4:1"]
    assert blocks[0]["box"] == [0.1, 0.05, 0.5, 0.1] and blocks[0]["label"] == "title"


def test_upload_segments_in_background_with_unique_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "library", Library(tmp_path))
    monkeypatch.setattr(segmenter, "CHUNK", 2)  # 3 pages -> chunks (1,2) and (3,3)
    fake = SimpleNamespace(convert=lambda path, page_range: SimpleNamespace(document=fake_doc(range(page_range[0], page_range[1] + 1))))
    monkeypatch.setattr(segmenter, "converter", lambda: fake)

    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "Papers"}).json()
        assert c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", b"nope")}).status_code == 422
        assert c.post("/projects/999/pdfs", files={"file": ("x.pdf", blank_pdf(1))}).status_code == 404

        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        assert pdf["pages"] == 3
        res = {}
        for _ in range(100):
            res = c.get(f"/pdfs/{pdf['id']}/blocks").json()
            if res["pdf"]["done"] == 3:
                break
            time.sleep(0.05)

        assert res["pdf"]["error"] is None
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


def test_images_are_stored_as_one_page_pdfs(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "library", Library(tmp_path))
    monkeypatch.setattr(segmenter, "start", lambda *a: None)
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


def wait_finished(c, pdf_id):
    for _ in range(100):
        res = c.get(f"/pdfs/{pdf_id}/blocks").json()
        if res["pdf"]["done"] == res["pdf"]["pages"] or res["pdf"]["error"]:
            return res
        time.sleep(0.05)
    raise AssertionError("segmentation did not finish")


def test_retry_resumes_after_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "library", Library(tmp_path))
    monkeypatch.setattr(segmenter, "CHUNK", 2)
    calls = []

    def convert(path, page_range):
        calls.append(page_range)
        if len(calls) == 2:  # second chunk fails once
            raise RuntimeError("model crashed")
        return SimpleNamespace(document=fake_doc(range(page_range[0], page_range[1] + 1)))

    monkeypatch.setattr(segmenter, "converter", lambda: SimpleNamespace(convert=convert))
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()
        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        res = wait_finished(c, pdf["id"])
        assert res["pdf"]["error"] == "model crashed" and res["pdf"]["done"] == 2 and len(res["blocks"]) == 4

        assert c.post(f"/pdfs/{pdf['id']}/retry").json()["error"] is None
        res = wait_finished(c, pdf["id"])
        assert res["pdf"]["error"] is None and res["pdf"]["done"] == 3 and len(res["blocks"]) == 6
        assert calls == [(1, 2), (3, 3), (3, 3)]  # resumed at the failed chunk, didn't redo pages 1-2
        assert c.post(f"/pdfs/{pdf['id']}/retry").status_code == 409
        assert c.post("/pdfs/999/retry").status_code == 404


def test_rename_and_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "library", Library(tmp_path))
    fake = SimpleNamespace(convert=lambda path, page_range: SimpleNamespace(document=fake_doc(range(page_range[0], page_range[1] + 1))))
    monkeypatch.setattr(segmenter, "converter", lambda: fake)
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "Old"}).json()
        pid = project["id"]
        assert c.patch(f"/projects/{pid}", json={"name": "  New  "}).json() == {**project, "name": "New"}
        assert c.patch(f"/projects/{pid}", json={"name": " "}).status_code == 422
        assert c.patch("/projects/999", json={"name": "x"}).status_code == 404

        a = c.post(f"/projects/{pid}/pdfs", files={"file": ("a.pdf", blank_pdf(1))}).json()
        b = c.post(f"/projects/{pid}/pdfs", files={"file": ("b.pdf", blank_pdf(1))}).json()
        wait_finished(c, a["id"]); wait_finished(c, b["id"])
        assert c.patch(f"/pdfs/{a['id']}", json={"name": "Paper A"}).json()["name"] == "Paper A"

        assert c.delete(f"/pdfs/{a['id']}").status_code == 204
        assert not api.library.pdf_path(a["id"]).exists()
        assert c.get(f"/pdfs/{a['id']}/blocks").status_code == 404
        assert [p["id"] for p in c.get(f"/projects/{pid}/pdfs").json()] == [b["id"]]
        assert c.delete(f"/pdfs/{a['id']}").status_code == 404

        assert c.delete(f"/projects/{pid}").status_code == 204
        assert c.get("/projects").json() == []
        assert not api.library.pdf_path(b["id"]).exists()
        with closing(api.library.connect()) as con:
            assert con.execute("SELECT COUNT(*) FROM blocks").fetchone()[0] == 0



def test_annotations(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "library", Library(tmp_path))
    monkeypatch.setattr(segmenter, "start", lambda library, pdf_id: None)  # blocks aren't needed here

    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "Papers"}).json()
        pdf = c.post(f"/projects/{project['id']}/pdfs", files={"file": ("x.pdf", blank_pdf(3))}).json()
        url = f"/pdfs/{pdf['id']}/annotations"

        # Spans two pages and two blocks; starts on page 2 at its topmost rect.
        lower = c.post(url, json={"note": "both", "quote": "a b", "anchors": [
            {"page": 3, "block_id": "1:3:0", "rects": [[0.1, 0.05, 0.5, 0.07]]},
            {"page": 2, "block_id": "1:2:4", "rects": [[0.1, 0.9, 0.5, 0.92], [0.1, 0.8, 0.5, 0.82]]},
        ]}).json()
        assert (lower["page"], lower["top"], lower["color"], lower["kind"]) == (2, 0.8, "yellow", "highlight")
        upper = c.post(url, json={"kind": "underline", "color": "blue", "anchors": [{"page": 1, "rects": [[0, 0.5, 1, 0.6]]}]}).json()
        assert [a["id"] for a in c.get(url).json()] == [upper["id"], lower["id"]]  # reading order

        bad = [{"page": 4, "rects": [[0, 0, 1, 1]]}], [{"page": 1, "rects": [[0, 0, 1.5, 1]]}], [{"page": 1, "rects": []}], []
        for anchors in bad:
            assert c.post(url, json={"anchors": anchors}).status_code == 422
        assert c.post(url, json={"color": "red", "anchors": [{"page": 1, "rects": [[0, 0, 1, 1]]}]}).status_code == 422

        patched = c.patch(f"/annotations/{upper['id']}", json={"note": "why?", "color": "green"}).json()
        assert (patched["note"], patched["color"], patched["kind"]) == ("why?", "green", "underline")
        assert c.get("/projects").json() == [{**project, "documents": 1, "notes": 2}]  # the home page shows these
        assert c.delete(f"/annotations/{upper['id']}").status_code == 204
        assert c.patch(f"/annotations/{upper['id']}", json={"note": "x"}).status_code == 404

        assert c.delete(f"/pdfs/{pdf['id']}").status_code == 204  # takes its annotations with it
        with closing(api.library.connect()) as con:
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
        old, empty = ProjectRepo(con).list()
    assert (old["created"], old["active"], old["documents"]) == ("2023-11-14 22:13:20", "2023-11-15 22:13:20", 2)
    assert (empty["created"], empty["active"]) == (None, None)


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
        block("1:2:0", "text", "x" * 1500, page=2),
        block("1:2:1", "text", "y" * 800, page=2, top=0.6),  # too long together: a new chunk, heading repeated
        block("1:2:2", "text", "y" * 800, page=2, top=0.6),  # the same paragraph's other column: id only
    ]
    chunks = retrieval.chunk(blocks)
    assert [c["block_ids"] for c in chunks] == [["1:1:1", "1:1:2", "1:1:3"], ["1:1:5", "1:2:0"], ["1:2:1", "1:2:2"]]
    assert chunks[0]["text"] == "Vistribute\nTom Horak\nAbstract text."
    assert (chunks[1]["page"], chunks[1]["top"]) == (1, 0.5)
    assert chunks[2]["text"] == "1 Introduction\n" + "y" * 800 and chunks[2]["page"] == 2


def seed(library, project_name, pdf_name, blocks):
    """A fully segmented PDF with the given blocks, indexed. Returns (project id, pdf id)."""
    from db import BlockRepo, PdfRepo, ProjectRepo
    with closing(library.connect()) as con, con:
        project = next((p for p in ProjectRepo(con).list() if p["name"] == project_name), None) or ProjectRepo(con).create(project_name)
        pdf = PdfRepo(con).create(project["id"], pdf_name, 2)
        PdfRepo(con).set_done(pdf["id"], 2)
        BlockRepo(con).save(pdf["id"], [{**b, "id": b["id"].replace("P", str(pdf["id"]))} for b in blocks])
    retrieval.index(library, pdf["id"])
    return project["id"], pdf["id"]


def test_search_ranks_by_meaning_and_keyword_and_cites_blocks(tmp_path, monkeypatch):
    library = Library(tmp_path)
    monkeypatch.setattr(api, "library", library)
    library.init()
    p, a = seed(library, "Vis", "Vistribute.pdf", [
        block("P:1:0", "section_header", "Heuristics"),
        block("P:1:1", "text", "Views are distributed across devices by heuristics H1 to H6."),
        block("P:2:0", "section_header", "Study", page=2),
        block("P:2:1", "text", "Participants created layouts in a user study.", page=2),
    ])
    _, b = seed(library, "Vis", "Other.pdf", [block("P:1:0", "text", "Participants rated tablets.")])
    seed(library, "Elsewhere", "Hidden.pdf", [block("P:1:0", "text", "Participants elsewhere.")])

    with TestClient(api.app) as c:
        res = c.get(f"/projects/{p}/search", params={"q": "participants study"}).json()
        assert res["unindexed"] == []
        top = res["results"][0]
        assert (top["pdf_id"], top["pdf_name"], top["page"]) == (a, "Vistribute.pdf", 2)
        assert top["block_ids"] == [f"{a}:2:0", f"{a}:2:1"]
        assert {r["pdf_id"] for r in res["results"]} == {a, b}  # never the other project's PDF

        only = c.get(f"/projects/{p}/search", params={"q": "participants", "pdf_id": b}).json()["results"]
        assert [r["pdf_id"] for r in only] == [b]
        # Quotes, operators and stray punctuation are words, not FTS5 syntax.
        assert c.get(f"/projects/{p}/search", params={"q": 'H1 "AND" (NEAR* -'}).status_code == 200
        assert c.get(f"/projects/{p}/search", params={"q": ""}).status_code == 422
        assert c.get("/projects/999/search", params={"q": "x"}).status_code == 404

        # Indexing again embeds only text that changed; deleting a PDF drops its chunks.
        EMBEDDED.clear()
        retrieval.index(library, a)
        assert EMBEDDED == []
        assert c.delete(f"/pdfs/{b}").status_code == 204
        assert {r["pdf_id"] for r in c.get(f"/projects/{p}/search", params={"q": "participants"}).json()["results"]} == {a}
        with closing(library.connect()) as con:
            assert con.execute("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'tablets'").fetchone()[0] == 0


def test_startup_indexes_segmented_pdfs_without_chunks(tmp_path, monkeypatch):
    library = Library(tmp_path)
    monkeypatch.setattr(api, "library", library)
    library.init()
    p, a = seed(library, "Vis", "A.pdf", [block("P:1:0", "text", "Old paper text.")])
    with closing(library.connect()) as con, con:
        con.execute("UPDATE chunks SET model = 'old-model'")  # as if indexed with a previous model
        assert ChunkRepo(con).unindexed(retrieval.MODEL) == [a]
    with TestClient(api.app) as c:
        for _ in range(100):
            if not c.get(f"/projects/{p}/search", params={"q": "old"}).json()["unindexed"]:
                break
            time.sleep(0.05)
        assert c.get(f"/projects/{p}/search", params={"q": "old"}).json()["results"][0]["pdf_id"] == a


def test_ids_are_never_reused(tmp_path, monkeypatch):
    """A deleted project's, PDF's or annotation's id isn't given to the next one, or old block ids, URLs, cached
    files and client state would point at it. An older database, made before AUTOINCREMENT, is rebuilt with its
    rows and references intact."""
    import sqlite3
    old = sqlite3.connect(tmp_path / "library.db")
    old.executescript("""
        CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE pdfs (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
          pages INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, error TEXT);
        CREATE TABLE blocks (id TEXT PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id), page INTEGER NOT NULL,
          label TEXT NOT NULL, text TEXT NOT NULL, box TEXT NOT NULL);
        INSERT INTO projects VALUES (1, 'P');
        INSERT INTO pdfs VALUES (1, 1, 'a.pdf', 1, 1, NULL), (2, 1, 'b.pdf', 1, 1, NULL);
        INSERT INTO blocks VALUES ('2:1:0', 2, 1, 'text', 'B', '[0,0,1,1]');
        CREATE TABLE annotations (id INTEGER PRIMARY KEY, pdf_id INTEGER NOT NULL REFERENCES pdfs(id), kind TEXT NOT NULL,
          color TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', quote TEXT NOT NULL DEFAULT '', anchors TEXT NOT NULL,
          page INTEGER NOT NULL, top REAL NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO annotations (id, pdf_id, kind, color, note, anchors, page, top) VALUES
          (1, 1, 'highlight', 'yellow', 'kept', '[{"page": 1, "block_id": null, "rects": [[0, 0, 1, 1]]}]', 1, 0);
    """)
    old.commit(); old.close()
    monkeypatch.setattr(api, "library", Library(tmp_path))
    monkeypatch.setattr(segmenter, "converter", lambda: SimpleNamespace(
        convert=lambda path, page_range: SimpleNamespace(document=fake_doc(range(1, 2)))))
    with TestClient(api.app) as c:
        assert [p["name"] for p in c.get("/projects/1/pdfs").json()] == ["a.pdf", "b.pdf"]
        assert c.get("/pdfs/2/blocks").json()["blocks"][0]["text"] == "B"
        assert c.delete("/pdfs/2").status_code == 204  # the newest one
        new = c.post("/projects/1/pdfs", files={"file": ("c.pdf", blank_pdf(1))}).json()
        assert new["id"] == 3
        wait_finished(c, 3)

        assert c.get("/pdfs/1/annotations").json()[0]["note"] == "kept"
        mark = {"anchors": [{"page": 1, "rects": [[0, 0, 0.5, 0.5]]}]}
        second = c.post("/pdfs/1/annotations", json=mark).json()["id"]
        assert c.delete(f"/annotations/{second}").status_code == 204
        assert c.post("/pdfs/1/annotations", json=mark).json()["id"] == second + 1

        project = c.post("/projects", json={"name": "Q"}).json()["id"]
        assert c.delete(f"/projects/{project}").status_code == 204
        assert c.post("/projects", json={"name": "R"}).json()["id"] == project + 1


def test_crash_returns_readable_500_with_cors(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "library", Library(tmp_path))
    def boom(*a):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(api.ProjectRepo, "list", boom)
    with TestClient(api.app, raise_server_exceptions=False) as c:
        res = c.get("/projects", headers={"Origin": "http://localhost:5173"})
        assert res.status_code == 500 and "disk on fire" in res.json()["detail"]
        assert res.headers["access-control-allow-origin"] == "http://localhost:5173"
