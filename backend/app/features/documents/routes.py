"""Documents: upload, the stored file, segmentation progress and blocks, retry, re-parse, rename and delete."""

import threading
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from app import limits, state
from app.access import Me, get_pdf, get_project
from app.core.http import NAME_MAX, Con, Named, clean_name
from app.features.accounts.activity import PARSE, REPARSE
from app.features.documents.convert import NotADocument, as_pdf
from app.features.documents.repo import BlockRepo, PdfRepo

router = APIRouter(tags=["documents"])

converting = threading.Lock()  # one upload is read at a time: pdfium isn't thread-safe, and a large image takes memory


@router.get("/projects/{project_id}/pdfs")
def list_pdfs(project_id: str, con: Con, user: Me):
    get_project(con, user, project_id)
    return PdfRepo(con).list(project_id)


@router.post("/projects/{project_id}/pdfs")
def upload_pdf(project_id: str, con: Con, user: Me, file: UploadFile = File(...)):
    """Store the PDF (or image, as a PDF) and queue it for segmenting. Poll GET /pdfs/{id}/blocks for progress.
    413 for a file or document over the limits (app/limits.py), 429 for too many, or more
    pages or storage than you have left."""
    get_project(con, user, project_id)
    if file.size > limits.UPLOAD_MB * limits.MB:
        raise HTTPException(413, limits.TOO_BIG)
    if PdfRepo(con).count_unfinished(user["id"]) >= limits.UNFINISHED_MAX:
        raise HTTPException(
            429, f"{limits.UNFINISHED_MAX} documents are already waiting. Try again when some are done."
        )
    limits.parses.use(user)
    try:
        with converting:
            data, pages = as_pdf(file.file.read())
    except NotADocument as e:
        raise HTTPException(422, str(e)) from e
    if pages > limits.PAGES_MAX:
        raise HTTPException(413, f"This document has {pages} pages; the most is {limits.PAGES_MAX}.")
    with con:  # commit before enqueueing: the database is the truth, the queue only a trigger
        get_project(con, user, project_id)
        pdf = PdfRepo(con).create(project_id, (file.filename or "untitled.pdf")[-NAME_MAX:], pages)
        limits.make_room(user, state.library.size(PdfRepo(con).owned_by(user["id"])), len(data))
        limits.keep_text(con, user)  # its name
        limits.spend(con, user, PARSE, pdf)
        state.library.pdf_path(pdf["id"]).write_bytes(data)  # inside the transaction: a failed write leaves no row
    state.pipe.submit(pdf["id"])  # if Redis is down, the reconciler enqueues it later
    return pdf


@router.get("/pdfs/{pdf_id}/file")
def pdf_file(pdf_id: str, con: Con, user: Me):
    pdf = get_pdf(con, user, pdf_id)
    name = (
        pdf["name"] if pdf["name"].lower().endswith(".pdf") else Path(pdf["name"]).stem + ".pdf"
    )  # images are stored as PDFs
    return FileResponse(state.library.pdf_path(pdf_id), media_type="application/pdf", filename=name)


@router.get("/pdfs/{pdf_id}/blocks")
def pdf_blocks(pdf_id: str, con: Con, user: Me, after_page: int = 0):
    """The PDF's status plus the blocks stored so far on pages after `after_page`, in page and reading order.
    Pages 1..done never change, so a poller passes the last `done` it saw and gets only what's new."""
    pdf = get_pdf(con, user, pdf_id)  # read before the blocks: a chunk committed in between is sent again, never missed
    return {"pdf": pdf, "blocks": BlockRepo(con).list(pdf_id, after_page)}


@router.post("/pdfs/{pdf_id}/retry")
def retry_segment(pdf_id: str, con: Con, user: Me):
    """Clear a segmentation error and carry on from the last committed chunk. Its pages were counted at the start."""
    pdf = get_pdf(con, user, pdf_id)
    if pdf["error"] is None:
        raise HTTPException(409, "segmentation hasn't failed")
    limits.parses.use(user)
    with con:  # commit before enqueueing, so the pipeline doesn't see the old error
        PdfRepo(con).set_error(pdf_id, None)
    state.pipe.retry(pdf_id)
    return {**pdf, "error": None}


@router.post("/pdfs/{pdf_id}/reparse")
def reparse(pdf_id: str, con: Con, user: Me):
    """Segment the document again with the current parser, e.g. one parsed before tables kept their cells. Its blocks
    stay readable until each page's new ones arrive; search is rebuilt after the last page. Block ids are
    "pdf:page:index" again, so notes and extracted values keep pointing at the same places unless a page's blocks
    changed. Refused while it is still being segmented."""
    pdf = get_pdf(con, user, pdf_id)
    if pdf["error"] is None and pdf["done"] < pdf["pages"]:
        raise HTTPException(409, "the document is still being parsed")
    limits.parses.use(user)
    with con:  # commit before enqueueing: the database is the truth, the queue only a trigger
        PdfRepo(con).restart(pdf_id)
        limits.spend(con, user, REPARSE, pdf)
    state.pipe.reparse(pdf_id)
    return {**pdf, "done": 0, "error": None}


@router.patch("/pdfs/{pdf_id}")
def rename_pdf(pdf_id: str, body: Named, con: Con, user: Me):
    name = clean_name(body)
    pdf = get_pdf(con, user, pdf_id)
    if name != pdf["name"]:
        limits.renames.use(user)
    with con:
        PdfRepo(con).rename(pdf_id, name)
        limits.keep_text(con, user)
    if name != pdf["name"]:
        state.pipe.submit(pdf_id)  # the title is part of what each chunk's vector was made from: re-index for search
    return {**pdf, "name": name}


@router.delete("/pdfs/{pdf_id}", status_code=204)
def delete_pdf(pdf_id: str, con: Con, user: Me):
    """Delete the PDF, its blocks and its file. A chunk still in the worker is dropped when its result arrives."""
    with con:
        get_pdf(con, user, pdf_id)
        PdfRepo(con).delete(pdf_id)
    state.library.pdf_path(pdf_id).unlink(missing_ok=True)
    return Response(status_code=204)
