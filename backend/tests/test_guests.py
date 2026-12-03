"""Visitors who make themselves a guest account, the sample documents they start with, and how it ends."""

import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_accounts import ORIGIN, people, signed_in  # noqa: F401 (a fixture)
from test_extract import new_schema
from test_pages import left, new_project, upload
from test_people import person

from app import limits, state
from app import main as api
from app.features.accounts import cli, guests
from app.limits import HOUR, RateLimit

PASSWORD = "guest-password"


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    monkeypatch.setattr(limits, "new_guests", RateLimit(3, 24 * HOUR, "guest accounts from your network today"))
    monkeypatch.setattr(limits, "guest_tries", RateLimit(30, HOUR, "tries in the last hour"))


@pytest.fixture
def ana(people) -> TestClient:  # noqa: F811
    """An admin, who lets guests in."""
    c = signed_in("ana", "ana-password")
    assert c.put("/guests", json={"open": True}).status_code == 200
    return c


def join(name: str, ip: str = "8.8.4.4", password: str = PASSWORD):
    c = TestClient(api.app, headers=ORIGIN)
    return c, c.post("/auth/guest", json={"name": name, "password": password}, headers={"X-Forwarded-For": ip})


def guest(name: str, ip: str = "8.8.4.4") -> TestClient:
    c, res = join(name, ip)
    assert res.status_code == 200, res.text
    return c


def documents(c: TestClient) -> list[dict]:
    return [d for p in c.get("/projects").json() for d in c.get(f"/projects/{p['id']}/pdfs").json()]


def files() -> set[str]:
    return {f.stem for f in state.library.pdf_path("x").parent.iterdir()}


@pytest.fixture
def sample(ana, worker) -> str:
    """One of Ana's documents, made a sample, with a note, a question and an extraction of hers; beside it, one that
    isn't a sample."""
    project = new_project(ana)
    pdf = upload(ana, project, 2).json()["id"]
    private = upload(ana, project, 1).json()["id"]
    worker.drain()
    block = ana.get(f"/pdfs/{pdf}/blocks").json()["blocks"][0]
    note = {"kind": "highlight", "color": "yellow", "note": "ana's secret", "quote": "x"}
    anchors = [{"page": 1, "block_id": block["id"], "rects": [[0, 0, 1, 1]]}]
    assert ana.post(f"/pdfs/{pdf}/annotations", json=note | {"anchors": anchors}).status_code == 200
    assert ana.post(f"/projects/{project}/asks", json={"q": "ana's question"}).status_code == 200
    ana.post(f"/pdfs/{pdf}/extractions", json={"schema_id": new_schema(ana, project)["id"]})
    worker.drain()
    assert private
    cli.samples("Bills", [pdf])
    return pdf


def test_guests_are_let_in_only_while_an_admin_says_so(people):  # noqa: F811
    ana, visitor = signed_in("ana", "ana-password"), TestClient(api.app)
    assert visitor.get("/auth/guest").json() == {"open": False, "days": 7, "pages": 20, "samples": 0}
    assert join("gus")[1].status_code == 403
    assert signed_in("ben", "ben-password").put("/guests", json={"open": True}).status_code == 403
    assert ana.put("/guests", json={"open": True}).json()["open"] is True
    assert visitor.get("/auth/guest").json()["open"] is True
    gus = guest("gus")
    assert ana.put("/guests", json={"open": False}).json()["guests"] == 1
    assert join("gil")[1].status_code == 403
    assert gus.get("/projects").json() == []  # no samples, no project; and those already here stay


def test_a_guest_signs_in_again_with_the_name_and_password_they_chose(ana):
    guest("gus")
    gus = signed_in("gus", PASSWORD)
    me = gus.get("/me").json()
    assert (me["name"], me["admin"], me["guest_until"] > me["created"]) == ("gus", False, True)
    assert gus.post("/me/tokens", json={"name": "t"}).status_code == 403
    assert gus.get("/users").status_code == gus.put("/guests", json={"open": True}).status_code == 403
    assert join("GUS")[1].status_code == join("ana")[1].status_code == 409
    assert [join("g", password=PASSWORD)[1].status_code, join("gil", password="short")[1].status_code] == [422, 422]
    res = TestClient(api.app, headers={"Origin": "https://evil.example"}).post(
        "/auth/guest", json={"name": "gil", "password": PASSWORD}
    )
    assert res.status_code == 403


