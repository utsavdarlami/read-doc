"""Document Reader API: projects of PDFs, segmented once on upload with docling (by the worker, through Redis; see
app/pipeline/) and stored in SQLite. This process is the only writer to the database."""

import io
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import pypdfium2
from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import Depends, FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import pipeline
from app import retrieval
from app.pipeline import status
from app.db import AnnotationRepo, AskRepo, BlockRepo, ChunkRepo, Library, PdfRepo, ProjectRepo, SessionRepo

# Our own loggers (pipeline, results, scheduler, ...) print through the root logger, like the workers do. uvicorn's
# loggers keep their own handlers; its access log skips the healthcheck, which Docker calls every 30 s.
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("uvicorn.access").addFilter(lambda record: "/health " not in record.getMessage())

library = Library(Path(os.environ.get("DATA_DIR", Path(__file__).resolve().parents[1] / "data")))
pipe: pipeline.Pipeline  # set in lifespan


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pipe
    library.init()
    pipe = pipeline.create(library)
    # Saves results from the workers, and re-enqueues unfinished or unindexed PDFs (now and on a timer): ones
    # interrupted by a restart, segmented before search existed, or indexed with a previous model.
    pipe.start()
    yield
    pipe.stop()


app = FastAPI(title="Document Reader API", lifespan=lifespan)


@app.middleware("http")
async def server_errors(request, call_next):
    """Turns a crash into a 500 the client can read. Registered before CORS so it runs inside it: Starlette's own
    error response skips the CORS headers, and the browser then reports a CORS failure instead of the error."""
    try:
        return await call_next(request)
    except Exception as e:
        logging.getLogger("uvicorn.error").exception("%s %s failed", request.method, request.url.path)
        return JSONResponse({"detail": f"Server error: {type(e).__name__}: {e}"}, status_code=500)


app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


def connection():
    """One connection per request. Routes that write wrap their writes in `with con:` to commit."""
    con = library.connect()
    try:
        yield con
    finally:
        con.close()


Con = Annotated[sqlite3.Connection, Depends(connection)]


def get_pdf(con: sqlite3.Connection, pdf_id: int) -> dict:
    pdf = PdfRepo(con).get(pdf_id)
    if pdf is None:
        raise HTTPException(404, "no such pdf")
    return pdf


class Named(BaseModel):
    name: str


def clean_name(body: Named) -> str:
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "name is required")
    return name


def get_project(con: sqlite3.Connection, project_id: int) -> dict:
    project = ProjectRepo(con).get(project_id)
    if project is None:
        raise HTTPException(404, "no such project")
    return project


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/status")
def get_status():
    """The pipeline right now: results stream, queues, workers, dropped results, documents in progress or failed."""
    return status.snapshot(library, pipe.r)


@app.get("/projects")
def list_projects(con: Con):
    return ProjectRepo(con).list()


@app.post("/projects")
def create_project(body: Named, con: Con):
    name = clean_name(body)
    with con:
        return ProjectRepo(con).create(name)


@app.patch("/projects/{project_id}")
def rename_project(project_id: int, body: Named, con: Con):
    name = clean_name(body)
    with con:
        project = get_project(con, project_id)
        ProjectRepo(con).rename(project_id, name)
    return {**project, "name": name}


@app.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, con: Con):
    """Delete the project with all its PDFs, their blocks and files."""
    with con:
        get_project(con, project_id)
        pdf_ids = PdfRepo(con).ids(project_id)
        for pdf_id in pdf_ids:
            PdfRepo(con).delete(pdf_id)
        ProjectRepo(con).delete(project_id)
    for pdf_id in pdf_ids:  # after commit: a failed delete never leaves rows pointing at missing files
        library.pdf_path(pdf_id).unlink(missing_ok=True)
    return Response(status_code=204)


