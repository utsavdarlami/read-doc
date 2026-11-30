# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=2.3", "httpx"]
# ///
"""MCP server: lets an agent (Claude Code, the Claude Agent SDK, pi) read and search the library through the
Document Reader API instead of opening the PDFs, and highlight blocks and write notes on them.

It calls the running backend over HTTP (DOCUMENT_READER_API, default http://localhost:8000), so the API stays the one
source of truth, and turns its JSON into compact text: one line per block, led by the block id to cite.

    uv run backend/app/mcp_server.py                  # stdio: the agent starts it
    uv run backend/app/mcp_server.py --http --host 0.0.0.0 --allow-host my-pc
                                                      # HTTP at http://my-pc:8765/mcp, for agents on other machines

The `mcp` service in compose.yml runs it the second way, reached at https://<reader host>/mcp through the app's
Caddy, so other devices connect by URL with nothing installed. Only mcp and httpx are needed (declared above), so
`uv run` also sets up stdio on any machine, e.g. a laptop: DOCUMENT_READER_API=https://<reader host>/api.
"""

import logging
import os
from collections import defaultdict
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

API = os.environ.get("DOCUMENT_READER_API", "http://localhost:8000")
client: httpx.Client = httpx.Client(base_url=API, timeout=60)
logging.getLogger("httpx").setLevel(logging.WARNING)  # a line per request would flood the MCP log
log = logging.getLogger("document-reader")
log.setLevel(logging.INFO)  # its own lines show although the MCP library's are kept at WARNING
SKIP = {"page_header", "page_footer"}  # running heads and page numbers: noise for reading
HEADINGS = {"title", "section_header"}

