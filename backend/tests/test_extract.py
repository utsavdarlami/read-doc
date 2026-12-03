"""Extraction through the app: schemas per project, runs queued on the GPU worker and saved from the results stream,
the user's edits kept across runs, and nothing left behind when a schema, document or project goes."""

import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_app import block, seed

from app import main as api
from app import state
from app.features.extract.repo import ExtractionRepo
from app.features.extract.rules import BadSchema, check_schema, places
from app.pipeline.jobqueue import STREAM

RECEIPT = {
    "type": "object",
    "properties": {
        "total": {"type": "number", "description": "The amount paid."},
        "store": {"type": "string"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "price": {"type": "number"}},
                "required": ["name", "price"],
            },
        },
    },
}


def unplaced(edits: dict) -> dict:
    """Edits without the `places` the API adds to every value (tested on their own below)."""
    return {path: {k: v for k, v in value.items() if k != "places"} for path, value in edits.items()}


def receipt(library):
    """A parsed one-page receipt. Returns (project id, pdf id)."""
    return seed(
        library,
        "Receipts",
        "walmart.pdf",
        [block("P:1:0", "text", "Walmart Supercenter"), block("P:1:1", "text", "Total $14.71", top=0.5)],
    )


def new_schema(c, project_id, name="Receipt", schema=RECEIPT):
    res = c.post(f"/projects/{project_id}/schemas", json={"name": name, "json": schema})
    assert res.status_code == 200, res.text
    return res.json()


def test_a_run_is_queued_on_the_gpu_worker_and_saved_with_its_sources(library, worker):
    project, pdf = receipt(library)
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        queued = c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]}).json()
        assert (queued["status"], queued["run"], queued["result"]) == ("queued", 1, None)
        assert queued["ahead"] == 0 and queued["running"] is False  # first in the queue
        worker.drain()
        (done,) = c.get(f"/pdfs/{pdf}/extractions").json()
    assert done["status"] == "done" and done["schema_hash"] == schema["hash"]
    assert done["result"]["total"] == {
        "text": "Total $14.71",
        "confidence": 0.9,
        "source": [{"block": f"{pdf}:1:1", "cell": None}],
        "places": [{"page": 1, "box": [0, 0.5, 1, 0.55]}],  # a block without lines: all of it
    }
    assert done["result"]["store"] is None and done["result"]["items"] == []
    assert done["finished"] and not {"model", "stats"} & set(done)  # which model ran is the server's business


def test_the_worker_gets_the_documents_rows_of_text_and_the_schema(library, worker, monkeypatch):
    project, pdf = receipt(library)
    seen = {}
    monkeypatch.setattr(worker, "extract", lambda rows, schema: seen.update(rows=rows, schema=schema) or {})
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]})
        worker.drain()
    assert [r["text"] for r in seen["rows"]] == ["Walmart Supercenter", "Total $14.71"]
    assert seen["rows"][1]["spans"] == [[0, 12, f"{pdf}:1:1", None, None]]
    assert seen["schema"] == RECEIPT


def test_edits_survive_a_rerun_and_an_old_runs_result_is_dropped(library, worker, redis):
    project, pdf = receipt(library)
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        first = c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]}).json()
        worker.drain()
        value = {"text": "Walmart", "source": [{"block": f"{pdf}:1:0", "cell": None}]}
        edited = c.patch(f"/extractions/{first['id']}/edits", json={"path": "store", "value": value}).json()
        assert unplaced(edited["edits"]) == {"store": value}

        again = c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]}).json()
        assert (again["id"], again["run"], again["status"]) == (first["id"], 2, "queued")
        assert again["result"]["total"]["text"] == "Total $14.71"  # the old values stay until the new ones arrive
        worker.drain()
        assert worker.extracted == [(first["id"], 1), (first["id"], 2)]

        # A late result from run 1 arrives after run 2 is saved: it changes nothing.
        old = {"type": "extraction", "result": json.dumps({"total": None}), "stats": "{}", "model": "old"}
        redis.xadd(STREAM, {"v": "1", "pdf_id": pdf, "extraction_id": first["id"], "run": 1, **old})
        state.pipe.results.consume()
        (now,) = c.get(f"/pdfs/{pdf}/extractions").json()
        assert unplaced(now["edits"]) == {"store": value} and now["result"]["total"]["text"] == "Total $14.71"
        with closing(library.connect()) as con:
            assert ExtractionRepo(con).get(first["id"])["model"] == "fake"

        reverted = c.patch(f"/extractions/{first['id']}/edits", json={"path": "store", "value": None}).json()
        assert reverted["edits"] == {}
        bad = c.patch(f"/extractions/{first['id']}/edits", json={"path": "nope", "value": None})
        assert bad.status_code == 422


