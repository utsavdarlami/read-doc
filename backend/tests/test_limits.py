"""What one user may ask of the server (app/limits.py)."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_app import blank_pdf

from app import limits, state
from app import main as api
from app.features.documents import convert
from app.limits import RateLimit


@pytest.fixture
def client(library):
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def project(client) -> str:
    return client.post("/projects", json={"name": "P"}).json()["id"]


def upload(c: TestClient, project: str, data: bytes):
    return c.post(f"/projects/{project}/pdfs", files={"file": ("x.pdf", data)})


def test_documents_over_the_page_limit_are_refused(client, project):
    assert upload(client, project, blank_pdf(limits.PAGES_MAX)).status_code == 200
    res = upload(client, project, blank_pdf(limits.PAGES_MAX + 1))
    assert (
        res.status_code == 413
        and f"{limits.PAGES_MAX + 1} pages; the most is {limits.PAGES_MAX}" in res.json()["detail"]
    )
    assert len(client.get(f"/projects/{project}/pdfs").json()) == 1


def test_files_over_the_size_limit_are_refused(client, project, monkeypatch):
    monkeypatch.setattr(limits, "UPLOAD_MB", 1)
    just_over = upload(client, project, b"%PDF-" + b"x" * limits.MB)  # within what the body may be, with the form
    far_over = upload(client, project, b"%PDF-" + b"x" * 3 * limits.MB)  # cut off while it arrives
    assert just_over.status_code == far_over.status_code == 413
    assert just_over.json() == far_over.json()


def test_large_bodies_are_cut_off_with_or_without_a_length(client):
    body = b'{"name": "' + b"x" * limits.JSON_MAX + b'"}'
    headers = {"Content-Type": "application/json", "Origin": "http://localhost:5173"}
    sized = client.post("/projects", content=body, headers=headers)
    chunked = client.post("/projects", content=iter([body[:1000], body[1000:]]), headers=headers)
    assert sized.status_code == chunked.status_code == 413
    assert sized.headers["access-control-allow-origin"] == "http://localhost:5173"  # so the app can read it


def test_images_that_unpack_to_too_many_pixels_are_refused(client, project, monkeypatch):
    monkeypatch.setattr(convert, "MAX_PIXELS", 99)
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "PNG")
    res = upload(client, project, buf.getvalue())
    assert res.status_code == 422 and "too large (10 × 10" in res.json()["detail"]


def test_one_user_has_two_documents_parsed_at_a_time(client, project, worker):
    ids = [upload(client, project, blank_pdf(1)).json()["id"] for _ in range(4)]
    assert state.pipe.scheduler.queue.count == limits.ACTIVE_MAX  # the other two wait
    worker.drain()
    assert all(client.get(f"/pdfs/{i}/blocks").json()["pdf"]["done"] == 1 for i in ids)


def test_a_failed_document_lets_the_next_one_start(client, project, worker):
    def crash(*_):
        raise RuntimeError("bad PDF")

    worker.convert = crash
    ids = [upload(client, project, blank_pdf(1)).json()["id"] for _ in range(4)]
    worker.drain()
    assert all(client.get(f"/pdfs/{i}/blocks").json()["pdf"]["error"] for i in ids)


def test_only_so_many_documents_can_wait(client, project, worker, monkeypatch):
    monkeypatch.setattr(limits, "UNFINISHED_MAX", 2)
    assert [upload(client, project, blank_pdf(1)).status_code for _ in range(3)] == [200, 200, 429]
    worker.drain()
    assert upload(client, project, blank_pdf(1)).status_code == 200


def test_work_on_the_gpu_is_rate_limited(client, project, worker, monkeypatch):
    monkeypatch.setattr(limits, "parses", RateLimit(2, 3600, "documents parsed in the last hour"))
    monkeypatch.setattr(limits, "searches", RateLimit(1, 60, "searches in the last minute"))
    pdf = upload(client, project, blank_pdf(1)).json()["id"]
    worker.drain()
    assert client.post(f"/pdfs/{pdf}/reparse").status_code == 200  # counts like an upload
    worker.drain()
    res = client.post(f"/pdfs/{pdf}/reparse")
    assert res.status_code == 429 and "Try again in 60 min" in res.json()["detail"] and res.headers["retry-after"]
    assert client.get(f"/projects/{project}/search", params={"q": "a"}).status_code == 200
    assert client.post(f"/projects/{project}/asks", json={"q": "a"}).status_code == 429  # one count for both


def test_each_user_has_their_own_rate():
    rate = RateLimit(1, 60, "searches")
    rate.use({"id": "ana"})
    rate.use({"id": "ben"})
