import io
from contextlib import closing
import time
from types import SimpleNamespace

import pypdfium2
from docling_core.types.doc import BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument, ProvenanceItem, Size
from fastapi.testclient import TestClient

import app as api
import segmenter
from db import Library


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
        assert c.patch(f"/projects/{pid}", json={"name": "  New  "}).json() == {"id": pid, "name": "New"}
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
        assert c.delete(f"/annotations/{upper['id']}").status_code == 204
        assert c.patch(f"/annotations/{upper['id']}", json={"note": "x"}).status_code == 404

        assert c.delete(f"/pdfs/{pdf['id']}").status_code == 204  # takes its annotations with it
        with closing(api.library.connect()) as con:
            assert con.execute("SELECT count(*) FROM annotations").fetchone()[0] == 0