def test_each_guest_gets_copies_of_the_samples_and_nothing_else_of_anyones(ana, sample, worker):
    worker.calls.clear()
    gus, gil = guest("gus"), guest("gil")
    (mine,), (theirs,) = documents(gus), documents(gil)
    assert len({sample, mine["id"], theirs["id"]}) == 3
    assert (mine["name"], mine["done"], mine["pages"]) == ("a.pdf", 2, 2)
    assert [p["name"] for p in gus.get("/projects").json()] == ["Bills"]
    assert gus.get(f"/pdfs/{mine['id']}/file").content == ana.get(f"/pdfs/{sample}/file").content

    # The same blocks, under the copy's own ids.
    def blocks(c, pdf):
        return [b | {"id": b["id"].removeprefix(pdf)} for b in c.get(f"/pdfs/{pdf}/blocks").json()["blocks"]]

    assert blocks(gus, mine["id"]) == blocks(ana, sample) != []
    found = gus.get(f"/projects/{mine['project_id']}/search", params={"q": "text"}).json()
    assert found["unindexed"] == [] and sample not in json.dumps(found)
    worker.drain()
    assert worker.calls == []  # nothing was parsed again
    assert left(gus) == limits.GUEST_PAGES  # nor counted

    # Nothing of Ana's came along, and neither she nor another guest can be reached.
    assert gus.get(f"/pdfs/{mine['id']}/annotations").json() == []
    assert gus.get(f"/pdfs/{mine['id']}/extractions").json() == []
    assert gus.get(f"/projects/{mine['project_id']}/sessions").json() == []
    assert gus.get(f"/projects/{mine['project_id']}/schemas").json() == []
    for other in (sample, theirs["id"]):
        for path in ("file", "blocks", "annotations", "extractions"):
            assert gus.get(f"/pdfs/{other}/{path}").status_code == 404


def test_samples_go_in_the_projects_they_were_set_for(ana, sample, worker):
    project = new_project(ana)
    papers = [upload(ana, project, n).json()["id"] for n in (3, 4)]
    worker.drain()
    cli.samples("Papers", papers)

    def library(c):
        return {
            p["name"]: [d["pages"] for d in c.get(f"/projects/{p['id']}/pdfs").json()]
            for p in c.get("/projects").json()
        }

    assert library(guest("gus")) == {"Bills": [2], "Papers": [3, 4]}
    cli.samples("Papers", [sample, papers[1]])  # replaces those, and takes one from Bills
    assert library(guest("gil")) == {"Papers": [2, 4]}
    cli.samples("Papers", [])
    assert library(guest("gem")) == {}


def test_samples_come_with_the_example_schema_that_fits(ana, sample, worker):
    project = new_project(ana)
    others = [upload(ana, project, n).json()["id"] for n in (3, 4, 5)]
    worker.drain()
    cli.samples("Bills", [f"{sample}=receipt", f"{others[0]}=w2", f"{others[1]}=receipt", others[2]])
    gus, gil = guest("gus"), guest("gil")
    (bills,) = gus.get("/projects").json()
    schemas = {s["id"]: s for s in gus.get(f"/projects/{bills['id']}/schemas").json()}
    assert [s["name"] for s in schemas.values()] == ["Receipt", "W-2"]  # once each, and none of Ana's own
    docs = documents(gus)
    assert [schemas[d["schema_id"]]["name"] if d["schema_id"] else None for d in docs] == [
        "Receipt",
        "W-2",
        "Receipt",
        None,
    ]
    assert not {d["schema_id"] for d in documents(gil)} & set(schemas)  # each guest has their own
    assert gus.post(f"/pdfs/{docs[0]['id']}/extractions", json={"schema_id": docs[0]["schema_id"]}).status_code == 200
    assert gus.delete(f"/schemas/{docs[0]['schema_id']}").status_code == 204
    assert [bool(d["schema_id"]) for d in documents(gus)] == [False, True, False, False]
    with pytest.raises(SystemExit, match="no example schema tax"):
        cli.samples("Bills", [f"{sample}=tax"])