server = MCPServer(
    "document-reader",
    log_level="WARNING",
    instructions=(
        "Read and search the user's document library (research papers, financial documents and other PDFs, segmented into blocks by "
        "docling). Every block has a stable id 'doc:page:index'; cite the ids of the blocks you rely on, e.g. "
        "[6:3:2], so the user can jump to them. Start with list_documents, use search to find passages by "
        "meaning or keyword (reranked, with a relevance score), similar for passages that say what given blocks "
        "say, outline and read to go through a document, get_blocks for exact text around a citation, notes for "
        "what the user highlighted and wrote, and chats for the questions the user asked in the reader's Ask "
        "panel. annotate highlights whole blocks with an optional note; edit_annotation and delete_annotation "
        "change one by the id notes shows."
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)
COLORS, KINDS = ("yellow", "green", "blue", "pink"), ("highlight", "underline")
QUOTE_MAX = 2000  # the API's limit on an annotation's quote
QUERY_MAX = 2000  # the API's limit on a search query
SEARCH_MAX = 50  # the API's limit on results per search
PREVIEW = 300  # characters of a passage shown when listing a saved chat


def call(method: str, path: str, params: dict | None = None, body: dict | None = None) -> Any:
    try:
        res = client.request(method, path, params={k: v for k, v in (params or {}).items() if v is not None}, json=body)
    except httpx.HTTPError as e:
        raise ToolError(f"Can't reach the Document Reader backend at {API}: {e}") from e
    if res.is_error:
        detail = (
            res.json().get("detail") if res.headers.get("content-type", "").startswith("application/json") else res.text
        )
        raise ToolError(f"{path}: {detail or res.status_code}")
    return res.json() if res.content else None


def get(path: str, **params) -> Any:
    """The parsed JSON of a GET; its shape depends on the endpoint."""
    return call("GET", path, params)


def check(color: str | None, kind: str | None) -> None:
    if color is not None and color not in COLORS:
        raise ToolError(f"color must be one of {', '.join(COLORS)}.")
    if kind is not None and kind not in KINDS:
        raise ToolError(f"kind must be one of {', '.join(KINDS)}.")


def describe(a: dict, where: str) -> str:
    ids = ", ".join(x["block_id"] for x in a["anchors"] if x["block_id"]) or "a drawn region"
    return (
        f"#{a['id']} {where}p{a['page']}, {a['color']} {a['kind']} on {ids}"
        + (f"\n  quote: {a['quote']}" if a["quote"] else "")
        + (f"\n  note: {a['note']}" if a["note"].strip() else "")
    )


def on_page(v: float) -> float:
    """A box coordinate clamped to the page: docling boxes can poke a hair outside it."""
    return min(max(float(v), 0.0), 1.0)


def doc_and_blocks(doc_id: int) -> tuple[dict, list[dict]]:
    # ponytail: fetches every block of the document per call; fine locally, add a paged endpoint if documents get huge.
    res = get(f"/pdfs/{doc_id}/blocks")
    return res["pdf"], res["blocks"]


def status(pdf: dict) -> str:
    if pdf["error"]:
        return f"segmentation failed: {pdf['error']}"
    return "segmented" if pdf["done"] >= pdf["pages"] else f"segmenting, {pdf['done']} of {pdf['pages']} pages so far"


def line(b: dict) -> str:
    """`[6:3:2] (caption) text`; paragraphs, the commonest kind, go unlabelled."""
    label = "" if b["label"] == "text" else f"({b['label']}) "
    return f"[{b['id']}] {label}{b['text'].strip() or '(no text)'}"


@server.tool(annotations=READ_ONLY)
def list_documents(project_id: int | None = None) -> str:
    """List projects and their documents (id, name, pages, segmentation status). Without project_id, every project."""
    projects = get("/projects")
    if project_id is not None:
        projects = [p for p in projects if p["id"] == project_id]
        if not projects:
            raise ToolError(f"No project {project_id}.")
    out = []
    for p in projects:
        out.append(f"Project {p['id']}: {p['name']}")
        pdfs = get(f"/projects/{p['id']}/pdfs")
        out += [f"  doc {d['id']}: {d['name']} ({d['pages']} pages, {status(d)})" for d in pdfs] or ["  (no documents)"]
    return "\n".join(out) or "The library is empty."


@server.tool(annotations=READ_ONLY)
def outline(doc_id: int) -> str:
    """The document's title and section headings in reading order, each with its block id and page. docling's
    headings are unfiltered: author names or stray lines sometimes appear among them."""
    pdf, blocks = doc_and_blocks(doc_id)
    heads = [f"p{b['page']} [{b['id']}] {b['text'].strip()}" for b in blocks if b["label"] in HEADINGS]
    return "\n".join(
        [f"{pdf['name']} ({pdf['pages']} pages, {status(pdf)})", *heads]
        if heads
        else [f"{pdf['name']}: no headings found ({status(pdf)})."]
    )


@server.tool(annotations=READ_ONLY)
def read(doc_id: int, start: str | None = None, max_chars: int = 12000) -> str:
    """Read a document block by block in reading order, from block id `start` (default: the beginning), up to about
    max_chars. Page headers and footers are left out. Ends with the block id to pass as `start` to continue."""
    pdf, blocks = doc_and_blocks(doc_id)
    blocks = [b for b in blocks if b["label"] not in SKIP]
    i = 0
    if start is not None:
        i = next((n for n, b in enumerate(blocks) if b["id"] == start), -1)
        if i < 0:
            raise ToolError(f"No block {start} in doc {doc_id}.")
    out, size, page = [f"{pdf['name']} ({status(pdf)})"], 0, None
    while i < len(blocks) and (size < max_chars or len(out) == 1):
        b = blocks[i]
        if b["page"] != page:
            page = b["page"]
            out.append(f"--- page {page} ---")
        out.append(line(b))
        size += len(out[-1])
        i += 1
    out.append(f"[continue with start={blocks[i]['id']!r}]" if i < len(blocks) else "[end of document]")
    return "\n".join(out)


@server.tool(annotations=READ_ONLY)
def get_blocks(block_ids: list[str], context: int = 0) -> str:
    """Exact text of specific blocks, e.g. ones cited by search, with `context` blocks before and after each."""
    by_doc: dict[int, list[str]] = defaultdict(list)
    for bid in block_ids:
        try:
            by_doc[int(bid.split(":")[0])].append(bid)
        except ValueError:
            raise ToolError(f"Bad block id {bid!r}; ids look like '6:3:2'.") from None
    out = []
    for doc_id, ids in by_doc.items():
        pdf, blocks = doc_and_blocks(doc_id)
        index = {b["id"]: n for n, b in enumerate(blocks)}
        missing = [bid for bid in ids if bid not in index]
        if missing:
            raise ToolError(f"No such block(s) in doc {doc_id}: {', '.join(missing)}.")
        keep = sorted(
            {n for bid in ids for n in range(index[bid] - context, index[bid] + context + 1) if 0 <= n < len(blocks)}
        )
        out.append(f"{pdf['name']} (doc {doc_id})")
        out += [line(blocks[n]) for n in keep]
    return "\n".join(out)


def passage(n: int, r: dict, chars: int | None = None) -> str:
    """`#1 name (doc 6), p3, blocks 6:3:2, 6:3:3, relevance 0.91` then the heading path and the text."""
    score = f", relevance {r['relevance']:.2f}" if r.get("relevance") is not None else ""
    head = f"#{n} {r['pdf_name']} (doc {r['pdf_id']}), p{r['page']}, blocks {', '.join(r['block_ids'])}{score}"
    body = r["body"] if chars is None or len(r["body"]) <= chars else r["body"][:chars].rstrip() + " …"
    return "\n".join([head, *([f"section: {r['heading']}"] if r.get("heading") else []), body])


def caveats(res: dict) -> list[str]:
    """What the agent should know about how a search went: weaker ranking, dropped matches, unsearchable docs."""
    out = []
    if not res.get("semantic", True):
        out.append(
            "(Keyword matches only: the search model isn't available right now, so passages that say the same "
            "thing in other words were missed. Try again shortly, or search with the exact terms.)"
        )
    elif not res.get("reranked", True):
        out.append("(Not reranked: the reranker didn't answer in time, so the order is rougher and has no scores.)")
    if res.get("weak"):
        out.append(
            f"({res['weak']} weaker match(es) scored below {res['min_relevance']} and were left out; rephrase or "
            "read around the results to find more.)"
        )
    if res.get("unindexed"):
        out.append(
            f"(Not searchable yet: doc {', '.join(map(str, res['unindexed']))}, still segmenting, indexing or failed.)"
        )
    return out


def find(project_id: int, query: str, doc_id: int | None, limit: int) -> dict:
    """The backend's search: meaning + keyword, fused, the best reranked and weak ones dropped. The query goes in
    a POST body, so it stays out of the access log."""
    return call("POST", f"/projects/{project_id}/search", body={"q": query, "pdf_id": doc_id, "limit": limit})


@server.tool(annotations=READ_ONLY)
def search(query: str, project_id: int, doc_id: int | None = None, limit: int = 6) -> str:
    """Find passages by meaning and by keyword across a project (or one document of it). The best candidates are
    reranked by a model that reads the question with each passage; each result shows that relevance (0..1, best
    first) and passages judged too weak are left out. Each result is a paragraph with its document, page, section
    heading path and the block ids it is made of; cite those ids."""
    res = find(project_id, query, doc_id, max(1, min(limit, SEARCH_MAX)))
    out = [passage(n, r) for n, r in enumerate(res["results"], 1)]
    return "\n\n".join(out + caveats(res)) or "No matches."


@server.tool(annotations=READ_ONLY)
def similar(block_ids: list[str], scope: str = "others", limit: int = 6) -> str:
    """Passages that say what the given blocks say (same claim, method or finding), found with the blocks' own text
    as the query and reranked. Use it to compare papers or to find where else a point is made. block_ids from one
    document, e.g. a search result's. scope: "others" (other documents of the project, default), "project" (every
    document) or "document" (the same one). The given blocks themselves are never returned."""
    if scope not in ("others", "project", "document"):
        raise ToolError('scope must be "others", "project" or "document".')
    if not block_ids:
        raise ToolError("Give at least one block id.")
    docs = {bid.split(":")[0] for bid in block_ids}
    if len(docs) > 1:
        raise ToolError("All block ids must be from one document.")
    try:
        doc_id = int(docs.pop())
    except ValueError:
        raise ToolError("Bad block id; ids look like '6:3:2'.") from None
    pdf, blocks = doc_and_blocks(doc_id)
    by_id = {b["id"]: b for b in blocks}
    missing = [bid for bid in block_ids if bid not in by_id]
    if missing:
        raise ToolError(f"No such block(s) in doc {doc_id}: {', '.join(missing)}.")
    query = " ".join(by_id[bid]["text"].strip() for bid in block_ids).strip()[:QUERY_MAX]
    if not query:
        raise ToolError("Those blocks have no text to compare (tables and figures have none yet).")
    # Ask for extra: the blocks' own passage, and in scope "others" their whole document, are filtered out after.
    res = find(pdf["project_id"], query, doc_id if scope == "document" else None, SEARCH_MAX)
    given = set(block_ids)
    results = [
        r for r in res["results"] if not given & set(r["block_ids"]) and (scope != "others" or r["pdf_id"] != doc_id)
    ][:limit]
    out = [passage(n, r) for n, r in enumerate(results, 1)]
    return "\n\n".join(out + caveats(res)) or "Nothing similar found."


@server.tool(annotations=READ_ONLY)
def chats(project_id: int, chat_id: str | None = None) -> str:
    """The questions the user asked in the reader's Ask panel, grouped into chats. Without chat_id, the project's
    chats, most recently active first (id, title, number of questions). With chat_id, that chat's questions oldest
    first, each with the passages search found when it was asked (shortened; get_blocks gives the full text).
    Useful to see what the user is researching or has already looked up."""
    if chat_id is None:
        sessions = get(f"/projects/{project_id}/sessions")
        return (
            "\n".join(
                f"chat {c['id']}: {c['title']} ({c['asks']} question{'s' if c['asks'] != 1 else ''}, last {c['active']})"
                for c in sessions
            )
            or "No chats in this project."
        )
    asks = get(f"/sessions/{chat_id}/asks")
    if asks and asks[0]["project_id"] != project_id:
        raise ToolError(f"Chat {chat_id} is not in project {project_id}.")
    out = []
    for a in asks:
        where = f"in {a['pdf_name']} (doc {a['pdf_id']})" if a["pdf_id"] is not None else "in the whole project"
        found = [r for r in a["result"]["results"] if not r.get("gone")]
        out.append(
            "\n".join(
                [
                    f"Q: {a['q']}  ({where}, searched {a['searched']})",
                    *[passage(n, r, PREVIEW) for n, r in enumerate(found, 1)],
                    *([] if found else ["(no passages)"]),
                ]
            )
        )
    return "\n\n".join(out) or "This chat has no questions."


@server.tool(annotations=READ_ONLY)
def notes(
    project_id: int | None = None,
    doc_id: int | None = None,
    color: str | None = None,
    with_text_only: bool = False,
    contains: str | None = None,
) -> str:
    """The user's highlights, underlines and notes, in reading order, with the quoted text and the block ids they
    sit on. Give project_id (every document in it) or doc_id. color: yellow, green, blue or pink. with_text_only:
    only annotations where the user wrote a note. contains: only those whose note or quote has this text (any
    case); notes aren't in search, so this is how to find one by its words."""
    if (project_id is None) == (doc_id is None):
        raise ToolError("Give exactly one of project_id or doc_id.")
    docs = (
        get(f"/projects/{project_id}/pdfs")
        if project_id is not None
        else [get(f"/pdfs/{doc_id}/blocks", after_page=10**9)["pdf"]]
    )
    needle = contains.casefold().strip() if contains else ""
    out = []
    for d in docs:
        items = [
            a
            for a in get(f"/pdfs/{d['id']}/annotations")
            if (color is None or a["color"] == color)
            and (not with_text_only or a["note"].strip())
            and (not needle or needle in f"{a['note']}\n{a['quote']}".casefold())
        ]
        out += [describe(a, f"{d['name']} (doc {d['id']}), ") for a in items]
    return "\n".join(out) or "No matching notes."


@server.tool(annotations=WRITES)
def annotate(
    block_ids: list[str], note: str = "", color: str = "yellow", kind: str = "highlight", quote: str | None = None
) -> str:
    """Highlight (or underline) whole blocks of one document and optionally attach a note, as the user would in
    the reader. block_ids come from read, search or get_blocks, all from the same document; consecutive blocks make
    one annotation that spans them. color: yellow, green, blue or pink. quote: the passage the note is about
    (default: the blocks' text). Returns the new annotation with its id."""
    check(color, kind)
    if not block_ids:
        raise ToolError("Give at least one block id.")
    docs = {bid.split(":")[0] for bid in block_ids}
    if len(docs) > 1:
        raise ToolError("All block ids must be from one document; annotate each document separately.")
    try:
        doc_id = int(docs.pop())
    except ValueError:
        raise ToolError("Bad block id; ids look like '6:3:2'.") from None
    pdf, blocks = doc_and_blocks(doc_id)
    by_id = {b["id"]: b for b in blocks}
    missing = [bid for bid in block_ids if bid not in by_id]
    if missing:
        raise ToolError(f"No such block(s) in doc {doc_id}: {', '.join(missing)}.")
    order = {b["id"]: n for n, b in enumerate(blocks)}
    chosen = [by_id[bid] for bid in sorted(set(block_ids), key=order.__getitem__)]
    anchors = [{"page": b["page"], "block_id": b["id"], "rects": [[on_page(v) for v in b["box"]]]} for b in chosen]
    text = quote if quote is not None else " ".join(b["text"].strip() for b in chosen)
    a = call(
        "POST",
        f"/pdfs/{doc_id}/annotations",
        body={"kind": kind, "color": color, "note": note, "quote": text[:QUOTE_MAX], "anchors": anchors},
    )
    return "Added " + describe(a, f"{pdf['name']} (doc {doc_id}), ")


@server.tool(annotations=WRITES)
def edit_annotation(
    annotation_id: int, note: str | None = None, color: str | None = None, kind: str | None = None
) -> str:
    """Change the note, color or kind of an annotation, by the #id that notes and annotate show. note replaces the
    whole note; leave a field out to keep it."""
    check(color, kind)
    body = {k: v for k, v in {"note": note, "color": color, "kind": kind}.items() if v is not None}
    if not body:
        raise ToolError("Give at least one of note, color or kind.")
    return "Updated " + describe(call("PATCH", f"/annotations/{annotation_id}", body=body), "")


@server.tool(annotations=DESTRUCTIVE)
def delete_annotation(annotation_id: int) -> str:
    """Delete an annotation and its note, by the #id that notes shows. Only on the user's request: their own
    highlights and notes are not recoverable."""
    call("DELETE", f"/annotations/{annotation_id}")
    return f"Deleted annotation #{annotation_id}."


if __name__ == "__main__":
    import argparse

    from mcp.server.transport_security import TransportSecuritySettings

    ap = argparse.ArgumentParser(
        description="Document Reader MCP server. Stdio by default (the agent starts it); "
        "--http serves it at http://HOST:PORT/mcp so agents on other machines can connect."
    )
    ap.add_argument("--http", action="store_true", help="serve over streamable HTTP instead of stdio")
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on, e.g. 0.0.0.0 or a Tailscale IP")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="NAME",
        help="a host name clients use to reach this server, e.g. the PC's Tailscale name; repeatable",
    )
    args = ap.parse_args()
    try:  # warn now, not on the first tool call, when the backend is down or the address is wrong
        client.get("/projects", timeout=5).raise_for_status()
        log.info("Document Reader MCP: backend %s reachable", API)
    except httpx.HTTPError as e:
        log.warning("Document Reader MCP: backend %s not reachable (%s); tools fail until it is", API, e)
    if not args.http:
        log.info("Document Reader MCP: serving over stdio")  # stderr, so it never mixes with the protocol on stdout
        server.run()
    else:
        import uvicorn

        # The Host header must name this server: blocks DNS rebinding, where a web page in some browser points its
        # own domain at this address to call the tools.
        names = list(
            dict.fromkeys(
                ["localhost", "127.0.0.1", *([args.host] if args.host != "0.0.0.0" else []), *args.allow_host]
            )
        )
        # Bare names too: behind a proxy on port 443 the Host header carries no port.
        security = TransportSecuritySettings(allowed_hosts=[*names, *(f"{n}:*" for n in names)])
        app = server.streamable_http_app(transport_security=security, host=args.host)
        log.info("Document Reader MCP: serving at %s", ", ".join(f"http://{n}:{args.port}/mcp" for n in names))
        # uvicorn's own log at info: "running on", then one line per request. A connected agent holds a stream
        # open, so shutdown waits at most 2s for it rather than forever.
        uvicorn.run(app, host=args.host, port=args.port, log_level="info", timeout_graceful_shutdown=2)
