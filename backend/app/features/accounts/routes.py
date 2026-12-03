"""Accounts: signing in and out, your own account and access tokens, and the people who can sign in (`/users`: only for
admins, and only through the admin site; access.py, `admin_user`).

An admin adds people; the first admin is made on the server (cli.py). Visitors can make themselves a guest account while
an admin lets them (guests.py).
"""

import re
import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import limits, state
from app.access import Admin, Me
from app.core.http import ADMIN_HEADER, COOKIE, LOCAL, Con, check_origin, client_ip, found
from app.features.accounts.activity import UsageRepo, VisitRepo
from app.features.accounts.repo import API, SESSION, SESSION_DAYS, TokenRepo, UserRepo, ended
from app.features.accounts.security import PASSWORD_MAX, PASSWORD_MIN, Throttle, check_password, hash_password
from app.features.documents.repo import PdfRepo
from app.features.projects.repo import ProjectRepo
from app.features.projects.routes import delete_projects, remove_files

router = APIRouter(tags=["accounts"])

NAME_RE = r"^[A-Za-z0-9][A-Za-z0-9._-]{1,39}$"  # 2-40 characters: letters, digits, . _ -
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TOKEN_NAME_MAX = 100
TOKENS_MAX = 50  # per user

# Wrong passwords: for one name from one address, so nobody can lock someone else out from afar; for one address over
# all names; and for one name over all addresses, set high, against guessing from many at once.
throttle = Throttle(limit=10)
throttle_ip = Throttle(limit=30)
throttle_name = Throttle(limit=100)

Password = Annotated[str, Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)]


class Login(BaseModel):
    login: str = Field(min_length=1, max_length=254)  # a name or an email
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class NewPassword(BaseModel):
    current: str = Field(max_length=PASSWORD_MAX)
    new: Password


class Leave(BaseModel):
    password: str = Field(max_length=PASSWORD_MAX)


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=TOKEN_NAME_MAX)


class NewUser(BaseModel):
    name: str = Field(pattern=NAME_RE)
    email: str = Field(max_length=254)
    password: Password
    admin: bool = False


class SetPassword(BaseModel):
    password: Password


class SetSuspended(BaseModel):
    suspended: bool


class SetStorageLimit(BaseModel):
    mb: Annotated[int, Field(ge=0, le=10_000_000)] | None  # null: no limit


class SetPageLimit(BaseModel):
    limit: Annotated[int, Field(ge=0, le=1_000_000)] | None  # null: no limit


def _secure(request: Request) -> bool:
    """Whether the browser reached us over HTTPS: the proxies in front say so in X-Forwarded-Proto."""
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


def start_session(con: sqlite3.Connection, request: Request, response: Response, user: dict) -> None:
    """Sign the user in: a new session, in a cookie (HttpOnly, 30 days from the last use)."""
    with con:
        TokenRepo(con).prune()
        _, secret = TokenRepo(con).create(user["id"], SESSION)
    response.set_cookie(
        COOKIE,
        secret,
        max_age=SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=_secure(request),
        path="/",
    )


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, con: Con):
    """Sign in with a name or email and a password. Sets the session cookie."""
    check_origin(request)
    name, ip = body.login.strip().lower(), client_ip(request)
    keys = [(throttle, f"{name} {ip}"), (throttle_name, name)]
    if ip != LOCAL:  # everyone on the tailnet shares that one
        keys.append((throttle_ip, ip))
    if wait := max(t.retry_after(key) for t, key in keys):
        raise HTTPException(429, f"Too many attempts. Try again in {(wait + 59) // 60} min.")
    user, stored = UserRepo(con).password_of(body.login.strip())
    if not check_password(body.password, stored):
        for t, key in keys:
            t.failed(key)
        raise HTTPException(401, "That name or password isn't right.")
    if user["suspended"]:  # said only to someone who knows the password
        raise HTTPException(403, "This account is suspended. Ask the person who runs this server.")
    if ended(user):
        raise HTTPException(403, "This guest account has ended.")
    if ADMIN_HEADER in request.headers and not user["admin"]:
        raise HTTPException(403, "This account can't manage the server.")
    for t, key in keys[:2]:  # not the address's: signing in to one account mustn't reset guessing at others
        t.clear(key)
    start_session(con, request, response, user)
    return user