@app.get("/projects/{project_id}/search")
def search(
    project_id: int, con: Con, q: Annotated[str, Query(min_length=1, max_length=2000)],
    pdf_id: int | None = None, limit: Annotated[int, Query(ge=1, le=50)] = 10, rerank: bool = True,
):
    """Chunks matching `q` by meaning and by keyword, best first, each citing its block ids. With `rerank` (default)
    the best RERANK_CANDIDATES go through the reranker, which reads the question and each passage together, and are
    re-sorted by its `relevance` (0..1); those below MIN_RELEVANCE (env, default 0.5) are left out and counted in
    `weak`. Each result's `text` is also given as `heading` (its section path, or None)
    and `body`, for display. `reranked` is false when it was off or didn't answer in time (then the order
    is the fused one and `relevance` is None). `semantic` is false when the query worker didn't answer in time and
    results are by keyword alone. `unindexed` lists the project's PDFs that search can't see yet (still segmenting
    or indexing, failed, or without text)."""
    get_project(con, project_id)
    return find(con, project_id, q, pdf_id, limit, rerank)


def find(con: sqlite3.Connection, project_id: int, q: str, pdf_id: int | None, limit: int, rerank: bool = True) -> dict:
    """What GET /search returns (see there)."""
    qvec = pipe.embed_query(q)
    hits = retrieval.search(con, project_id, q, qvec, pdf_id=pdf_id,
                            limit=max(limit, retrieval.RERANK_CANDIDATES) if rerank else limit)
    scores = pipe.rerank(q, [h["text"] for h in hits]) if rerank and hits else None
    results = retrieval.reranked(hits, scores)
    weak = 0
    if scores is not None:  # drop what the reranker judged too weak to show
        kept = [r for r in results if r["relevance"] >= retrieval.MIN_RELEVANCE]
        weak, results = len(results) - len(kept), kept
    results = results[:limit]
    firsts = BlockRepo(con).get_many([r["block_ids"][0] for r in results if r["block_ids"]])
    for r in results:
        r["heading"], r["body"] = retrieval.split_heading(r["text"], firsts.get(r["block_ids"][0]) if r["block_ids"] else None)
    return {
        "results": results,
        "semantic": qvec is not None,
        "reranked": scores is not None,
        "weak": weak,
        "min_relevance": retrieval.MIN_RELEVANCE,
        "unindexed": ChunkRepo(con).unindexed(retrieval.INDEX, project_id),
    }


ASK_LIMIT = 8  # passages kept per question in the Ask panel


def ask_result(con: sqlite3.Connection, project_id: int, q: str, pdf_id: int | None) -> dict:
    """A search response as an ask stores it: passages without the chunk id (it changes on re-indexing) or the
    full text (`heading` and `body` hold it)."""
    res = find(con, project_id, q, pdf_id, ASK_LIMIT)
    res["results"] = [{k: v for k, v in r.items() if k not in ("id", "text")} for r in res["results"]]
    return res


class NewAsk(BaseModel):
    q: str = Field(min_length=1, max_length=2000)
    pdf_id: int | None = None  # ask this document only
    session_id: str | None = None  # the chat to add it to; None starts a new one


class SessionPatch(BaseModel):
    title: str = Field(max_length=200)


def get_ask(con: sqlite3.Connection, ask_id: str) -> dict:
    ask = AskRepo(con).get(ask_id)
    if ask is None:
        raise HTTPException(404, "no such question")
    return ask


def get_session(con: sqlite3.Connection, session_id: str) -> dict:
    session = SessionRepo(con).get(session_id)
    if session is None:
        raise HTTPException(404, "no such chat")
    return session


@app.get("/projects/{project_id}/sessions")
def list_sessions(project_id: int, con: Con):
    """The project's Ask chats, most recently active first: {id, project_id, title, created, active, asks}, where
    `asks` counts its questions."""
    get_project(con, project_id)
    return SessionRepo(con).list(project_id)


@app.get("/sessions/{session_id}/asks")
def list_asks(session_id: str, con: Con):
    """The chat's questions, oldest first, each with the passages search found then:
    {id, project_id, session_id, pdf_id, pdf_name, q, result, created, searched}. `result` is a GET /search response;
    its passages have `gone` set when their document was deleted since."""
    get_session(con, session_id)
    return AskRepo(con).list(session_id)


@app.patch("/sessions/{session_id}")
def rename_session(session_id: str, body: SessionPatch, con: Con):
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(422, "title is required")
    with con:
        get_session(con, session_id)
        SessionRepo(con).rename(session_id, title)
    return get_session(con, session_id)


