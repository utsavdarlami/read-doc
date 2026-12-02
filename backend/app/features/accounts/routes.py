"""Accounts: signing in and out, your own account and access tokens, and (for admins) the people who can sign in.

There is no sign-up: an admin adds people. The first admin is made on the server (`python -m app.accounts add`).
"""

import re
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.access import Admin, Me
from app.core.http import COOKIE, Con, check_origin, found
from app.features.accounts.repo import API, SESSION, SESSION_DAYS, TokenRepo, UserRepo
from app.features.accounts.security import PASSWORD_MAX, PASSWORD_MIN, Throttle, check_password, hash_password
from app.features.projects.repo import ProjectRepo
from app.features.projects.routes import delete_projects, remove_files

router = APIRouter(tags=["accounts"])

NAME_RE = r"^[A-Za-z0-9][A-Za-z0-9._-]{1,39}$"  # 2-40 characters: letters, digits, . _ -
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TOKEN_NAME_MAX = 100
TOKENS_MAX = 50  # per user

throttle = Throttle()

Password = Annotated[str, Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)]


class Login(BaseModel):
    login: str = Field(min_length=1, max_length=254)  # a name or an email
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)


class NewPassword(BaseModel):
    current: str = Field(max_length=PASSWORD_MAX)
    new: Password


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=TOKEN_NAME_MAX)


class NewUser(BaseModel):
    name: str = Field(pattern=NAME_RE)
    email: str = Field(max_length=254)
    password: Password
    admin: bool = False


class SetPassword(BaseModel):
    password: Password


def _secure(request: Request) -> bool:
    """Whether the browser reached us over HTTPS: the proxies in front say so in X-Forwarded-Proto."""
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, con: Con):
    """Sign in with a name or email and a password. Sets the session cookie (HttpOnly, 30 days from the last use)."""
    check_origin(request)
    key = body.login.strip().lower()
    if wait := throttle.retry_after(key):
        raise HTTPException(429, f"Too many attempts. Try again in {(wait + 59) // 60} min.")
    user, stored = UserRepo(con).password_of(body.login.strip())
    if not check_password(body.password, stored):
        throttle.failed(key)
        raise HTTPException(401, "That name or password isn't right.")
    throttle.clear(key)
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
    """Who is signed in: {id, name, email, admin, created}."""
    return _public(user)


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


@router.get("/me/tokens")
def list_tokens(con: Con, user: Me):
    """Your access tokens, newest first: {id, name, created, used}. Their secrets are never shown again."""
    return TokenRepo(con).list(user["id"])


@router.post("/me/tokens")
def create_token(body: NewToken, con: Con, user: Me):
    """A new access token: {id, name, created, used, secret}. The secret is shown this once."""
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


@router.get("/users")
def list_users(con: Con, _: Admin):
    """Everyone who can sign in, with how many projects and documents each has."""
    return UserRepo(con).list()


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
    return user | {"projects": 0, "documents": 0}


@router.put("/users/{user_id}/password", status_code=204)
def reset_password(user_id: str, body: SetPassword, con: Con, _: Admin):
    """Set someone's password, e.g. when they've forgotten theirs. Signs them out everywhere."""
    with con:
        found(UserRepo(con).get(user_id), "user")
        UserRepo(con).set_password(user_id, hash_password(body.password))
        TokenRepo(con).end_sessions(user_id)
    return Response(status_code=204)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: str, con: Con, admin: Admin):
    """Remove someone with their whole library: projects, documents, notes, chats and access tokens."""
    if user_id == admin["id"]:
        raise HTTPException(409, "You can't remove yourself.")
    with con:
        found(UserRepo(con).get(user_id), "user")
        pdf_ids = delete_projects(con, ProjectRepo(con).ids(user_id))
        UserRepo(con).delete(user_id)
    remove_files(pdf_ids)
    return Response(status_code=204)
