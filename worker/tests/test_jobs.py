import importlib
import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import fakeredis
import pytest
from docling_core.types.doc import (
    BoundingBox,
    CoordOrigin,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    Size,
    TableCell,
    TableData,
)
from rq import Queue, SimpleWorker

from worker import jobs, results

BACKEND = Path(__file__).resolve().parents[2] / "backend" / "app"
HALF = 0.5  # any constant vector value, to check it arrives unchanged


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


def test_to_blocks_ids_and_boxes():
    blocks = jobs.to_blocks(fake_doc(range(3, 5)), pdf_id=7)
    assert [b["id"] for b in blocks] == ["7:3:0", "7:3:1", "7:4:0", "7:4:1"]
    assert blocks[0]["box"] == [0.1, 0.05, 0.5, 0.1] and blocks[0]["label"] == "title"


def table_doc(page: int = 1) -> DoclingDocument:
    """One table: a header row whose first header spans both columns' worth of label, an empty cell, two rows."""
    doc = DoclingDocument(name="t")
    doc.add_page(page_no=page, size=Size(width=600, height=800))
    cells = [
        TableCell(
            text="Item",
            start_row_offset_idx=0,
            end_row_offset_idx=1,
            start_col_offset_idx=0,
            end_col_offset_idx=1,
            column_header=True,
        ),
        TableCell(
            text="Price",
            start_row_offset_idx=0,
            end_row_offset_idx=1,
            start_col_offset_idx=1,
            end_col_offset_idx=2,
            column_header=True,
        ),
        TableCell(
            text="Tea  bags", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=0, end_col_offset_idx=1
        ),
        TableCell(
            text="$3.10", start_row_offset_idx=1, end_row_offset_idx=2, start_col_offset_idx=1, end_col_offset_idx=2
        ),
        TableCell(text=" ", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=0, end_col_offset_idx=1),
        TableCell(
            text="$0.50", start_row_offset_idx=2, end_row_offset_idx=3, start_col_offset_idx=1, end_col_offset_idx=2
        ),
    ]
    bbox = BoundingBox(l=60, t=100, r=540, b=300, coord_origin=CoordOrigin.TOPLEFT)
    doc.add_table(
        data=TableData(num_rows=3, num_cols=2, table_cells=cells),
        prov=ProvenanceItem(page_no=page, bbox=bbox, charspan=(0, 0)),
    )
    return doc


def test_to_blocks_tables_keep_cells_and_get_markdown_text():
    [table] = jobs.to_blocks(table_doc(), pdf_id=7)
    assert table["label"] == "table"
    assert table["cells"] == [
        {"row": 0, "col": 0, "col_end": 1, "text": "Item", "header": True},
        {"row": 0, "col": 1, "col_end": 2, "text": "Price", "header": True},
        {"row": 1, "col": 0, "col_end": 1, "text": "Tea bags", "header": False},
        {"row": 1, "col": 1, "col_end": 2, "text": "$3.10", "header": False},
        {"row": 2, "col": 1, "col_end": 2, "text": "$0.50", "header": False},
    ]
    assert "| Item" in table["text"] and "$3.10" in table["text"]  # docling's Markdown, so search can find it


def test_parse_converts_garbled_pages_again_with_ocr(monkeypatch, tmp_path):
    """Only the page whose text still has U+FFFD after docling's own check goes through forced OCR."""
    calls = []

    def converter(force_ocr=False):
        def convert(_path, page_range):
            calls.append((force_ocr, page_range))
            doc = fake_doc(range(page_range[0], page_range[1] + 1))
            if not force_ocr:  # page 12's paragraph read "$2\ufffd\ufffd,222\ufffd20" from a broken font
                [p12] = [t for t in doc.texts if t.prov and t.prov[0].page_no == 12 and t.text == "P12"]
                p12.text = "$2\ufffd\ufffd,222\ufffd20"
            return SimpleNamespace(document=doc)

        return SimpleNamespace(convert=convert)

    monkeypatch.setattr(jobs, "converter", converter)
    blocks = jobs.parse(tmp_path / "7.pdf", 7, 11, 13)
    assert calls == [(False, (11, 13)), (True, (12, 12))]
    assert [b["id"] for b in blocks] == ["7:11:0", "7:11:1", "7:12:0", "7:12:1", "7:13:0", "7:13:1"]
    assert jobs.garbled_pages(blocks) == []


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Runs one segment_chunk job through a real RQ SimpleWorker on fakeredis; returns the stream's entries."""
    monkeypatch.setattr(jobs, "DATA_DIR", tmp_path)
    (tmp_path / "pdfs").mkdir()
    r = fakeredis.FakeRedis()

    def run(pdf_id, start, end):
        q = Queue("gpu", connection=r)
        q.enqueue("worker.jobs.segment_chunk", pdf_id, start, end)
        SimpleWorker([q], connection=r).work(burst=True)
        return [{k.decode(): v.decode() for k, v in f.items()} for _, f in r.xrange(results.STREAM)]

    return run


