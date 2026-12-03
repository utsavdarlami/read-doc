"""What an admin sees of people's use of the server, and shutting someone out."""

from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from test_accounts import ORIGIN, people, signed_in  # noqa: F401 (a fixture)
from test_app import blank_pdf

from app import main as api
from app import state
from app.core.http import ADMIN_HEADER, client_ip
from app.features.accounts import routes as auth
from app.features.accounts.security import Throttle


def from_(address: str, forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "headers": headers, "client": (address, 1234)})


@pytest.mark.parametrize(
    ("peer", "forwarded", "expected"),
    [
        ("172.19.0.6", "8.8.4.4, 172.19.0.1", "8.8.4.4"),  # through a tunnel and our proxies
        ("172.19.0.6", "6.6.6.6, 8.8.4.4, 172.19.0.1", "8.8.4.4"),  # 6.6.6.6: made up by the visitor
        ("172.19.0.6", "6.6.6.6, 2001:db8:1:2:aaaa::1, ::1", "2001:db8:1:2::/64"),
        ("172.19.0.6", "::ffff:8.8.4.4", "8.8.4.4"),
        ("172.19.0.6", "127.0.0.1, 172.19.0.1", "local"),
        ("172.19.0.6", None, "local"),
        ("172.19.0.6", "nonsense", "local"),
        ("8.8.4.4", None, "8.8.4.4"),
    ],
)
def test_client_ip_is_the_last_one_outside_our_network(peer, forwarded, expected):
    assert client_ip(from_(peer, forwarded)) == expected


def person(admin: TestClient, name: str) -> dict:
    return next(p for p in admin.get("/users").json() if p["name"] == name)


def test_admins_see_visits_and_pages_but_old_addresses_go(people, worker, library):  # noqa: F811
    ana, ben = signed_in("ana", "ana-password"), signed_in("ben", "ben-password")
    assert person(ana, "ben")["seen"] is None
    project = ben.post("/projects", json={"name": "P"}, headers={"X-Forwarded-For": "8.8.4.4"}).json()["id"]
    pdf = ben.post(f"/projects/{project}/pdfs", files={"file": ("a.pdf", blank_pdf(3))}).json()["id"]
    worker.drain()
    ben.post(f"/pdfs/{pdf}/reparse")
    worker.drain()
    b = person(ana, "ben")
    assert b["seen"] and {v["ip"] for v in b["visits"]} == {"8.8.4.4", "local"}
    assert b["pages"] == 6 and b["bytes"] == state.library.pdf_path(pdf).stat().st_size
    ben.delete(f"/pdfs/{pdf}")
    assert (person(ana, "ben")["pages"], person(ana, "ben")["bytes"]) == (6, 0)  # deleting doesn't undo the work

    with closing(library.connect()) as con, con:
        con.execute("UPDATE visits SET last = datetime('now', '-31 days')")
    assert person(ana, "ben")["visits"] == []
    with closing(library.connect()) as con:  # Ana's own visit, just now, cleared everyone's old ones
        assert [r["ip"] for r in con.execute("SELECT ip FROM visits")] == ["local"]
    assert ben.get("/users").status_code == 403


def test_a_suspended_person_is_shut_out_until_they_are_let_back_in(people, worker):  # noqa: F811
    ana, ben = signed_in("ana", "ana-password"), signed_in("ben", "ben-password")
    b = person(ana, "ben")["id"]
    token = ben.post("/me/tokens", json={"name": "t"}).json()["secret"]
    agent = TestClient(api.app, headers={"Authorization": f"Bearer {token}"})
    project = ben.post("/projects", json={"name": "P"}).json()["id"]
    ids = [ben.post(f"/projects/{project}/pdfs", files={"file": ("a.pdf", blank_pdf(1))}).json()["id"] for _ in "123"]
    assert state.pipe.scheduler.queue.count == 2

    assert ana.put(f"/users/{b}/suspended", json={"suspended": True}).status_code == 204
    assert person(ana, "ben")["suspended"]
    assert ben.get("/projects").status_code == agent.get("/projects").status_code == 401
    right, wrong = ({"login": "ben", "password": p} for p in ("ben-password", "not-it-at-all"))
    c = TestClient(api.app, headers=ORIGIN)
    assert c.post("/auth/login", json=right).status_code == 403
    assert c.post("/auth/login", json=wrong).status_code == 401  # no hint without the password
    state.pipe.scheduler.reconcile()
    assert state.pipe.scheduler.queue.count == 0  # their documents wait
    worker.drain()
    assert worker.calls == []

    assert ana.put(f"/users/{b}/suspended", json={"suspended": False}).status_code == 204
    state.pipe.scheduler.reconcile()
    worker.drain()
    assert [ben.get(f"/pdfs/{i}/blocks").json()["pdf"]["done"] for i in ids] == [1, 1, 1]
    assert agent.get("/projects").status_code == 200


