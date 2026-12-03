"""How much space one user's files may take (app/limits.py, make_room)."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from test_accounts import people, signed_in  # noqa: F401 (a fixture)
from test_app import blank_pdf
from test_people import person

from app import limits, state
from app.core.db import migrations
from app.features.accounts.activity import saved_text

MB = limits.MB


@pytest.fixture
def ana(people):  # noqa: F811
    return signed_in("ana", "ana-password")


@pytest.fixture
def ben(ana):
    return signed_in("ben", "ben-password")


def new_project(c) -> str:
    return c.post("/projects", json={"name": "P"}).json()["id"]


def upload(c, project: str, mb: float):
    """A one-page PDF of exactly this size."""
    pdf = blank_pdf(1)
    data = pdf + b"\n%" + b"x" * (int(mb * MB) - len(pdf) - 2)
    return c.post(f"/projects/{project}/pdfs", files={"file": ("x.pdf", data)})


def used(c) -> float:
    return c.get("/me/storage").json()["used"] / MB


def test_a_file_that_doesnt_fit_is_refused_and_leaves_nothing(ana, ben):
    b, project = person(ana, "ben")["id"], new_project(ben)
    assert ben.get("/me/storage").json() == {"used": 0, "limit": 1024 * MB}
    assert ana.put(f"/users/{b}/storage-limit", json={"mb": 3}).status_code == 204
    first = upload(ben, project, 2).json()["id"]
    pages = ben.get("/me/pages").json()["used"]
    res = upload(ben, project, 1.01)
    assert res.status_code == 429
    assert "needs 1.1 MB and you have 1 MB of your 3 MB of storage left" in res.json()["detail"]
    assert used(ben) == 2 and ben.get("/me/pages").json()["used"] == pages
    assert len(ben.get(f"/projects/{project}/pdfs").json()) == 1
    assert len(list((state.library.dir / "pdfs").iterdir())) == 1
    assert upload(ben, new_project(ben), 1).status_code == 200  # exactly the rest, in any project
    ben.delete(f"/pdfs/{first}")  # gives the space back
    assert used(ben) == 1 and upload(ben, project, 2).status_code == 200


def test_uploads_at_once_cant_take_the_same_space(ana, ben):
    ana.put(f"/users/{person(ana, 'ben')['id']}/storage-limit", json={"mb": 2})
    project = new_project(ben)
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: upload(ben, project, 1).status_code, range(6)))
    assert sorted(codes) == [200, 200, 429, 429, 429, 429]
    assert used(ben) == 2


def test_an_admin_sets_anyones_limit_and_has_none_to_begin_with(ana, ben):
    b, project = person(ana, "ben")["id"], new_project(ben)

    def set_limit(mb):
        return ana.put(f"/users/{b}/storage-limit", json={"mb": mb}).status_code

    assert ana.get("/me/storage").json() == {"used": 0, "limit": None}
    assert upload(ana, new_project(ana), 2).status_code == 200  # nobody else's files count
    upload(ben, project, 2)
    assert set_limit(1) == 204  # below what they have: it stays
    assert used(ben) == 2 and "you have 0 MB of your 1 MB" in upload(ben, project, 1).json()["detail"]
    assert set_limit(None) == 204
    assert upload(ben, project, 1).status_code == 200
    assert (person(ana, "ben")["bytes"], person(ana, "ben")["storage_limit"]) == (3 * MB, None)
    assert [set_limit(-1), set_limit("lots")] == [422, 422]
    assert ana.put(f"/users/{b}/storage-limit", json={}).status_code == 422  # never unlimited by leaving it out
    assert ben.put(f"/users/{b}/storage-limit", json={"mb": None}).status_code == 403
    assert ana.put("/users/nobody/storage-limit", json={"mb": 1}).status_code == 404


def test_people_from_before_the_limit_get_the_usual_one():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE users (id TEXT, admin INTEGER, guest_until TEXT)")
    con.executemany("INSERT INTO users VALUES (?, ?, ?)", [("ana", 1, None), ("ben", 0, None), ("gus", 0, "2026")])
    for _ in "12":  # runs on every start
        migrations.add_storage_limit(con)
    assert con.execute("SELECT id, storage_limit FROM users").fetchall() == [("ana", None), ("ben", 1024), ("gus", 100)]


def anchors(pdf: str) -> dict:
    return {"anchors": [{"page": 1, "block_id": f"{pdf}:1:0", "rects": [[0, 0, 1, 1]]}]}


def test_everything_someone_saves_counts_and_a_refusal_saves_nothing(ana, ben, worker, library, monkeypatch):
    schema = {"type": "object", "properties": {"total": {"type": "number"}}}

    def saved() -> int:
        with closing(library.connect()) as con:
            return saved_text(con, person(ana, "ben")["id"])

    project = new_project(ben)
    pdf = upload(ben, project, 0.1).json()["id"]
    worker.drain()
    note = ben.post(f"/pdfs/{pdf}/annotations", json=anchors(pdf) | {"note": "n"}).json()["id"]
    ask = ben.post(f"/projects/{project}/asks", json={"q": "what?"}).json()
    schema_id = ben.post(f"/projects/{project}/schemas", json={"name": "S", "json": schema}).json()["id"]
    run = ben.post(f"/pdfs/{pdf}/extractions", json={"schema_id": schema_id}).json()["id"]
    wide = {"type": "object", "properties": {"total": {"type": "number", "description": "d" * 900}}}
    writes = {  # each saves something more
        "project": lambda: ben.post("/projects", json={"name": "Q"}),
        "project's name": lambda: ben.patch(f"/projects/{project}", json={"name": "P" * 200}),
        "document": lambda: upload(ben, project, 0.1),
        "document's name": lambda: ben.patch(f"/pdfs/{pdf}", json={"name": "d" * 200}),
        "note": lambda: ben.post(f"/pdfs/{pdf}/annotations", json=anchors(pdf) | {"note": "é" * 99}),
        "note's text": lambda: ben.patch(f"/annotations/{note}", json={"note": "é" * 999}),
        "question": lambda: ben.post(f"/projects/{project}/asks", json={"q": "and?", "session_id": ask["session_id"]}),
        "chat's name": lambda: ben.patch(f"/sessions/{ask['session_id']}", json={"title": "t" * 150}),
        "schema": lambda: ben.post(f"/projects/{project}/schemas", json={"name": "T", "json": schema}),
        "schema's fields": lambda: ben.put(f"/schemas/{schema_id}", json={"name": "S", "json": wide}),
        "value": lambda: ben.patch(f"/extractions/{run}/edits", json={"path": "total", "value": {"text": "9" * 99}}),
    }
    for what, write in writes.items():
        before = saved()
        monkeypatch.setattr(limits, "TEXT_MB", before / MB)  # full
        res = write()
        assert (res.status_code, saved()) == (429, before), what
        assert "Delete some to make room" in res.json()["detail"]
        monkeypatch.setattr(limits, "TEXT_MB", 50)
        assert write().status_code == 200 and saved() > before, what

    monkeypatch.setattr(limits, "TEXT_MB", 0)
    assert ana.post("/projects", json={"name": "P"}).status_code == 200  # no limit for who runs the server
    assert ben.delete(f"/annotations/{note}").status_code == 204  # deleting always works


def test_names_are_only_so_long(ben):
    project = new_project(ben)
    assert ben.post("/projects", json={"name": "x" * 256}).status_code == 422
    res = ben.post(f"/projects/{project}/pdfs", files={"file": ("x" * 400 + ".pdf", blank_pdf(1))}).json()
    assert len(res["name"]) == 255 and res["name"].endswith(".pdf")