def test_a_copy_and_its_sample_dont_depend_on_each_other(ana, sample):
    gus, gil = guest("gus"), guest("gil")
    (mine,), (theirs,) = documents(gus), documents(gil)
    assert gus.delete(f"/pdfs/{mine['id']}").status_code == 204
    assert ana.get(f"/pdfs/{sample}/file").status_code == gil.get(f"/pdfs/{theirs['id']}/file").status_code == 200
    assert ana.delete(f"/pdfs/{sample}").status_code == 204
    assert gil.get(f"/pdfs/{theirs['id']}/file").status_code == 200
    assert TestClient(api.app).get("/auth/guest").json()["samples"] == 0
    assert documents(guest("gem")) == []


def test_a_failed_copy_leaves_nothing_behind(ana, sample, library):
    second = upload(ana, new_project(ana), 1).json()["id"]
    with closing(library.connect()) as con, con:
        con.execute("UPDATE pdfs SET done = pages")
        con.execute("INSERT INTO samples (pdf_id) VALUES (?)", (second,))
        con.execute(
            "INSERT INTO chunks (pdf_id, page, top, block_ids, text, hash, model, vec) VALUES (?, 1, 0, '[]', '', '', '', '')",
            (second,),
        )
    state.library.pdf_path(second).unlink()
    before = files()
    assert join("gus")[1].status_code == 500  # the first sample was copied by then
    assert files() == before
    assert [p["name"] for p in ana.get("/users").json()] == ["tester", "ana", "ben"]


def test_a_guest_has_their_pages_once_and_all_guests_share_a_day(ana, library, monkeypatch):
    gus = guest("gus")
    project = new_project(gus)
    assert [upload(gus, project, n).status_code for n in (15, 6)] == [200, 429]
    assert "You get" not in upload(gus, project, 6).json()["detail"]
    assert gus.get("/me/pages").json() == {"used": 15, "limit": 20, "resets": None}
    with closing(library.connect()) as con, con:
        con.execute("UPDATE usage SET created = datetime('now', 'start of month', '-1 second')")
    assert left(gus) == 5  # a new month gives a guest nothing
    assert person(ana, "gus")["pages"] == 15

    monkeypatch.setattr(limits, "GUESTS_PAGES_DAY", 20)
    gil, gem = guest("gil"), guest("gem")
    assert upload(gil, new_project(gil), 15).status_code == 200
    ana.post(f"/users/{person(ana, 'gil')['id']}/reset-pages")  # gives them pages, not the server a lighter day
    assert left(gil) == 20
    refused = upload(gem, new_project(gem), 6)
    assert refused.status_code == 429 and "today" in refused.json()["detail"]
    assert left(gem) == 20
    assert upload(gem, new_project(gem), 5).status_code == 200
    assert upload(ana, new_project(ana), 30).status_code == 200  # only guests share it
    assert ana.get("/guests").json()["pages_today"] == 20


def test_one_address_makes_three_guests_a_day_and_there_is_room_for_so_many(ana, monkeypatch):
    assert [join(n)[1].status_code for n in ("g1", "g2", "g2", "g3", "g4")] == [200, 200, 409, 200, 429]
    assert "Try again in 24 hours" in join("g4")[1].json()["detail"]
    assert join("g4", ip="9.9.9.9")[1].status_code == 200
    monkeypatch.setattr(limits, "GUESTS_MAX", 4)
    assert join("g5", ip="9.9.9.8")[1].status_code == 429


def test_a_guest_and_their_library_are_gone_when_their_time_is_up(ana, sample, library):
    gus = guest("gus")
    guest("gil")
    kept = files() - {documents(gus)[0]["id"]}
    upload(gus, new_project(gus), 1)
    with closing(library.connect()) as con, con:
        con.execute("UPDATE users SET guest_until = datetime('now', '-1 second') WHERE name = 'gus'")
    assert gus.get("/projects").status_code == 401  # at once, before the sweep
    c = TestClient(api.app, headers=ORIGIN)
    assert c.post("/auth/login", json={"login": "gus", "password": PASSWORD}).status_code == 403
    guests.sweep()
    assert [p["name"] for p in ana.get("/users").json()] == ["tester", "ana", "ben", "gil"]
    assert files() == kept
    assert join("gus", ip="9.9.9.9")[1].status_code == 200  # the name is free again