@app.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, con: Con):
    """Delete the chat with its questions."""
    with con:
        get_session(con, session_id)
        SessionRepo(con).delete(session_id)
    return Response(status_code=204)


@app.post("/projects/{project_id}/asks")
def create_ask(project_id: int, body: NewAsk, con: Con):
    """Search for `q` (in `pdf_id` only, if given) and save the question with what was found, in chat `session_id`,
    or in a new chat titled after it. The question goes in the body, so it stays out of the access log."""
    q = body.q.strip()
    if not q:
        raise HTTPException(422, "q is required")
    get_project(con, project_id)
    if body.pdf_id is not None and get_pdf(con, body.pdf_id)["project_id"] != project_id:
        raise HTTPException(404, "no such pdf in this project")
    if body.session_id is not None and get_session(con, body.session_id)["project_id"] != project_id:
        raise HTTPException(404, "no such chat in this project")
    result = ask_result(con, project_id, q, body.pdf_id)
    with con:
        session = SessionRepo(con).get(body.session_id) if body.session_id else None
        if session is None:  # a new chat, or one deleted while this search ran
            session = SessionRepo(con).create(project_id, q)
        return AskRepo(con).create(session, body.pdf_id, q, result)


@app.post("/asks/{ask_id}/rerun")
def rerun_ask(ask_id: str, con: Con):
    """Search for a saved question again and keep the new passages in its place."""
    ask = get_ask(con, ask_id)
    result = ask_result(con, ask["project_id"], ask["q"], ask["pdf_id"])
    with con:
        AskRepo(con).set_result(ask_id, result)
    return get_ask(con, ask_id)


@app.get("/projects/{project_id}/pdfs")
def list_pdfs(project_id: int, con: Con):
    return PdfRepo(con).list(project_id)


IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}


def image_to_pdf(data: bytes) -> bytes:
    """A one-page PDF of a PNG, JPEG or WebP (a receipt, a scan), so every document is stored and segmented the same
    way; docling OCRs its text. Photos are turned upright and transparency goes white."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in IMAGE_FORMATS:
                raise HTTPException(422, f"not a PDF or a PNG, JPEG or WebP image (got {im.format})")
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
            buf = io.BytesIO()
            # Never narrower than 72 dpi nor wider than a letter page (8.5in), so the page has a sensible size.
            im.convert("RGB").save(buf, "PDF", resolution=max(72.0, im.width / 8.5))
            return buf.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise HTTPException(422, "not a readable PDF or image") from e


@app.post("/projects/{project_id}/pdfs")
def upload_pdf(project_id: int, con: Con, file: UploadFile = File(...)):
    """Store the PDF (or image, as a PDF) and queue it for segmenting. Poll GET /pdfs/{id}/blocks for progress."""
    data = file.file.read()
    if b"%PDF-" not in data[:1024]:  # where readers look for a PDF's header
        data = image_to_pdf(data)
    try:
        pages = len(pypdfium2.PdfDocument(data))
    except pypdfium2.PdfiumError as e:
        raise HTTPException(422, f"not a readable PDF: {e}") from e
    with con:  # commit before enqueueing: the database is the truth, the queue only a trigger
        get_project(con, project_id)
        pdf = PdfRepo(con).create(project_id, file.filename or "untitled.pdf", pages)
        library.pdf_path(pdf["id"]).write_bytes(data)  # inside the transaction: a failed write leaves no row
    pipe.submit(pdf["id"])  # if Redis is down, the reconciler enqueues it later
    return pdf


@app.get("/pdfs/{pdf_id}/file")
def pdf_file(pdf_id: int, con: Con):
    pdf = get_pdf(con, pdf_id)
    name = pdf["name"] if pdf["name"].lower().endswith(".pdf") else Path(pdf["name"]).stem + ".pdf"  # images are stored as PDFs
    return FileResponse(library.pdf_path(pdf_id), media_type="application/pdf", filename=name)


@app.get("/pdfs/{pdf_id}/blocks")
def pdf_blocks(pdf_id: int, con: Con, after_page: int = 0):
    """The PDF's status plus the blocks stored so far on pages after `after_page`, in page and reading order.
    Pages 1..done never change, so a poller passes the last `done` it saw and gets only what's new."""
    pdf = get_pdf(con, pdf_id)  # read before the blocks: a chunk committed in between is sent again, never missed
    return {"pdf": pdf, "blocks": BlockRepo(con).list(pdf_id, after_page)}