@router.post("/auth/logout", status_code=204)
def logout(request: Request, con: Con, user: Me):
    response = Response(status_code=204)
    if request.cookies.get(COOKIE):
        with con:
            TokenRepo(con).delete(user["token_id"])
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=_secure(request))
    return response


def _public(user: dict) -> dict:
    return {k: v for k, v in user.items() if k != "token_id"}


@router.get("/me")
def me(user: Me):
    """Who is signed in: {id, name, email, admin, created, guest_until, ...}. `guest_until` is null unless they're a guest."""
    return _public(user)


@router.get("/me/pages")
def my_pages(con: Con, user: Me):
    """The pages you had processed this month, or as a guest in all: {used, limit, resets}. `limit` is null if you have
    none, `resets` if you're a guest: theirs don't start again."""
    resets = None if user["guest_until"] else f"{limits.month_end():%Y-%m-%d %H:%M:%S}"
    return {"used": UsageRepo(con).used(user["id"]), "limit": user["page_limit"], "resets": resets}


@router.get("/me/storage")
def my_storage(con: Con, user: Me):
    """The bytes your documents' files take, and how many they may: {used, limit}. `limit` is null if you have none."""
    mb = user["storage_limit"]
    used = state.library.size(PdfRepo(con).owned_by(user["id"]))
    return {"used": used, "limit": None if mb is None else mb * limits.MB}


@router.put("/me/password", status_code=204)
def change_password(body: NewPassword, con: Con, user: Me):
    """Change your password. Signs you out everywhere else; access tokens keep working."""
    _, stored = UserRepo(con).password_of(user["name"])
    if not check_password(body.current, stored):
        raise HTTPException(422, "Your current password isn't right.")
    with con:
        UserRepo(con).set_password(user["id"], hash_password(body.new))
        TokenRepo(con).end_sessions(user["id"], keep=user["token_id"])
    return Response(status_code=204)


@router.post("/me/delete", status_code=204)
def delete_me(body: Leave, request: Request, con: Con, user: Me):
    """Delete your account and everything in it, now and for good. Asks for the password again, so that neither a browser
    left open nor an access token is enough. Not for admins: the server would be left without one."""
    if user["admin"]:
        raise HTTPException(409, "This account runs the server, so it can't be deleted here.")
    key = f"delete {user['id']}"
    if wait := throttle.retry_after(key):
        raise HTTPException(429, f"Too many attempts. Try again in {(wait + 59) // 60} min.")
    _, stored = UserRepo(con).password_of(user["name"])
    if not check_password(body.password, stored):
        throttle.failed(key)
        raise HTTPException(422, "Your password isn't right.")
    remove_user(con, user["id"])
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=_secure(request))
    return response


@router.get("/me/tokens")
def list_tokens(con: Con, user: Me):
    """Your access tokens, newest first: {id, name, created, used}. Their secrets are never shown again."""
    return TokenRepo(con).list(user["id"])


@router.post("/me/tokens")
def create_token(body: NewToken, con: Con, user: Me):
    """A new access token: {id, name, created, used, secret}. The secret is shown this once."""
    if user["guest_until"]:
        raise HTTPException(403, "Guest accounts can't have access tokens.")
    name = " ".join(body.name.split())
    if not name:
        raise HTTPException(422, "name is required")
    if len(TokenRepo(con).list(user["id"])) >= TOKENS_MAX:
        raise HTTPException(409, f"You have {TOKENS_MAX} tokens; revoke one first.")
    with con:
        token, secret = TokenRepo(con).create(user["id"], API, name)
    return {k: v for k, v in token.items() if k not in ("user_id", "kind")} | {"secret": secret}


@router.delete("/me/tokens/{token_id}", status_code=204)
def revoke_token(token_id: str, con: Con, user: Me):
    token = TokenRepo(con).get(token_id)
    found(token if token and token["user_id"] == user["id"] and token["kind"] == API else None, "token")
    with con:
        TokenRepo(con).delete(token_id)
    return Response(status_code=204)


def _people(con: sqlite3.Connection) -> list[dict]:
    visits, pages, sizes = VisitRepo(con).by_user(), UsageRepo(con).by_user(), {}
    for user_id, pdf_id in PdfRepo(con).owners():
        sizes[user_id] = sizes.get(user_id, 0) + state.library.size([pdf_id])
    return [
        u | {"pages": pages.get(u["id"], 0), "bytes": sizes.get(u["id"], 0), "visits": visits.get(u["id"], [])}
        for u in UserRepo(con).list()
    ]