def test_a_failed_run_keeps_the_previous_values(library, worker, monkeypatch):
    project, pdf = receipt(library)
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]})
        worker.drain()

        def broken(rows, schema):
            raise RuntimeError("CUDA out of memory")

        monkeypatch.setattr(worker, "extract", broken)
        c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]})
        worker.drain()
        (failed,) = c.get(f"/pdfs/{pdf}/extractions").json()
    assert (failed["status"], failed["error"]) == ("failed", "CUDA out of memory")
    assert failed["result"]["total"]["text"] == "Total $14.71"


def test_the_reconciler_requeues_a_run_redis_lost(library, worker, redis):
    project, pdf = receipt(library)
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        run = c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]}).json()
        redis.flushall()  # the queued job is gone
        state.pipe.results.ensure_group()
        state.pipe.scheduler.reconcile()
        state.pipe.scheduler.reconcile()  # not twice
        assert state.pipe.scheduler.queue.count == 1
        worker.drain()
        assert c.get(f"/pdfs/{pdf}/extractions").json()[0]["status"] == "done"
    assert worker.extracted == [(run["id"], 1)]


def test_runs_are_refused_while_parsing_and_across_projects(library, worker):
    project, pdf = receipt(library)
    other, _ = seed(library, "Papers", "paper.pdf", [block("P:1:0", "text", "Abstract")])
    with TestClient(api.app) as c:
        elsewhere = new_schema(c, other)
        assert c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": elsewhere["id"]}).status_code == 422
        assert c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": "nope"}).status_code == 404
        res = c.post(f"/projects/{project}/pdfs", files={"file": ("new.pdf", _blank(), "application/pdf")})
        parsing = res.json()["id"]
        schema = new_schema(c, project)
        res = c.post(f"/pdfs/{parsing}/extractions", json={"schema_id": schema["id"]})
        assert (res.status_code, res.json()["detail"]) == (409, "the document is still being parsed")
    assert worker.extracted == []


def test_schemas_belong_to_a_project_and_take_their_extractions_with_them(library, worker):
    project, pdf = receipt(library)
    with TestClient(api.app) as c:
        a = new_schema(c, project, "Receipt")
        b = new_schema(c, project, "Store only", {"type": "object", "properties": {"store": {"type": "string"}}})
        assert [s["name"] for s in c.get(f"/projects/{project}/schemas").json()] == ["Receipt", "Store only"]

        renamed = c.put(f"/schemas/{b['id']}", json={"name": "Store", "json": b["json"]}).json()
        assert renamed["name"] == "Store" and renamed["hash"] == b["hash"]
        changed = {"type": "object", "properties": {"shop": {"type": "string"}}}
        assert c.put(f"/schemas/{b['id']}", json={"name": "Store", "json": changed}).json()["hash"] != b["hash"]

        for s in (a, b):
            c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": s["id"]})
        worker.drain()
        assert len(c.get(f"/schemas/{a['id']}/extractions").json()) == 1

        assert c.delete(f"/schemas/{a['id']}").status_code == 204
        assert [e["schema_id"] for e in c.get(f"/pdfs/{pdf}/extractions").json()] == [b["id"]]
        assert c.delete(f"/pdfs/{pdf}").status_code == 204
        assert c.get(f"/schemas/{b['id']}/extractions").json() == []
        assert c.delete(f"/projects/{project}").status_code == 204
        assert c.get(f"/schemas/{b['id']}/extractions").status_code == 404


