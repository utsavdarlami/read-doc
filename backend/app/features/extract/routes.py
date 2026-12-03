"""Extraction: a project's schemas, and running one on a document. Runs happen only when asked (POST), on the GPU
worker; the panel polls GET until the run is done. See docs/extract-ui.md."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app import limits, state
from app.access import Me, get_extraction, get_pdf, get_project, get_schema
from app.core.http import Con
from app.features.accounts.activity import EXTRACTION
from app.features.documents.repo import BlockRepo
from app.features.extract.examples import EXAMPLES
from app.features.extract.repo import ExtractionRepo, SchemaRepo
from app.features.extract.rules import BadSchema, check_schema, places

router = APIRouter(tags=["extraction"])

NAME_MAX = 200
TEXT_MAX = 2000  # an edited value
SOURCES_MAX = 20
PLACES_MAX = 100  # rectangles of a selection: one per line of text it covers


class SchemaBody(BaseModel):
    name: str = Field(max_length=NAME_MAX)
    json_schema: dict[str, Any] = Field(alias="json")


class Run(BaseModel):
    schema_id: str


class Source(BaseModel):
    block: str = Field(max_length=64)
    cell: Annotated[list[int], Field(min_length=2, max_length=2)] | None = None
    line: int | None = Field(default=None, ge=0)


class Place(BaseModel):
    """A rectangle on a page: what a selection covered, as pdf.js measured it."""

    page: int = Field(ge=1)
    box: Annotated[list[Annotated[float, Field(ge=0, le=1)]], Field(min_length=4, max_length=4)]


class Value(BaseModel):
    text: str = Field(max_length=TEXT_MAX)
    source: list[Source] = Field(default_factory=list, max_length=SOURCES_MAX)
    places: list[Place] | None = Field(default=None, max_length=PLACES_MAX)  # set from a selection: where it was


class Edit(BaseModel):
    """The user's value for one field (`total`, `items.2.price`), or null to go back to the model's."""

    path: str = Field(min_length=1, max_length=300)
    value: Value | None


def _stored(value: Value) -> dict:
    """An edit as stored: `line` only on sources that have one, `places` only when set from a selection."""
    out = value.model_dump()
    out["source"] = [{k: v for k, v in s.items() if k != "line" or v is not None} for s in out["source"]]
    if out["places"] is None:
        del out["places"]
    return out


def _valid(body: SchemaBody) -> tuple[str, dict]:
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "name is required")
    try:
        return name, check_schema(body.json_schema)
    except BadSchema as e:
        raise HTTPException(422, str(e)) from e


def _public(extraction: dict) -> dict:
    """Without what is only for whoever runs the server: which model ran, and its timings."""
    return {k: v for k, v in extraction.items() if k not in ("model", "stats")}


def _live(con, extraction: dict) -> dict:
    """The extraction as the panel takes it: every value with its `places` on the page, and where a queued run is now
    (running, or how many jobs are ahead of it) when Redis knows."""
    _place(con, extraction)
    extraction = _public(extraction)
    if extraction["status"] != "queued":
        return extraction
    return {**extraction, **state.pipe.position(extraction["id"], extraction["run"])}


def _values(extraction: dict) -> list[dict]:
    """Every value in the result (fields, list items, table cells) and the edits."""
    out = []
    for v in (extraction.get("result") or {}).values():
        for x in v if isinstance(v, list) else [v]:
            if isinstance(x, dict) and "text" in x:
                out.append(x)
            elif isinstance(x, dict):  # a table's item: column -> value
                out += [c for c in x.values() if isinstance(c, dict)]
    return out + list((extraction.get("edits") or {}).values())


def _place(con, extraction: dict) -> None:
    """Adds `places` to each value, in place (see extraction.places). Only from the extraction's own document: an edit's
    source is whatever the user sent, and could name a block of someone else's."""
    values = _values(extraction)
    ids = list({s["block"] for v in values for s in v.get("source") or []})
    blocks = BlockRepo(con).with_lines(extraction["pdf_id"], ids)
    for v in values:
        v["places"] = places(v, blocks)


