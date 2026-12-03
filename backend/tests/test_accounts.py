"""Signing in for real (the `library` fixture's stand-in user is switched off here): sessions, access tokens, each
user seeing only their own library, and what only an admin may do."""

from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_app import blank_pdf

from app import main as api
from app.access import current_user
from app.core.http import ADMIN_HEADER
from app.features.accounts import routes as auth
from app.features.accounts.repo import UserRepo
from app.features.accounts.security import Throttle, hash_password

ORIGIN = {"Origin": "http://testserver"}  # what a browser sends from the app's own page


@pytest.fixture
def people(library, monkeypatch):
    """Ana (an admin) and Ben, with real passwords, and no stand-in user."""
    api.app.dependency_overrides.pop(current_user, None)
    monkeypatch.setattr(auth, "throttle", Throttle(limit=3))
    with closing(library.connect()) as con, con:
        ana = UserRepo(con).create("ana", "ana@example.com", hash_password("ana-password"), admin=True)
        ben = UserRepo(con).create("ben", "Ben@Example.com", hash_password("ben-password"))
    with TestClient(api.app):  # runs startup (the pipeline) for the clients the test makes
        yield ana, ben


def signed_in(login: str, password: str) -> TestClient:
    c = TestClient(api.app, headers=ORIGIN)
    res = c.post("/auth/login", json={"login": login, "password": password})
    assert res.status_code == 200, res.text
    c.headers[ADMIN_HEADER] = "1"  # as through the admin site; test_people.py has what happens without it
    return c


def test_nothing_without_signing_in(people):
    c = TestClient(api.app)
    assert c.get("/health").status_code == 200
    for path in ("/projects", "/me", "/me/tokens", "/users", "/status", "/projects/x/pdfs", "/pdfs/x/blocks"):
        assert c.get(path).status_code == 401, path
    assert c.get("/projects", headers={"Authorization": "Bearer drt_made-up"}).status_code == 401


def test_sign_in_by_name_or_email_and_out(people):
    c = signed_in("BEN@example.com", "ben-password")  # email, any case
    cookie = c.cookies.get("dr_session")
    assert cookie.startswith("drs_")
    me = c.get("/me").json()
    assert (me["name"], me["admin"]) == ("ben", False) and "password" not in me
    assert c.post("/auth/logout").status_code == 204
    assert c.get("/me").status_code == 401
    assert TestClient(api.app, cookies={"dr_session": cookie}).get("/me").status_code == 401  # the session is gone
    assert signed_in("ana", "ana-password").get("/me").json()["admin"] is True


def test_wrong_passwords_are_throttled(people):
    c = TestClient(api.app, headers=ORIGIN)
    for _ in range(3):
        assert c.post("/auth/login", json={"login": "ben", "password": "nope-nope-nope"}).status_code == 401
    res = c.post("/auth/login", json={"login": "ben", "password": "ben-password"})
    assert res.status_code == 429 and "Try again" in res.json()["detail"]
    assert c.post("/auth/login", json={"login": "nobody", "password": "x"}).status_code == 401  # no hint who exists


def test_changes_from_another_site_are_refused(people):
    c = signed_in("ben", "ben-password")
    evil = {"Origin": "https://evil.example"}
    assert c.post("/projects", json={"name": "P"}, headers=evil).status_code == 403
    assert c.get("/projects", headers=evil).status_code == 200  # reading is harmless: CORS keeps the answer from it
    assert c.post("/projects", json={"name": "P"}, headers={"Origin": "http://localhost:5173"}).status_code == 200
    login = {"login": "ben", "password": "ben-password"}
    assert TestClient(api.app).post("/auth/login", json=login, headers=evil).status_code == 403


def test_each_user_sees_only_their_own_library(people, worker):
    ana, ben = signed_in("ana", "ana-password"), signed_in("ben", "ben-password")
    project = ana.post("/projects", json={"name": "Ana's"}).json()
    pdf = ana.post(f"/projects/{project['id']}/pdfs", files={"file": ("a.pdf", blank_pdf(1))}).json()
    worker.drain()
    mark = ana.post(f"/pdfs/{pdf['id']}/annotations", json={"anchors": [{"page": 1, "rects": [[0, 0, 1, 1]]}]}).json()
    ask = ana.post(f"/projects/{project['id']}/asks", json={"q": "title"}).json()
    schema = ana.post(
        f"/projects/{project['id']}/schemas",
        json={"name": "S", "json": {"type": "object", "properties": {"store": {"type": "string"}}}},
    ).json()

    assert ben.get("/projects").json() == []
    p, d = project["id"], pdf["id"]
    for path in (
        f"/projects/{p}/pdfs",
        f"/projects/{p}/sessions",
        f"/projects/{p}/schemas",
        f"/projects/{p}/search?q=title",
        f"/pdfs/{d}/blocks",
        f"/pdfs/{d}/file",
        f"/pdfs/{d}/annotations",
        f"/pdfs/{d}/extractions",
        f"/sessions/{ask['session_id']}/asks",
        f"/schemas/{schema['id']}/extractions",
    ):
        assert ben.get(path).status_code == 404, path  # the same answer as for something that doesn't exist
    assert ben.patch(f"/projects/{p}", json={"name": "Mine"}).status_code == 404
    assert ben.post(f"/projects/{p}/pdfs", files={"file": ("b.pdf", blank_pdf(1))}).status_code == 404
    assert ben.patch(f"/annotations/{mark['id']}", json={"note": "hi"}).status_code == 404
    assert ben.delete(f"/annotations/{mark['id']}").status_code == 404
    assert ben.post(f"/asks/{ask['id']}/rerun").status_code == 404
    assert ben.delete(f"/schemas/{schema['id']}").status_code == 404
    assert ben.delete(f"/pdfs/{d}").status_code == 404
    assert ben.delete(f"/projects/{p}").status_code == 404

    # Ben's own project can't reach into Ana's either.
    mine = ben.post("/projects", json={"name": "Ben's"}).json()["id"]
    assert ben.post(f"/projects/{mine}/search", json={"q": "title", "pdf_id": d}).status_code == 404
    assert ben.post(f"/projects/{mine}/asks", json={"q": "t", "pdf_id": d}).status_code == 404
    assert ben.post(f"/projects/{mine}/asks", json={"q": "t", "session_id": ask["session_id"]}).status_code == 404

    assert [x["name"] for x in ana.get("/projects").json()] == ["Ana's"]
    assert ana.get(f"/pdfs/{d}/annotations").json()[0]["id"] == mark["id"]