def test_segment_chunk_adds_blocks_to_the_stream(run, tmp_path, monkeypatch):
    (tmp_path / "pdfs" / "7.pdf").write_bytes(b"%PDF")
    calls = []

    def convert(_path, page_range):
        calls.append(page_range)
        return SimpleNamespace(document=fake_doc(range(page_range[0], page_range[1] + 1)))

    monkeypatch.setattr(jobs, "converter", lambda force_ocr=False: SimpleNamespace(convert=convert))

    [entry] = run(7, 11, 12)
    assert calls == [(11, 12)]
    assert {k: entry[k] for k in ("v", "type", "pdf_id", "start", "end")} == {
        "v": "1",
        "type": "blocks",
        "pdf_id": "7",
        "start": "11",
        "end": "12",
    }
    assert [b["id"] for b in json.loads(entry["blocks"])] == ["7:11:0", "7:11:1", "7:12:0", "7:12:1"]


def test_segment_chunk_reports_errors_and_skips_deleted_pdfs(run, tmp_path, monkeypatch):
    (tmp_path / "pdfs" / "7.pdf").write_bytes(b"%PDF")

    def convert(*_, **__):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(jobs, "converter", lambda force_ocr=False: SimpleNamespace(convert=convert))
    [entry] = run(7, 1, 10)
    assert (entry["type"], entry["error"]) == ("error", "model crashed")
    assert len(run(8, 1, 10)) == 1  # no file for pdf 8: nothing new in the stream


def test_embed_texts_adds_vectors_to_the_stream(monkeypatch):
    import numpy as np

    from worker import embedder

    monkeypatch.setattr(embedder, "embed", lambda texts, **_: np.full((len(texts), embedder.DIM), HALF, np.float32))
    r = fakeredis.FakeRedis()
    q = Queue("gpu", connection=r)
    q.enqueue("worker.embedder.embed_texts", 7, [("h1", "title: a | text: one"), ("h2", "title: a | text: two")])
    job = q.enqueue("worker.embedder.embed_query", "what")
    SimpleWorker([q], connection=r).work(burst=True)

    [(_, f)] = r.xrange(results.STREAM)
    assert (f[b"type"], f[b"pdf_id"], f[b"model"]) == (b"embeddings", b"7", embedder.MODEL.encode())
    assert json.loads(f[b"hashes"]) == ["h1", "h2"]
    vecs = np.frombuffer(f[b"vecs"], np.float32).reshape(2, embedder.DIM)
    assert (vecs == HALF).all()
    assert np.frombuffer(job.latest_result().return_value, np.float32).shape == (embedder.DIM,)


def backend_module(name: str):
    """A module from the backend's app package, loaded by path (the backend has its own environment)."""
    path = BACKEND / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"backend_{name.replace('/', '_')}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_worker_and_backend_agree():
    """The contract between the two sides, which have no shared package: same stream, same queues, job names that
    exist here, and the same embedding model and size (stored and query vectors must match)."""
    from worker import embedder, serve

    queue = backend_module("pipeline/jobqueue")
    assert queue.STREAM == results.STREAM
    assert {queue.GPU_QUEUE, queue.QUERY_QUEUE, queue.RERANK_QUEUE} == set(serve.QUEUES)
    for name in (queue.SEGMENT_CHUNK, queue.EMBED_TEXTS, queue.EMBED_QUERY, queue.RERANK):
        module, func = name.rsplit(".", 1)
        assert callable(getattr(importlib.import_module(module), func)), name
    retrieval = (BACKEND / "retrieval" / "indexing.py").read_text()  # read, not imported: it needs the backend's db
    assert re.search(r'^MODEL = "(.+)"', retrieval, re.M).group(1) == embedder.MODEL
    assert int(re.search(r"^DIM = (\d+)", retrieval, re.M).group(1)) == embedder.DIM


def test_rerank_returns_one_float32_score_per_passage_in_order(monkeypatch):
    import numpy as np

    from worker import reranker

    monkeypatch.setattr(reranker, "score", lambda q, passages: np.array([len(p) / 10 for p in passages], np.float64))
    q = Queue("rerank", connection=fakeredis.FakeRedis())
    job = q.enqueue("worker.reranker.rerank", "what", ["a", "bbb", "cc"])
    SimpleWorker([q], connection=q.connection).work(burst=True)
    assert np.frombuffer(job.latest_result().return_value, dtype=np.float32).tolist() == pytest.approx([0.1, 0.3, 0.2])