@app.post("/pdfs/{pdf_id}/retry")
def retry_segment(pdf_id: int, con: Con):
    """Clear a segmentation error and carry on from the last committed chunk."""
    pdf = get_pdf(con, pdf_id)
    if pdf["error"] is None:
        raise HTTPException(409, "segmentation hasn't failed")
    with con:  # commit before enqueueing, so the pipeline doesn't see the old error
        PdfRepo(con).set_error(pdf_id, None)
    pipe.retry(pdf_id)
    return {**pdf, "error": None}


@app.patch("/pdfs/{pdf_id}")
def rename_pdf(pdf_id: int, body: Named, con: Con):
    name = clean_name(body)
    with con:
        pdf = get_pdf(con, pdf_id)
        PdfRepo(con).rename(pdf_id, name)
    if name != pdf["name"]:
        pipe.submit(pdf_id)  # the title is part of what each chunk's vector was made from: re-index for search
    return {**pdf, "name": name}


@app.delete("/pdfs/{pdf_id}", status_code=204)
def delete_pdf(pdf_id: int, con: Con):
    """Delete the PDF, its blocks and its file. A chunk still in the worker is dropped when its result arrives."""
    with con:
        get_pdf(con, pdf_id)
        PdfRepo(con).delete(pdf_id)
    library.pdf_path(pdf_id).unlink(missing_ok=True)
    return Response(status_code=204)



Fraction = Annotated[float, Field(ge=0, le=1)]
Kind = Literal["highlight", "underline"]
Color = Literal["yellow", "green", "blue", "pink"]


class Anchor(BaseModel):
    """Where an annotation sits on one page: rects in page fractions, and the block they fall in, if any."""

    page: int = Field(ge=1)
    block_id: str | None = None
    rects: list[Annotated[list[Fraction], Field(min_length=4, max_length=4)]] = Field(min_length=1)


class NewAnnotation(BaseModel):
    kind: Kind = "highlight"
    color: Color = "yellow"
    note: str = Field("", max_length=20_000)
    quote: str = Field("", max_length=2_000)
    anchors: list[Anchor] = Field(min_length=1, max_length=50)


class AnnotationPatch(BaseModel):
    kind: Kind | None = None
    color: Color | None = None
    note: str | None = Field(None, max_length=20_000)


def get_annotation(con: sqlite3.Connection, annotation_id: int) -> dict:
    annotation = AnnotationRepo(con).get(annotation_id)
    if annotation is None:
        raise HTTPException(404, "no such annotation")
    return annotation


@app.get("/pdfs/{pdf_id}/annotations")
def list_annotations(pdf_id: int, con: Con):
    get_pdf(con, pdf_id)
    return AnnotationRepo(con).list(pdf_id)


@app.post("/pdfs/{pdf_id}/annotations")
def create_annotation(pdf_id: int, body: NewAnnotation, con: Con):
    pdf = get_pdf(con, pdf_id)
    if any(a.page > pdf["pages"] for a in body.anchors):
        raise HTTPException(422, "anchor page is past the end of the pdf")
    with con:
        return AnnotationRepo(con).create(pdf_id, body.model_dump())


@app.patch("/annotations/{annotation_id}")
def update_annotation(annotation_id: int, body: AnnotationPatch, con: Con):
    with con:
        get_annotation(con, annotation_id)
        AnnotationRepo(con).update(annotation_id, body.model_dump(exclude_none=True))
    return get_annotation(con, annotation_id)


@app.delete("/annotations/{annotation_id}", status_code=204)
def delete_annotation(annotation_id: int, con: Con):
    with con:
        get_annotation(con, annotation_id)
        AnnotationRepo(con).delete(annotation_id)
    return Response(status_code=204)