def test_access_tokens_act_as_their_user_until_revoked(people):
    ben = signed_in("ben", "ben-password")
    ben.post("/projects", json={"name": "P"})
    made = ben.post("/me/tokens", json={"name": "Claude Code"}).json()
    assert made["secret"].startswith("drt_") and made["name"] == "Claude Code"
    agent = TestClient(api.app, headers={"Authorization": f"Bearer {made['secret']}"})
    assert [p["name"] for p in agent.get("/projects").json()] == ["P"]
    assert agent.post("/projects", json={"name": "Q"}, headers={"Origin": "https://anywhere"}).status_code == 200
    [listed] = ben.get("/me/tokens").json()
    assert "secret" not in listed and listed["used"] is not None

    ana = signed_in("ana", "ana-password")
    assert ana.delete(f"/me/tokens/{made['id']}").status_code == 404  # not hers
    assert ben.delete(f"/me/tokens/{made['id']}").status_code == 204
    assert agent.get("/projects").status_code == 401


def test_changing_a_password_signs_out_other_sessions(people):
    here, there = signed_in("ben", "ben-password"), signed_in("ben", "ben-password")
    wrong = here.put("/me/password", json={"current": "nope", "new": "a-new-password"})
    assert wrong.status_code == 422
    assert here.put("/me/password", json={"current": "ben-password", "new": "a-new-password"}).status_code == 204
    assert here.get("/me").status_code == 200 and there.get("/me").status_code == 401
    signed_in("ben", "a-new-password")
    short = here.put("/me/password", json={"current": "a-new-password", "new": "short"})
    assert short.status_code == 422


def test_only_admins_manage_people(people, worker):
    ana, ben = signed_in("ana", "ana-password"), signed_in("ben", "ben-password")
    assert ben.get("/users").status_code == 403 and ben.get("/status").status_code == 403
    assert ben.post("/users", json={"name": "cy", "email": "c@x.io", "password": "cy-password"}).status_code == 403
    assert ana.get("/status").status_code == 200

    cy = ana.post("/users", json={"name": "cy", "email": "cy@example.com", "password": "cy-password"}).json()
    assert cy["admin"] is False and "password" not in cy
    assert ana.post("/users", json={"name": "CY", "email": "z@x.io", "password": "x" * 12}).status_code == 409
    assert ana.post("/users", json={"name": "dee", "email": "ana@EXAMPLE.com", "password": "x" * 12}).status_code == 409
    assert ana.post("/users", json={"name": "a b", "email": "q@x.io", "password": "x" * 12}).status_code == 422
    assert ana.post("/users", json={"name": "dee", "email": "nope", "password": "x" * 12}).status_code == 422

    c = signed_in("cy", "cy-password")
    project = c.post("/projects", json={"name": "Cy's"}).json()
    c.post(f"/projects/{project['id']}/pdfs", files={"file": ("a.pdf", blank_pdf(1))})
    worker.drain()
    assert {u["name"]: u["documents"] for u in ana.get("/users").json()} == {"tester": 0, "ana": 0, "ben": 0, "cy": 1}

    assert ana.put(f"/users/{cy['id']}/password", json={"password": "reset-password"}).status_code == 204
    assert c.get("/me").status_code == 401  # signed out by the reset
    signed_in("cy", "reset-password")

    me = ana.get("/me").json()
    assert ana.delete(f"/users/{me['id']}").status_code == 409
    assert ana.delete(f"/users/{cy['id']}").status_code == 204
    assert [u["name"] for u in ana.get("/users").json()] == ["tester", "ana", "ben"]  # tester: the fixture's
    assert (
        TestClient(api.app).post("/auth/login", json={"login": "cy", "password": "reset-password"}).status_code == 401
    )


def test_the_first_admin_takes_projects_without_an_owner(library):
    with closing(library.connect()) as con, con:
        con.execute("INSERT INTO projects (id, name) VALUES ('oldproject', 'From before accounts')")
        UserRepo(con).create("someone", "s@example.com", "x")
        assert con.execute("SELECT user_id FROM projects WHERE id = 'oldproject'").fetchone()[0] is None
        boss = UserRepo(con).create("boss", "b@example.com", "x", admin=True)
        assert con.execute("SELECT user_id FROM projects WHERE id = 'oldproject'").fetchone()[0] == boss["id"]
