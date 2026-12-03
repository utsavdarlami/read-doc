"""How many pages a month each person may have processed (app/limits.py, `spend`), and changing it."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from test_accounts import people, signed_in  # noqa: F401 (a fixture)
from test_app import blank_pdf
from test_extract import new_schema
from test_people import person

from app import limits
from app.core.db import migrations


@pytest.fixture
def ana(people) -> TestClient:  # noqa: F811
    return signed_in("ana", "ana-password")


@pytest.fixture
def ben(people) -> TestClient:  # noqa: F811
    return signed_in("ben", "ben-password")


def new_project(c: TestClient) -> str:
    return c.post("/projects", json={"name": "P"}).json()["id"]


def upload(c: TestClient, project: str, pages: int):
    return c.post(f"/projects/{project}/pdfs", files={"file": ("a.pdf", blank_pdf(pages))})


def left(c: TestClient) -> int:
    p = c.get("/me/pages").json()
    return p["limit"] - p["used"]


def test_parsing_reparsing_and_extracting_use_pages_until_none_are_left(ben, worker):
    project = new_project(ben)
    assert left(ben) == limits.PAGES_MONTH == 50
    pdf = upload(ben, project, 20).json()["id"]
    worker.drain()
    assert left(ben) == 30
    assert ben.post(f"/pdfs/{pdf}/reparse").status_code == 200
    worker.drain()
    assert left(ben) == 10

    refused = [
        upload(ben, project, 11),
        ben.post(f"/pdfs/{pdf}/reparse"),
        ben.post(f"/pdfs/{pdf}/extractions", json={"schema_id": new_schema(ben, project)["id"]}),
    ]
    assert [r.status_code for r in refused] == [429, 429, 429]
    ends = limits.month_end()
    assert refused[0].json()["detail"] == (
        f"This needs 11 pages and you have 10 of your 50 left this month. You get 50 again on {ends:%B} {ends.day}."
    )
    # Nothing was started, kept or counted.
    (only,) = ben.get(f"/projects/{project}/pdfs").json()
    assert (only["id"], only["done"]) == (pdf, 20)
    assert ben.get(f"/pdfs/{pdf}/extractions").json() == []
    assert left(ben) == 10
    assert upload(ben, project, 10).status_code == 200  # exactly what's left
    assert left(ben) == 0


def test_a_failed_extraction_can_be_run_again_for_free(ben, worker, monkeypatch):
    project = new_project(ben)
    pdf = upload(ben, project, 5).json()["id"]
    worker.drain()
    run = {"schema_id": new_schema(ben, project)["id"]}

    def broken(rows, schema):
        raise RuntimeError("CUDA out of memory")

    with monkeypatch.context() as m:
        m.setattr(worker, "extract", broken)
        ben.post(f"/pdfs/{pdf}/extractions", json=run)
        worker.drain()
        wait_for(ben, pdf, "failed")
    assert left(ben) == 40
    assert ben.post(f"/pdfs/{pdf}/extractions", json=run).status_code == 200
    worker.drain()
    wait_for(ben, pdf, "done")
    assert left(ben) == 40
    ben.post(f"/pdfs/{pdf}/extractions", json=run)  # this one is a new run
    assert left(ben) == 35


def wait_for(c: TestClient, pdf: str, status: str) -> None:
    (e,) = c.get(f"/pdfs/{pdf}/extractions").json()
    assert e["status"] == status


def test_two_uploads_at_once_cant_both_take_the_last_pages(ben):
    project = new_project(ben)
    with ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(lambda _: upload(ben, project, 20).status_code, range(6)))
    assert sorted(codes) == [200, 200, 429, 429, 429, 429]
    assert left(ben) == 10


def test_pages_come_back_next_month_but_not_by_deleting(ben, library):
    project = new_project(ben)
    pdf = upload(ben, project, 50).json()["id"]
    ben.delete(f"/pdfs/{pdf}")
    assert left(ben) == 0
    with closing(library.connect()) as con, con:
        con.execute("UPDATE usage SET created = datetime('now', 'start of month', '-1 second')")
    assert left(ben) == 50


def test_an_admin_sets_anyones_limit_and_has_none_to_begin_with(ana, ben):
    assert ana.get("/me/pages").json()["limit"] is None
    assert upload(ana, new_project(ana), 60).status_code == 200
    b, project = person(ana, "ben")["id"], new_project(ben)

    def set_limit(limit):
        return ana.put(f"/users/{b}/page-limit", json={"limit": limit}).status_code

    assert upload(ben, project, 60).status_code == 429
    assert set_limit(100) == 204
    assert upload(ben, project, 60).status_code == 200
    assert set_limit(10) == 204  # below what they used already
    res = upload(ben, project, 1)
    assert res.status_code == 429 and "needs 1 page and you have 0 of your 10 left" in res.json()["detail"]
    assert set_limit(None) == 204
    assert upload(ben, project, 60).status_code == 200
    assert (person(ana, "ben")["pages"], person(ana, "ben")["page_limit"]) == (120, None)
    assert [set_limit(-1), set_limit("lots")] == [422, 422]
    assert ana.put(f"/users/{b}/page-limit", json={}).status_code == 422  # never unlimited by leaving it out
    assert ben.put(f"/users/{b}/page-limit", json={"limit": None}).status_code == 403


def test_an_admin_gives_someone_their_pages_again(ana, ben, library):
    b, a, project = person(ana, "ben")["id"], person(ana, "ana")["id"], new_project(ben)
    upload(ana, new_project(ana), 7)
    assert [upload(ben, project, n).status_code for n in (50, 1)] == [200, 429]
    for _ in "12":  # doing it twice gives no extra
        assert ana.post(f"/users/{b}/reset-pages").status_code == 204
        assert (left(ben), person(ana, "ben")["page_limit"]) == (50, 50)
    assert [upload(ben, project, n).status_code for n in (30, 21)] == [200, 429]
    assert left(ben) == 20
    assert person(ana, "ana")["pages"] == 7  # nobody else's
    assert ben.post(f"/users/{a}/reset-pages").status_code == 403
    assert ana.post("/users/nobody/reset-pages").status_code == 404
    with closing(library.connect()) as con:  # the record of the work stays
        rows = con.execute("SELECT kind, pages FROM usage WHERE user_id = ? ORDER BY rowid", (b,))
        assert [tuple(r) for r in rows] == [("parse", 50), ("reset", -50), ("parse", 30)]


def test_the_month_ends_on_the_first_of_the_next(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 31, 23, 59, tzinfo=tz)

    monkeypatch.setattr(limits, "datetime", Clock)
    assert f"{limits.month_end():%Y-%m-%d %H:%M}" == "2027-01-01 00:00"


def test_people_from_before_limits_get_the_usual_ones():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE users (id TEXT, admin INTEGER)")
    con.executemany("INSERT INTO users VALUES (?, ?)", [("ana", 1), ("ben", 0)])
    for _ in "12":  # runs on every start
        migrations.add_page_limit(con)
    assert con.execute("SELECT id, page_limit FROM users").fetchall() == [("ana", None), ("ben", 50)]
