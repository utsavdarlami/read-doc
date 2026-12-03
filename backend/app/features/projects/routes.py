"""Projects: named groups of documents. Each belongs to one user, who alone sees it."""

import sqlite3

from fastapi import APIRouter, Response

from app import limits, state
from app.access import Me, get_project
from app.core.http import Con, Named, clean_name
from app.features.documents.repo import PdfRepo
from app.features.projects.repo import ProjectRepo

router = APIRouter(tags=["projects"])


@router.get("/projects")
def list_projects(con: Con, user: Me):
    return ProjectRepo(con).list(user["id"])


@router.post("/projects")
def create_project(body: Named, con: Con, user: Me):
    name = clean_name(body)
    with con:
        project = ProjectRepo(con).create(user["id"], name)
        limits.keep_text(con, user)
    return project


@router.patch("/projects/{project_id}")
def rename_project(project_id: str, body: Named, con: Con, user: Me):
    name = clean_name(body)
    with con:
        project = get_project(con, user, project_id)
        ProjectRepo(con).rename(project_id, name)
        limits.keep_text(con, user)
    return {**project, "name": name}


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, con: Con, user: Me):
    """Delete the project with all its PDFs, their blocks and files, and its chats."""
    with con:
        get_project(con, user, project_id)
        pdf_ids = delete_projects(con, [project_id])
    remove_files(pdf_ids)
    return Response(status_code=204)


def delete_projects(con: sqlite3.Connection, project_ids: list[str]) -> list[str]:
    """Delete the projects and everything in them, inside the caller's transaction. Returns the ids of the PDFs whose
    files to remove once it commits."""
    pdf_ids = []
    for project_id in project_ids:
        for pdf_id in PdfRepo(con).ids(project_id):
            PdfRepo(con).delete(pdf_id)
            pdf_ids.append(pdf_id)
        ProjectRepo(con).delete(project_id)
    return pdf_ids


def remove_files(pdf_ids: list[str]) -> None:
    """After commit: a failed delete never leaves rows pointing at missing files."""
    for pdf_id in pdf_ids:
        state.library.pdf_path(pdf_id).unlink(missing_ok=True)