def test_schemas_the_extractor_cant_fill_are_refused_with_a_reason(library):
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()["id"]
        nested = {"type": "object", "properties": {"address": {"type": "object", "properties": {}}}}
        res = c.post(f"/projects/{project}/schemas", json={"name": "X", "json": nested})
        assert res.status_code == 422 and "nested object" in res.json()["detail"]
        assert c.post(f"/projects/{project}/schemas", json={"name": " ", "json": RECEIPT}).status_code == 422


@pytest.mark.parametrize(
    ("schema", "reason"),
    [
        ([], "JSON object"),
        ({"type": "object", "properties": {}}, "at least one field"),
        ({"type": "object", "properties": {"a.b": {"type": "string"}}}, "without dots"),
        ({"type": "object", "properties": {"ok": {"type": "boolean"}}}, "can't fill"),
        (
            {"type": "object", "properties": {"t": {"type": "array", "items": {"type": "object"}}}},
            "at least one column",
        ),
        (
            {
                "type": "object",
                "properties": {
                    "t": {
                        "type": "array",
                        "items": {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["b"]},
                    }
                },
            },
            '"required" name',
        ),
        (
            {
                "type": "object",
                "properties": {
                    "t": {
                        "type": "array",
                        "items": {"type": "object", "properties": {"inner": {"type": "array", "items": {}}}},
                    }
                },
            },
            "text or number",
        ),
    ],
)
def test_check_schema_says_what_is_wrong(schema, reason):
    with pytest.raises(BadSchema, match=reason):
        check_schema(schema)


def test_check_schema_accepts_every_field_kind():
    schema = {
        "type": "object",
        "properties": {
            "date": {"type": "string", "format": "date"},
            "count": {"type": "integer"},
            "tags": {"type": "array", "items": {"type": "string"}},
            **RECEIPT["properties"],
        },
    }
    assert check_schema(schema) is schema


def _blank() -> bytes:
    from test_app import blank_pdf

    return blank_pdf(1)


def test_values_are_served_with_where_they_are_inside_their_blocks(library, worker, monkeypatch):
    """The block "Order total: $14.71" kept its two text cells; the model's value cites the second, so it points at
    that cell's box. A value picked in the page keeps the selection's rectangles."""
    lines = [{"text": "Order total:", "box": [0.1, 0.5, 0.3, 0.52]}, {"text": "$14.71", "box": [0.6, 0.5, 0.7, 0.52]}]
    project, pdf = seed(
        library, "Receipts", "r.pdf", [{**block("P:1:0", "text", "Order total: $14.71", top=0.5), "lines": lines}]
    )
    seen = {}

    def extract(rows, schema):
        seen["spans"] = rows[0]["spans"]
        cited = {"text": "$14.71", "confidence": 0.9, "source": [{"block": f"{pdf}:1:0", "cell": None, "line": 1}]}
        return {"total": cited, "store": None, "items": []}

    monkeypatch.setattr(worker, "extract", extract)
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]})
        worker.drain()
        (done,) = c.get(f"/pdfs/{pdf}/extractions").json()
        picked = {
            "text": "14.71",
            "source": [{"block": f"{pdf}:1:0", "cell": None}],
            "places": [{"page": 1, "box": [0.61, 0.5, 0.7, 0.52]}],
        }
        edited = c.patch(f"/extractions/{done['id']}/edits", json={"path": "store", "value": picked}).json()
        bad = {**picked, "places": [{"page": 1, "box": [0, 0, 2, 1]}]}
        assert c.patch(f"/extractions/{done['id']}/edits", json={"path": "store", "value": bad}).status_code == 422
    assert seen["spans"] == [[0, 12, f"{pdf}:1:0", None, 0], [13, 19, f"{pdf}:1:0", None, 1]]  # read line by line
    assert done["result"]["total"]["places"] == [{"page": 1, "box": [0.6, 0.5, 0.7, 0.52]}]
    assert edited["edits"]["store"]["places"] == [{"page": 1, "box": [0.61, 0.5, 0.7, 0.52]}]