def test_signing_someone_out_revokes_their_tokens_too(people):  # noqa: F811
    ana, ben = signed_in("ana", "ana-password"), signed_in("ben", "ben-password")
    token = ben.post("/me/tokens", json={"name": "t"}).json()["secret"]
    b, me = person(ana, "ben")["id"], ana.get("/me").json()["id"]
    assert ana.post(f"/users/{b}/sign-out").status_code == 204
    assert ben.get("/me").status_code == 401
    assert TestClient(api.app, headers={"Authorization": f"Bearer {token}"}).get("/me").status_code == 401
    signed_in("ben", "ben-password")
    assert ana.post(f"/users/{me}/sign-out").status_code == 409
    assert ana.put(f"/users/{me}/suspended", json={"suspended": True}).status_code == 409
    assert ana.delete(f"/users/{b}").status_code == 204  # their visits and usage go with them


def test_guessing_locks_out_the_guesser_not_the_person(people, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth, "throttle_ip", Throttle(limit=5))
    c = TestClient(api.app, headers=ORIGIN)

    def guess(login: str, ip: str, password: str = "nope-nope-nope") -> int:
        return c.post(
            "/auth/login", json={"login": login, "password": password}, headers={"X-Forwarded-For": ip}
        ).status_code

    assert [guess("ben", "8.8.4.4") for _ in range(4)] == [401, 401, 401, 429]
    assert guess("ben", "9.9.9.9", "ben-password") == 200  # Ben, somewhere else
    assert [guess(n, "8.8.4.4") for n in ("ana", "cy", "dee")] == [401, 401, 429]  # five from one address


def test_the_server_is_managed_only_through_the_admin_site(people):  # noqa: F811
    ana = signed_in("ana", "ana-password")
    b = person(ana, "ben")["id"]
    del ana.headers[ADMIN_HEADER]  # the app's public address: frontend/Caddyfile strips it
    assert ana.get("/projects").status_code == 200
    for method, path in (
        ("GET", "/users"),
        ("POST", "/users"),
        ("PUT", f"/users/{b}/password"),
        ("PUT", f"/users/{b}/suspended"),
        ("PUT", f"/users/{b}/page-limit"),
        ("PUT", f"/users/{b}/storage-limit"),
        ("POST", f"/users/{b}/reset-pages"),
        ("POST", f"/users/{b}/sign-out"),
        ("DELETE", f"/users/{b}"),
        ("GET", "/guests"),
        ("PUT", "/guests"),
        ("GET", "/status"),
    ):
        assert ana.request(method, path).status_code == 404, path

    site = TestClient(api.app, headers=ORIGIN | {ADMIN_HEADER: "1"})
    assert site.post("/auth/login", json={"login": "ben", "password": "ben-password"}).status_code == 403
    assert "dr_session" not in site.cookies
    assert site.post("/auth/login", json={"login": "ana", "password": "ana-password"}).status_code == 200


def test_people_delete_their_own_account_with_their_password(people, worker, library):  # noqa: F811
    ana, ben = signed_in("ana", "ana-password"), signed_in("ben", "ben-password")
    token = ben.post("/me/tokens", json={"name": "t"}).json()["secret"]
    project = ben.post("/projects", json={"name": "P"}).json()["id"]
    pdf = ben.post(f"/projects/{project}/pdfs", files={"file": ("a.pdf", blank_pdf(2))}).json()["id"]
    worker.drain()
    agent = TestClient(api.app, headers={"Authorization": f"Bearer {token}"})

    def leave(c, password):
        return c.post("/me/delete", json={"password": password})

    assert leave(ana, "ana-password").status_code == 409  # she runs the server
    assert leave(agent, "").status_code == 422
    assert leave(ben, "not-it-at-all").status_code == 422
    assert ben.get(f"/pdfs/{pdf}/file").status_code == 200
    res = leave(ben, "ben-password")
    assert res.status_code == 204 and "dr_session" not in ben.cookies
    assert ben.get("/me").status_code == agent.get("/me").status_code == 401
    assert "ben" not in [p["name"] for p in ana.get("/users").json()]
    assert not state.library.pdf_path(pdf).exists()
    with closing(library.connect()) as con:
        for table in ("pdfs", "blocks", "chunks", "usage"):
            assert con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert {r[0] for r in con.execute("SELECT user_id FROM visits")} == {people[0]["id"]}


def test_nobody_guesses_the_password_by_deleting(people):  # noqa: F811
    ben = signed_in("ben", "ben-password")
    codes = [ben.post("/me/delete", json={"password": p}).status_code for p in ("a", "b", "c", "ben-password")]
    assert codes == [422, 422, 422, 429]
