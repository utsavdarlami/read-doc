"""How much space one user's files may take (app/limits.py, make_room)."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_accounts import people, signed_in  # noqa: F401 (a fixture)
from test_app import blank_pdf
from test_people import person

from app import limits, state
from app.core.db import migrations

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
