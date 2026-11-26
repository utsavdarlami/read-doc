"""Projects: named groups of documents."""

from fastapi import APIRouter, Response

from app import state
from app.api.deps import Con, Named, clean_name, get_project
from app.db import PdfRepo, ProjectRepo

router = APIRouter(tags=["projects"])


@router.get("/projects")
def list_projects(con: Con):
    return ProjectRepo(con).list()


@router.post("/projects")
def create_project(body: Named, con: Con):
    name = clean_name(body)
    with con:
        return ProjectRepo(con).create(name)


@router.patch("/projects/{project_id}")
def rename_project(project_id: int, body: Named, con: Con):
    name = clean_name(body)
    with con:
        project = get_project(con, project_id)
        ProjectRepo(con).rename(project_id, name)
    return {**project, "name": name}


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, con: Con):
    """Delete the project with all its PDFs, their blocks and files, and its chats."""
    with con:
        get_project(con, project_id)
        pdf_ids = PdfRepo(con).ids(project_id)
        for pdf_id in pdf_ids:
            PdfRepo(con).delete(pdf_id)
        ProjectRepo(con).delete(project_id)
    for pdf_id in pdf_ids:  # after commit: a failed delete never leaves rows pointing at missing files
        state.library.pdf_path(pdf_id).unlink(missing_ok=True)
    return Response(status_code=204)
