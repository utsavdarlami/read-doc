"""The MCP tools against the real API (in-process), with a fake embedder from test_app."""

import asyncio

import numpy as np
import pytest
from conftest import InlinePipeline
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from test_app import block, seed

import mcp_server as tools
from app import main as api
from app import state
from app.features.annotations.repo import AnnotationRepo


@pytest.fixture
def lib(library, monkeypatch):
    p, d = seed(
        library,
        "Vis",
        "Vistribute.pdf",
        [
            block("P:1:0", "page_header", "CHI 2019"),
            block("P:1:1", "title", "Vistribute"),
            block("P:1:2", "text", "We distribute views across devices."),
            block("P:2:0", "section_header", "Study", page=2),
            block("P:2:1", "text", "Participants arranged layouts.", page=2),
            block("P:2:2", "caption", "Figure 2: Layouts.", page=2),
        ],
    )
    with library.connect() as con:
        AnnotationRepo(con).create(
            d,
            {
                "kind": "highlight",
                "color": "green",
                "note": "key claim",
                "quote": "We distribute views",
                "anchors": [{"page": 1, "block_id": f"{d}:1:2", "rects": [[0, 0.1, 1, 0.2]]}],
            },
        )
    with TestClient(api.app) as c:
        monkeypatch.setattr(tools, "client", c)
        monkeypatch.setattr(tools, "TOKEN", "drt_test")  # the backend's user is the fixture's, whatever the token
        yield p, d


def test_list_outline_and_read_in_parts(lib):
    _, d = lib
    assert f"doc {d}: Vistribute.pdf (2 pages, segmented)" in tools.list_documents()
    assert tools.outline(d).splitlines()[1:] == [f"p1 [{d}:1:1] Vistribute", f"p2 [{d}:2:0] Study"]

    first = tools.read(d, max_chars=40)
    assert "CHI 2019" not in first  # page header left out
    assert first.splitlines()[1:3] == ["--- page 1 ---", f"[{d}:1:1] (title) Vistribute"]
    nxt = first.splitlines()[-1].split("start=")[1].strip("']")
    rest = tools.read(d, start=nxt)
    assert f"[{d}:2:2] (caption) Figure 2: Layouts." in rest and rest.endswith("[end of document]")
    with pytest.raises(ToolError):
        tools.read(d, start="9:9:9")


def test_get_blocks_with_context(lib):
    _, d = lib
    assert tools.get_blocks([f"{d}:2:1"], context=1).splitlines()[1:] == [
        f"[{d}:2:0] (section_header) Study",
        f"[{d}:2:1] Participants arranged layouts.",
        f"[{d}:2:2] (caption) Figure 2: Layouts.",
    ]
    with pytest.raises(ToolError):
        tools.get_blocks(["nonsense"])
    with pytest.raises(ToolError):
        tools.get_blocks([f"{d}:7:7"])


def test_search_and_notes(lib):
    p, d = lib
    out = tools.search("participants layouts", p)
    assert out.startswith(f"#1 Vistribute.pdf (doc {d}), p2, blocks {d}:2:0, {d}:2:1, {d}:2:2\nsection: Study\n")
    assert "Ranking took too long" in out  # no rerank worker in tests unless one is patched in
    with pytest.raises(ToolError, match="no such project"):
        tools.search("x", "nosuchproj")
    with state.library.connect() as con:
        [mark] = AnnotationRepo(con).list(d)
    expected = (
        f"#{mark['id']} Vistribute.pdf (doc {d}), p1, green highlight on {d}:1:2\n"
        "  quote: We distribute views\n  note: key claim"
    )
    assert tools.notes(project_id=p) == expected == tools.notes(doc_id=d, color="green", with_text_only=True)
    assert tools.notes(doc_id=d, color="pink") == "No matching notes."
    assert tools.notes(project_id=p, contains="KEY") == expected == tools.notes(doc_id=d, contains="distribute")
    assert tools.notes(project_id=p, contains="tablets") == "No matching notes."
    with pytest.raises(ToolError):
        tools.notes()


def test_search_shows_relevance(lib, monkeypatch):
    p, _ = lib
    monkeypatch.setattr(
        InlinePipeline,
        "rerank",
        lambda self, q, passages: np.array([0.8 if "layouts" in t else 0.1 for t in passages], np.float32),
    )
    out = tools.search("participants layouts", p)
    assert out.splitlines()[0].endswith(", relevance 0.80")
    assert "1 weaker match(es) scored below 0.5" in out and "Ranking took too long" not in out