@router.get("/schema-examples")
def schema_examples(_: Me):
    """Schemas to start from, {name, json}: for the usual kinds of documents."""
    return list(EXAMPLES.values())


@router.get("/projects/{project_id}/schemas")
def list_schemas(project_id: str, con: Con, user: Me):
    get_project(con, user, project_id)
    return SchemaRepo(con).list(project_id)


@router.post("/projects/{project_id}/schemas")
def create_schema(project_id: str, body: SchemaBody, con: Con, user: Me):
    name, schema = _valid(body)
    with con:
        get_project(con, user, project_id)
        created = SchemaRepo(con).create(project_id, name, schema)
        limits.keep_text(con, user)
    return created


@router.put("/schemas/{schema_id}")
def update_schema(schema_id: str, body: SchemaBody, con: Con, user: Me):
    name, schema = _valid(body)
    with con:
        get_schema(con, user, schema_id)
        SchemaRepo(con).update(schema_id, name, schema)
        limits.keep_text(con, user)
    return get_schema(con, user, schema_id)


@router.delete("/schemas/{schema_id}", status_code=204)
def delete_schema(schema_id: str, con: Con, user: Me):
    """The schema and every extraction made with it."""
    with con:
        get_schema(con, user, schema_id)
        SchemaRepo(con).delete(schema_id)
    return Response(status_code=204)


@router.get("/pdfs/{pdf_id}/extractions")
def list_extractions(pdf_id: str, con: Con, user: Me):
    """The document's extractions, one per schema it was run with."""
    get_pdf(con, user, pdf_id)
    return [_live(con, e) for e in ExtractionRepo(con).for_pdf(pdf_id)]


@router.post("/pdfs/{pdf_id}/extractions")
def run_extraction(pdf_id: str, body: Run, con: Con, user: Me):
    """Run the schema on the document, now (queued on the GPU worker). Earlier values stay until the new ones
    arrive; the user's edits stay for good. Costs the document's pages, unless the last run failed."""
    pdf = get_pdf(con, user, pdf_id)
    if pdf["error"]:
        raise HTTPException(409, "the document failed to parse; retry parsing first")
    if pdf["done"] < pdf["pages"]:
        raise HTTPException(409, "the document is still being parsed")
    limits.extractions.use(user)
    with con:  # commit before enqueueing: the database is the truth, the queue only a trigger
        schema = get_schema(con, user, body.schema_id)
        if schema["project_id"] != pdf["project_id"]:
            raise HTTPException(422, "the schema belongs to another project")
        failed = any(
            e["schema_id"] == schema["id"] and e["status"] == "failed" for e in ExtractionRepo(con).for_pdf(pdf_id)
        )
        extraction = ExtractionRepo(con).start(pdf_id, schema)
        if not failed:  # trying again after a failure is free, as it is for parsing
            limits.spend(con, user, EXTRACTION, pdf)
    state.pipe.extract(extraction["id"])  # if Redis is down, the reconciler enqueues it later
    return _live(con, get_extraction(con, user, extraction["id"]))


@router.patch("/extractions/{extraction_id}/edits")
def edit_value(extraction_id: str, body: Edit, con: Con, user: Me):
    with con:
        extraction = get_extraction(con, user, extraction_id)
        schema = get_schema(con, user, extraction["schema_id"])
        if body.path.split(".", 1)[0] not in schema["json"]["properties"]:
            raise HTTPException(422, "no such field in the schema")
        ExtractionRepo(con).set_edit(extraction_id, body.path, _stored(body.value) if body.value else None)
        limits.keep_text(con, user)
    return _live(con, get_extraction(con, user, extraction_id))


@router.get("/schemas/{schema_id}/extractions")
def schema_extractions(schema_id: str, con: Con, user: Me):
    """Every document's extraction with this schema: the project table (docs/extract-ui.md, phase 2)."""
    get_schema(con, user, schema_id)
    return [_public(e) for e in ExtractionRepo(con).for_schema(schema_id)]
