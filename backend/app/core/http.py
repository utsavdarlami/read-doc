"""What every route uses: a database connection per request, the sign-in cookie's name, the check that a change
comes from the app's own pages, and small helpers for request bodies and 404s."""

import os
import sqlite3
from collections.abc import Iterator
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from app import state

COOKIE = "dr_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")


def connection() -> Iterator[sqlite3.Connection]:
    """One connection per request. Routes that write wrap their writes in `with con:` to commit."""
    con = state.library.connect()
    try:
        yield con
    finally:
        con.close()


Con = Annotated[sqlite3.Connection, Depends(connection)]


def check_origin(request: Request) -> None:
    """Refuses a change sent by a browser from another site's page, which would carry the user's cookie along (CSRF).
    Browsers send Origin with every POST, PATCH and DELETE; the app's own pages come from the same host, or in
    development from an address in CORS_ORIGINS."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host") and origin not in CORS_ORIGINS:
        raise HTTPException(403, "request from another site refused")


class Named(BaseModel):
    name: str


def clean_name(body: Named) -> str:
    """The name without surrounding whitespace; a blank one is refused."""
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "name is required")
    return name


def found(row: dict | None, what: str) -> dict:
    if row is None:
        raise HTTPException(404, f"no such {what}")
    return row
