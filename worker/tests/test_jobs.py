import base64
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
from rq import Queue
from rq.serializers import JSONSerializer

from worker import results, serve
from worker.parse import segment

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
    blocks = segment.to_blocks(fake_doc(range(3, 5)), pdf_id=7)
    assert [b["id"] for b in blocks] == ["7:3:0", "7:3:1", "7:4:0", "7:4:1"]
    assert blocks[0]["box"] == [0.1, 0.05, 0.5, 0.1] and blocks[0]["label"] == "title"


def fake_page(page_no: int, cluster: BoundingBox, cells: list[tuple[str, BoundingBox]]):
    """docling's conversion page, as far as to_blocks reads it: one layout cluster and its text cells."""
    text_cells = [SimpleNamespace(text=t, rect=SimpleNamespace(to_bounding_box=lambda b=b: b)) for t, b in cells]
    element = SimpleNamespace(cluster=SimpleNamespace(bbox=cluster, cells=text_cells))
    return SimpleNamespace(
        page_no=page_no, size=Size(width=600, height=800), assembled=SimpleNamespace(elements=[element])
    )


def test_to_blocks_keep_the_text_cells_of_a_block_made_of_several():
    """The paragraph (0,100)-(600,200) is two OCR'd cells: label and value. The title's cluster isn't there."""
    para = BoundingBox(l=0, t=100, r=600, b=200, coord_origin=CoordOrigin.TOPLEFT)
    label = BoundingBox(l=0, t=100, r=300, b=150, coord_origin=CoordOrigin.TOPLEFT)
    value = BoundingBox(l=420, t=640, r=600, b=600, coord_origin=CoordOrigin.BOTTOMLEFT)  # (420,160)-(600,200)
    page = fake_page(3, para, [("Order  total:", label), ("$14.71", value), (" ", label)])
    blocks = segment.to_blocks(fake_doc(range(3, 4)), pdf_id=7, pages=[page])
    assert "lines" not in blocks[0]
    assert blocks[1]["lines"] == [
        {"text": "Order  total:", "box": [0.0, 0.125, 0.5, 0.1875]},  # docling's text: ends stripped only
        {"text": "$14.71", "box": [0.7, 0.2, 1.0, 0.25]},
    ]
    one = fake_page(3, para, [("P3", para)])  # one cell says no more than the block's own box
    assert "lines" not in segment.to_blocks(fake_doc(range(3, 4)), pdf_id=7, pages=[one])[1]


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
            text="$3.10",
            start_row_offset_idx=1,
            end_row_offset_idx=2,
            start_col_offset_idx=1,
            end_col_offset_idx=2,
            bbox=BoundingBox(l=300, t=160, r=540, b=200, coord_origin=CoordOrigin.TOPLEFT),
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
    [table] = segment.to_blocks(table_doc(), pdf_id=7)
    assert table["label"] == "table"
    assert table["cells"] == [
        {"row": 0, "col": 0, "col_end": 1, "text": "Item", "header": True},
        {"row": 0, "col": 1, "col_end": 2, "text": "Price", "header": True},
        {"row": 1, "col": 0, "col_end": 1, "text": "Tea bags", "header": False},
        {"row": 1, "col": 1, "col_end": 2, "text": "$3.10", "header": False, "box": [0.5, 0.2, 0.9, 0.25]},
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
            return SimpleNamespace(document=doc, pages=[])

        return SimpleNamespace(convert=convert)

    monkeypatch.setattr(segment, "converter", converter)
    blocks = segment.parse(tmp_path / "7.pdf", 7, 11, 13)
    assert calls == [(False, (11, 13)), (True, (12, 12))]
    assert [b["id"] for b in blocks] == ["7:11:0", "7:11:1", "7:12:0", "7:12:1", "7:13:0", "7:13:1"]
    assert segment.garbled_pages(blocks) == []


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Runs one segment_chunk job through a real RQ SimpleWorker on fakeredis; returns the stream's entries."""
    monkeypatch.setattr(segment, "DATA_DIR", tmp_path)
    (tmp_path / "pdfs").mkdir()
    r = fakeredis.FakeRedis()

    def run(pdf_id, start, end):
        q = Queue("gpu", connection=r, serializer=JSONSerializer)
        q.enqueue("worker.parse.segment.segment_chunk", pdf_id, start, end)
        serve.worker_for(r, [q.name]).work(burst=True)
        return [{k.decode(): v.decode() for k, v in f.items()} for _, f in r.xrange(results.STREAM)]

    return run


def test_segment_chunk_adds_blocks_to_the_stream(run, tmp_path, monkeypatch):
    (tmp_path / "pdfs" / "7.pdf").write_bytes(b"%PDF")
    calls = []

    def convert(_path, page_range):
        calls.append(page_range)
        return SimpleNamespace(document=fake_doc(range(page_range[0], page_range[1] + 1)), pages=[])

    monkeypatch.setattr(segment, "converter", lambda force_ocr=False: SimpleNamespace(convert=convert))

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

    monkeypatch.setattr(segment, "converter", lambda force_ocr=False: SimpleNamespace(convert=convert))
    [entry] = run(7, 1, 10)
    assert (entry["type"], entry["error"]) == ("error", "couldn't read pages 1–10")
    assert len(run(8, 1, 10)) == 1  # no file for pdf 8: nothing new in the stream


def test_embed_texts_adds_vectors_to_the_stream(monkeypatch):
    import numpy as np

    from worker.search import embedder

    monkeypatch.setattr(embedder, "embed", lambda texts, **_: np.full((len(texts), embedder.DIM), HALF, np.float32))
    r = fakeredis.FakeRedis()
    q = Queue("gpu", connection=r, serializer=JSONSerializer)
    q.enqueue("worker.search.embedder.embed_texts", 7, [("h1", "title: a | text: one"), ("h2", "title: a | text: two")])
    job = q.enqueue("worker.search.embedder.embed_query", "what")
    serve.worker_for(r, [q.name]).work(burst=True)

    [(_, f)] = r.xrange(results.STREAM)
    assert (f[b"type"], f[b"pdf_id"], f[b"model"]) == (b"embeddings", b"7", embedder.MODEL.encode())
    assert json.loads(f[b"hashes"]) == ["h1", "h2"]
    vecs = np.frombuffer(f[b"vecs"], np.float32).reshape(2, embedder.DIM)
    assert (vecs == HALF).all()
    assert np.frombuffer(base64.b64decode(job.latest_result().return_value), np.float32).shape == (embedder.DIM,)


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
    from worker.search import embedder

    queue = backend_module("pipeline/jobqueue")
    assert queue.STREAM == results.STREAM
    assert {queue.GPU_QUEUE, queue.QUERY_QUEUE, queue.RERANK_QUEUE} == set(serve.QUEUES)
    for name in (queue.SEGMENT_CHUNK, queue.EMBED_TEXTS, queue.EMBED_QUERY, queue.RERANK, queue.EXTRACT):
        module, func = name.rsplit(".", 1)
        assert callable(getattr(importlib.import_module(module), func)), name
    retrieval = (
        BACKEND / "features" / "search" / "retrieval" / "indexing.py"
    ).read_text()  # read, not imported: it needs the backend's db
    assert re.search(r'^MODEL = "(.+)"', retrieval, re.M).group(1) == embedder.MODEL
    assert int(re.search(r"^DIM = (\d+)", retrieval, re.M).group(1)) == embedder.DIM


def test_rerank_returns_one_float32_score_per_passage_in_order(monkeypatch):
    import numpy as np

    from worker.search import reranker

    monkeypatch.setattr(reranker, "score", lambda q, passages: np.array([len(p) / 10 for p in passages], np.float64))
    q = Queue("rerank", connection=fakeredis.FakeRedis(), serializer=JSONSerializer)
    job = q.enqueue("worker.search.reranker.rerank", "what", ["a", "bbb", "cc"])
    serve.worker_for(q.connection, [q.name]).work(burst=True)
    assert np.frombuffer(
        base64.b64decode(job.latest_result().return_value), dtype=np.float32
    ).tolist() == pytest.approx([0.1, 0.3, 0.2])


SINGLE = {"total": "$14.71", "store": "Walmart"}  # what FakeGliner finds for each single field


class FakeGliner:
    """Stands in for GLiNER2.5: finds each label's words in the text, with a fixed confidence."""

    def _find(self, text, labels):
        out = {}
        for lab in labels:
            word = SINGLE.get(lab)
            at = text.find(word) if word else -1
            out[lab] = [{"text": word, "start": at, "end": at + len(word), "confidence": 0.97}] if at >= 0 else []
        return {"entities": out}

    def extract_entities_long(self, text, labels, **_):
        return self._find(text, labels)

    def batch_extract_entities(self, texts, labels, **_):
        """Item rows ("Name: Milk  Price: $3.00") give a name and a price; other rows nothing."""
        out = []
        for t in texts:
            values = dict(part.split(": ", 1) for part in t.split("  ") if ": " in part)
            found = {}
            for lab in labels:
                word = values.get(lab.capitalize())
                at = t.find(word) if word else -1
                found[lab] = [{"text": word, "start": at, "end": at + len(word), "confidence": 0.9}] if word else []
            out.append({"entities": found})
        return out


RECEIPT = {
    "type": "object",
    "properties": {
        "store": {"type": "string"},
        "total": {"type": "number"},
        "items": {
            "type": "array",
            "items": {"type": "object", "properties": {"name": {"type": "string"}, "price": {"type": "number"}}},
        },
    },
}
ROWS = [  # as the API sends them (backend/app/features/extract/rules.py rows_payload): [start, end, block, cell, line]
    {"text": "Walmart", "spans": [[0, 7, "9:1:0", None, None]], "table": None, "one_line": True},
    {
        "text": "Name: Milk  Price: $3.00",
        "spans": [[6, 10, "9:1:1", [1, 0], None], [19, 24, "9:1:1", [1, 1], None]],
        "table": "9:1:1",
        "one_line": False,
    },
    {  # one block docling built from two text cells: "Total" and "$14.71"
        "text": "Total $14.71",
        "spans": [[0, 5, "9:1:2", None, 0], [6, 12, "9:1:2", None, 1]],
        "table": None,
        "one_line": True,
    },
]


def test_extract_job_cites_blocks_and_cells_and_tags_the_run(monkeypatch):
    from worker.extract import extractor

    monkeypatch.setattr(extractor, "model", lambda: FakeGliner())
    r = fakeredis.FakeRedis()
    q = Queue("gpu", connection=r, serializer=JSONSerializer)
    q.enqueue("worker.extract.extractor.extract_job", "ext-1", 3, 9, ROWS, RECEIPT)
    serve.worker_for(r, [q.name]).work(burst=True)
    ((_, f),) = r.xrange(results.STREAM)
    entry = {k.decode(): v.decode() for k, v in f.items()}
    assert {k: entry[k] for k in ("type", "pdf_id", "extraction_id", "run", "model")} == {
        "type": "extraction",
        "pdf_id": "9",
        "extraction_id": "ext-1",
        "run": "3",
        "model": extractor.MODEL,
    }
    result = json.loads(entry["result"])
    assert list(result) == ["store", "total", "items"]  # the schema's order
    assert result["store"] == {"text": "Walmart", "confidence": 0.97, "source": [{"block": "9:1:0", "cell": None}]}
    assert result["total"]["source"] == [
        {"block": "9:1:2", "cell": None, "line": 1}
    ]  # the text cell GLiNER's span is in
    assert result["items"] == [
        {
            "name": {"text": "Milk", "confidence": 0.9, "source": [{"block": "9:1:1", "cell": [1, 0]}]},
            "price": {"text": "$3.00", "confidence": 0.9, "source": [{"block": "9:1:1", "cell": [1, 1]}]},
        }
    ]
    assert json.loads(entry["stats"])["array_sources"] == {"items": "9:1:1"}


def test_extract_job_reports_errors_for_the_user_to_retry(monkeypatch):
    from worker.extract import extractor

    def oom():
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(extractor, "model", oom)
    r = fakeredis.FakeRedis()
    q = Queue("gpu", connection=r, serializer=JSONSerializer)
    q.enqueue("worker.extract.extractor.extract_job", "ext-1", 1, 9, ROWS, RECEIPT)
    serve.worker_for(r, [q.name]).work(burst=True)
    ((_, f),) = r.xrange(results.STREAM)
    assert (f[b"type"], f[b"error"], f[b"run"]) == (
        b"extraction_error",
        b"the model couldn't process this document",
        b"1",
    )
