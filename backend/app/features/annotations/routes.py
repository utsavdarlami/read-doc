"""Annotations: highlights and underlines on a document, each with an optional note."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app import limits
from app.access import Me, get_annotation, get_pdf
from app.core.http import Con
from app.features.annotations.repo import AnnotationRepo

router = APIRouter(tags=["annotations"])

NOTE_MAX = 20_000  # characters
QUOTE_MAX = 2_000
ANCHORS_MAX = 50  # pages one annotation can span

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
    note: str = Field("", max_length=NOTE_MAX)
    quote: str = Field("", max_length=QUOTE_MAX)
    anchors: list[Anchor] = Field(min_length=1, max_length=ANCHORS_MAX)


class AnnotationPatch(BaseModel):
    kind: Kind | None = None
    color: Color | None = None
    note: str | None = Field(None, max_length=NOTE_MAX)


@router.get("/pdfs/{pdf_id}/annotations")
def list_annotations(pdf_id: str, con: Con, user: Me):
    get_pdf(con, user, pdf_id)
    return AnnotationRepo(con).list(pdf_id)


@router.post("/pdfs/{pdf_id}/annotations")
def create_annotation(pdf_id: str, body: NewAnnotation, con: Con, user: Me):
    pdf = get_pdf(con, user, pdf_id)
    if any(a.page > pdf["pages"] for a in body.anchors):
        raise HTTPException(422, "anchor page is past the end of the pdf")
    with con:
        annotation = AnnotationRepo(con).create(pdf_id, body.model_dump())
        limits.keep_text(con, user)
    return annotation


@router.patch("/annotations/{annotation_id}")
def update_annotation(annotation_id: str, body: AnnotationPatch, con: Con, user: Me):
    with con:
        get_annotation(con, user, annotation_id)
        AnnotationRepo(con).update(annotation_id, body.model_dump(exclude_none=True))
        limits.keep_text(con, user)
    return get_annotation(con, user, annotation_id)


@router.delete("/annotations/{annotation_id}", status_code=204)
def delete_annotation(annotation_id: str, con: Con, user: Me):
    with con:
        get_annotation(con, user, annotation_id)
        AnnotationRepo(con).delete(annotation_id)
    return Response(status_code=204)