def test_an_edit_citing_another_documents_block_learns_nothing_of_it(library, worker):
    project, pdf = receipt(library)
    _, other = seed(library, "Other", "secret.pdf", [block("P:1:0", "text", "Secret", top=0.7)])
    with TestClient(api.app) as c:
        schema = new_schema(c, project)
        run = c.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema["id"]}).json()

        def places_of(cited: str) -> list:
            value = {"text": "x", "source": [{"block": cited, "cell": None}]}
            edited = c.patch(f"/extractions/{run['id']}/edits", json={"path": "store", "value": value}).json()
            return edited["edits"]["store"]["places"]

        assert places_of(f"{pdf}:1:0") and places_of(f"{other}:1:0") == []


BOX = [0.0, 0.0, 1.0, 0.1]


def test_places_of_a_table_value_are_its_cell():
    cells = [{"row": 4, "col": 0, "col_end": 2, "text": "TAX $2.17", "header": False, "box": [0.3, 0.5, 0.9, 0.55]}]
    blocks = {"7:1:3": {"page": 1, "box": BOX, "cells": cells}}
    assert places({"text": "$2.17", "source": [{"block": "7:1:3", "cell": [4, 1]}]}, blocks) == [
        {"page": 1, "box": [0.3, 0.5, 0.9, 0.55]}  # a cell spanning columns 0-1
    ]
    old = {"7:1:3": {"page": 1, "box": BOX, "cells": [{**cells[0], "box": None}]}}  # parsed before cells had boxes
    assert places({"text": "$2.17", "source": [{"block": "7:1:3", "cell": [4, 1]}]}, old) == [{"page": 1, "box": BOX}]


def test_places_never_guess_a_part_of_a_block_the_parser_didnt_box():
    """A value over two lines of one block and a line of another; a block without lines, or one re-parsed away."""
    one = {
        "page": 1,
        "box": BOX,
        "lines": [{"text": "706.68", "box": [0.5, 0.0, 0.6, 0.01]}, {"text": "x", "box": BOX}],
    }
    two = {"page": 2, "box": [0, 0.5, 1, 0.6], "lines": [{"text": "a p", "box": [0.0, 0.5, 0.3, 0.51]}]}
    plain = {"page": 2, "box": [0, 0.7, 1, 0.8]}
    sources = [{"block": "1", "line": 0}, {"block": "2", "line": 0}, {"block": "3"}, {"block": "gone", "line": 0}]
    assert places({"text": "706.68 p", "source": sources}, {"1": one, "2": two, "3": plain}) == [
        {"page": 1, "box": [0.5, 0.0, 0.6, 0.01]},
        {"page": 2, "box": [0.0, 0.5, 0.3, 0.51]},
        {"page": 2, "box": [0, 0.7, 1, 0.8]},
    ]


def test_every_example_schema_can_be_used_as_it_is(library):
    with TestClient(api.app) as c:
        project = c.post("/projects", json={"name": "P"}).json()["id"]
        examples = c.get("/schema-examples").json()
        assert [e["name"] for e in examples] == ["Receipt", "Utility bill", "W-2", "Brokerage statement"]
        for e in examples:
            assert c.post(f"/projects/{project}/schemas", json=e).json()["json"] == e["json"]


def test_the_api_doesnt_explain_itself_to_visitors(library):
    with TestClient(api.app) as c:
        assert [c.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")] == [
            404
        ] * 4