def test_similar_leaves_out_the_blocks_given(lib):
    _, d = lib
    _, e = seed(
        state.library,
        "Vis",
        "Other.pdf",
        [block("P:1:0", "section_header", "Method"), block("P:1:1", "text", "Participants arranged layouts.")],
    )
    out = tools.similar([f"{d}:2:1"])
    assert out.startswith(f"#1 Other.pdf (doc {e}), p1, blocks {e}:1:0, {e}:1:1")
    assert f"(doc {d})" not in out  # scope "others": not the same document
    assert f"(doc {d})" in tools.similar([f"{e}:1:1"], scope="project")
    assert f"{d}:2:1" not in tools.similar([f"{d}:2:1"], scope="document")
    for bad in ([], [f"{d}:2:1", f"{e}:1:1"], [f"{d}:9:9"], ["nonsense"]):
        with pytest.raises(ToolError):
            tools.similar(bad)
    with pytest.raises(ToolError, match="scope"):
        tools.similar([f"{d}:2:1"], scope="everywhere")


def test_chats_list_and_read(lib):
    p, d = lib
    assert tools.chats(p) == "No chats in this project."
    asked = tools.client.post(f"/projects/{p}/asks", json={"q": "participants layouts", "pdf_id": d}).json()
    chat = asked["session_id"]
    assert tools.chats(p).startswith(f"chat {chat}: participants layouts (1 question, last ")
    out = tools.chats(p, chat)
    assert out.startswith(f"Q: participants layouts  (in Vistribute.pdf (doc {d}), searched ")
    assert f"#1 Vistribute.pdf (doc {d}), p2" in out and "section: Study" in out
    with pytest.raises(ToolError, match="not in project"):
        tools.chats(999, chat)
    with pytest.raises(ToolError):
        tools.chats(p, "no-such-chat")


def test_annotate_edit_and_delete(lib):
    _, d = lib
    out = tools.annotate([f"{d}:2:2", f"{d}:2:1"], note="the method", color="blue")
    n = out.split()[1].removeprefix("#")
    assert out.startswith(f"Added #{n} Vistribute.pdf (doc {d}), p2, blue highlight on {d}:2:1, {d}:2:2")
    assert "quote: Participants arranged layouts. Figure 2: Layouts." in out
    with state.library.connect() as con:
        made = AnnotationRepo(con).get(n)
    assert made["anchors"][0]["rects"][0] == pytest.approx([0, 0.1, 1, 0.15]) and made["note"] == "the method"
    assert f"#{n} " in tools.notes(doc_id=d, color="blue")

    assert tools.edit_annotation(n, note="revised", kind="underline").startswith(f"Updated #{n} p2, blue underline")
    assert "note: revised" in tools.notes(doc_id=d, color="blue")
    assert tools.delete_annotation(n) == f"Deleted annotation #{n}."
    assert tools.notes(doc_id=d, color="blue") == "No matching notes."

    for bad in ([], ["nonsense"], [f"{d}:1:2", "otherdoc:1:1"], [f"{d}:9:9"], ["Bad Id:1:1"]):
        with pytest.raises(ToolError):
            tools.annotate(bad)
    with pytest.raises(ToolError, match="color"):
        tools.annotate([f"{d}:1:2"], color="red")
    with pytest.raises(ToolError):
        tools.edit_annotation(n)
    with pytest.raises(ToolError, match="no such annotation"):
        tools.edit_annotation(n, note="x")
    with pytest.raises(ToolError, match="no such annotation"):
        tools.delete_annotation(n)


def test_tools_are_registered(lib):
    _, d = lib
    listed = {t.name: t for t in asyncio.run(tools.server.list_tools())}
    writes = {"annotate", "edit_annotation", "delete_annotation"}
    assert (
        set(listed)
        == {"list_documents", "outline", "read", "get_blocks", "search", "similar", "chats", "notes"} | writes
    )
    assert all(t.annotations.read_only_hint == (n not in writes) for n, t in listed.items())
    assert listed["delete_annotation"].annotations.destructive_hint
    result = asyncio.run(tools.server.call_tool("outline", {"doc_id": d}))
    assert "Study" in result.content[0].text


def test_calls_carry_the_callers_token(lib, monkeypatch):
    """stdio sends DOCUMENT_READER_TOKEN; over HTTP each caller's own Authorization header goes on instead, and with
    neither the tools say how to get a token rather than calling."""
    seen = []
    real = tools.client.request
    monkeypatch.setattr(tools.client, "request", lambda *a, **kw: seen.append(kw["headers"]) or real(*a, **kw))
    tools.list_documents()
    assert seen[-1] == {"Authorization": "Bearer drt_test"}
    reset = tools.caller_auth.set("Bearer drt_theirs")
    reset_from = tools.caller_from.set("8.8.4.4")
    try:
        tools.list_documents()
    finally:
        tools.caller_auth.reset(reset)
        tools.caller_from.reset(reset_from)
    assert seen[-1] == {"Authorization": "Bearer drt_theirs", "X-Forwarded-For": "8.8.4.4"}
    monkeypatch.setattr(tools, "TOKEN", "")
    with pytest.raises(ToolError, match="access token"):
        tools.list_documents()
