"""What every route uses: a database connection per request, the sign-in cookie's name, the check that a change
comes from the app's own pages, and small helpers for request bodies and 404s."""

import os
import sqlite3
from collections.abc import Iterator
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import state

COOKIE = "dr_session"
# The admin site (frontend/src/admin) sends this with every request. The app's own address, which is public, strips it
# (frontend/Caddyfile), so from there nobody can manage the server, whatever they signed in with.
ADMIN_HEADER = "x-reader-admin"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Other addresses the app may be opened from. The default is for development; compose.yml sets none.
CORS_ORIGINS = [o for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o]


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


# Where our own proxies (and devices on this network) are: an address outside these is a visitor's.
INSIDE_V4 = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")
INSIDE_V6 = ("::1/128", "fc00::/7", "fe80::/10")
INSIDE = [ip_network(n) for n in (*INSIDE_V4, *INSIDE_V6)]
LOCAL = "local"  # no outside address: this PC, its network, or the tailnet (tailscale serve passes no address on)


def _address(text: str) -> IPv4Address | IPv6Address | None:
    try:
        ip = ip_address(text.strip())
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def client_ip(request: Request) -> str:
    """Where the request came from: the last address outside our own network. Each proxy adds the one it saw to the
    end of X-Forwarded-For, so whatever a visitor puts there themselves comes before their real address and is never
    reached. An IPv6 address is cut to its /64: one home or phone has that many, and changes among them."""
    chain = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
    chain.append(request.client.host if request.client else "")
    for text in reversed(chain):
        ip = _address(text)
        if ip is not None and not any(ip in net for net in INSIDE):
            return str(ip) if ip.version == 4 else str(ip_network((ip, 64), strict=False))
    return LOCAL


NAME_MAX = 255  # characters, of a project or document: a document's name is part of each of its search chunks


class Named(BaseModel):
    name: str = Field(max_length=NAME_MAX)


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
