"""The MCP tools against the real API (in-process), with a fake embedder from test_app."""

import asyncio

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError
from test_app import block, seed

from app import main as api
from app import mcp_server as tools
from app import state
from app.db import AnnotationRepo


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
    assert out.startswith(f"#1 Vistribute.pdf (doc {d}), p2, blocks {d}:2:0, {d}:2:1, {d}:2:2")
    with pytest.raises(ToolError, match="no such project"):
        tools.search("x", 999)
    expected = (
        f"#1 Vistribute.pdf (doc {d}), p1, green highlight on {d}:1:2\n  quote: We distribute views\n  note: key claim"
    )
    assert tools.notes(project_id=p) == expected == tools.notes(doc_id=d, color="green", with_text_only=True)
    assert tools.notes(doc_id=d, color="pink") == "No matching notes."
    with pytest.raises(ToolError):
        tools.notes()


def test_annotate_edit_and_delete(lib):
    _, d = lib
    out = tools.annotate([f"{d}:2:2", f"{d}:2:1"], note="the method", color="blue")
    assert out.startswith(f"Added #2 Vistribute.pdf (doc {d}), p2, blue highlight on {d}:2:1, {d}:2:2")
    assert "quote: Participants arranged layouts. Figure 2: Layouts." in out
    with state.library.connect() as con:
        made = AnnotationRepo(con).get(2)
    assert made["anchors"][0]["rects"][0] == pytest.approx([0, 0.1, 1, 0.15]) and made["note"] == "the method"
    assert "#2 " in tools.notes(doc_id=d, color="blue")

    assert tools.edit_annotation(2, note="revised", kind="underline").startswith("Updated #2 p2, blue underline")
    assert "note: revised" in tools.notes(doc_id=d, color="blue")
    assert tools.delete_annotation(2) == "Deleted annotation #2."
    assert tools.notes(doc_id=d, color="blue") == "No matching notes."

    for bad in ([], ["nonsense"], [f"{d}:1:2", "99:1:1"], [f"{d}:9:9"]):
        with pytest.raises(ToolError):
            tools.annotate(bad)
    with pytest.raises(ToolError, match="color"):
        tools.annotate([f"{d}:1:2"], color="red")
    with pytest.raises(ToolError):
        tools.edit_annotation(2)
    with pytest.raises(ToolError, match="no such annotation"):
        tools.edit_annotation(2, note="x")
    with pytest.raises(ToolError, match="no such annotation"):
        tools.delete_annotation(2)


def test_tools_are_registered(lib):
    _, d = lib
    listed = {t.name: t for t in asyncio.run(tools.server.list_tools())}
    writes = {"annotate", "edit_annotation", "delete_annotation"}
    assert set(listed) == {"list_documents", "outline", "read", "get_blocks", "search", "notes"} | writes
    assert all(t.annotations.read_only_hint == (n not in writes) for n, t in listed.items())
    assert listed["delete_annotation"].annotations.destructive_hint
    result = asyncio.run(tools.server.call_tool("outline", {"doc_id": d}))
    assert "Study" in result.content[0].text