def _someone_else(con: sqlite3.Connection, user_id: str, admin: dict, what: str) -> dict:
    """The user, whom the admin is about to shut out: never themselves."""
    if user_id == admin["id"]:
        raise HTTPException(409, f"You can't {what} yourself.")
    return found(UserRepo(con).get(user_id), "user")


def remove_user(con: sqlite3.Connection, user_id: str) -> None:
    """The user and everything of theirs, files included."""
    with con:
        pdf_ids = delete_projects(con, ProjectRepo(con).ids(user_id))
        UserRepo(con).delete(user_id)
    remove_files(pdf_ids)


@router.get("/users")
def list_users(con: Con, _: Admin):
    """Everyone who can sign in, with how many `projects` and `documents` each has, the `bytes` those take and their
    `storage_limit` in MB (null: none), when they were last `seen`, the `pages` they had processed this month and their
    `page_limit` (null: none), and their `visits`
    in the last 30 days ({ip, first, last}; ip is 'local' from this server's own network)."""
    return _people(con)


@router.post("/users")
def create_user(body: NewUser, con: Con, _: Admin):
    """Add someone. They sign in with this name or email and password, and can change the password themselves."""
    email = body.email.strip()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "That email address doesn't look right.")
    with con:
        if taken := UserRepo(con).taken(body.name, email):
            raise HTTPException(409, f"Someone already has that {taken}.")
        user = UserRepo(con).create(body.name, email, hash_password(body.password), body.admin)
    return next(p for p in _people(con) if p["id"] == user["id"])


@router.put("/users/{user_id}/password", status_code=204)
def reset_password(user_id: str, body: SetPassword, con: Con, _: Admin):
    """Set someone's password, e.g. when they've forgotten theirs. Signs them out everywhere."""
    with con:
        found(UserRepo(con).get(user_id), "user")
        UserRepo(con).set_password(user_id, hash_password(body.password))
        TokenRepo(con).end_sessions(user_id)
    return Response(status_code=204)


@router.put("/users/{user_id}/suspended", status_code=204)
def suspend_user(user_id: str, body: SetSuspended, con: Con, admin: Admin):
    """Shut someone out, or let them back in. While suspended, their sessions and access tokens are refused from the
    next request on and their documents wait, but nothing is deleted."""
    with con:  # commit before touching the queue: the pipeline looks here before it enqueues anything
        _someone_else(con, user_id, admin, "suspend")
        UserRepo(con).set_suspended(user_id, body.suspended)
    if body.suspended:
        state.pipe.pause(user_id)  # afterwards the reconciler picks their documents up again
    return Response(status_code=204)


@router.put("/users/{user_id}/page-limit", status_code=204)
def set_page_limit(user_id: str, body: SetPageLimit, con: Con, _: Admin):
    """How many pages someone may have processed a month, from now on and including this month."""
    with con:
        found(UserRepo(con).get(user_id), "user")
        UserRepo(con).set_page_limit(user_id, body.limit)
    return Response(status_code=204)


@router.put("/users/{user_id}/storage-limit", status_code=204)
def set_storage_limit(user_id: str, body: SetStorageLimit, con: Con, _: Admin):
    """How many MB someone's files may take. Below what they have now, nothing is deleted: they just can't add more."""
    with con:
        found(UserRepo(con).get(user_id), "user")
        UserRepo(con).set_storage_limit(user_id, body.mb)
    return Response(status_code=204)


@router.post("/users/{user_id}/reset-pages", status_code=204)
def reset_pages(user_id: str, con: Con, _: Admin):
    """Give someone their whole month's pages again. Their limit stays as it is."""
    with con:
        found(UserRepo(con).get(user_id), "user")
        UsageRepo(con).reset(user_id)
    return Response(status_code=204)


@router.post("/users/{user_id}/sign-out", status_code=204)
def sign_out_user(user_id: str, con: Con, admin: Admin):
    """Sign someone out everywhere and revoke their access tokens, e.g. when a device or a token was lost."""
    with con:
        _someone_else(con, user_id, admin, "sign out")
        TokenRepo(con).end_all(user_id)
    return Response(status_code=204)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: str, con: Con, admin: Admin):
    """Remove someone with their whole library: projects, documents, notes, chats and access tokens."""
    _someone_else(con, user_id, admin, "remove")
    remove_user(con, user_id)
    return Response(status_code=204)
