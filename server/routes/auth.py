"""Logging in and out, passwords, API tokens, and the accounts an admin manages."""
import hmac
import secrets
import time
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from psycopg.errors import UniqueViolation

import settings
from db import spaces
from db.database import DB, get_db
from routes.access import (COOKIE, SESSION_DAYS, admin_in_the_app, check_password, hash_password, in_the_app,
                           same_origin, signed_in, token_hash)

router = APIRouter(dependencies=[Depends(same_origin)])

SHORTEST = 8  # characters of a password
TRIES, WAIT = 10, 300  # wrong passwords for one name, then so many seconds of waiting
_failed: dict[str, list[float]] = {}
_NOBODY = hash_password(secrets.token_hex())  # so an unknown name takes as long as a known one

Role = Literal["admin", "editor", "member"]
Password = Field(min_length=SHORTEST, max_length=200)
# the changes are saved before the reply is sent, so the next request sees them
Database = Depends(get_db, scope="function")


class NewAccount(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9._-]{2,40}$")
    password: str = Password
    setup_key: str = Field("", max_length=200)  # for the first account of a public server


class NewUser(NewAccount):
    role: Role = "member"


class Login(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=200)


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    password: str = Password


class UserChange(BaseModel):
    role: Optional[Role] = None
    active: Optional[bool] = None
    password: Optional[str] = Field(None, min_length=SHORTEST, max_length=200)  # a temporary one


class NewToken(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def public(db: DB, user_id: UUID) -> dict:
    return db.execute(
        """SELECT u.id, u.username, u.role, u.active, u.must_change_password,
                  (SELECT max(at) FROM auth_log l WHERE l.user_id = u.id AND l.action = 'password reset')
                      AS password_reset_at
           FROM users u WHERE u.id = %s;""", (user_id,)).fetchone()


def add_user(db: DB, username: str, password: str, role: str, temporary: bool) -> UUID:
    try:
        with db.connection.transaction():
            user_id = db.execute(
                """INSERT INTO users (username, password_hash, role, must_change_password)
                   VALUES (%s, %s, %s, %s) RETURNING id;""",
                (username.lower(), hash_password(password), role, temporary)).fetchone()["id"]
            if spaces.exist(db):
                spaces.home(db, user_id)
            return user_id
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="That user name is taken") from None


def start_session(db: DB, response: Response, user_id: UUID) -> None:
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at <= now();")
    db.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + %s * interval '1 day');",
               (token_hash(token), user_id, SESSION_DAYS))
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict", path="/",
                        secure=settings.PUBLIC)  # a public server is reached by HTTPS


def nobody_yet(db: DB) -> bool:
    return not db.execute("SELECT EXISTS (SELECT 1 FROM users) AS found;").fetchone()["found"]


@router.get("/status")
def status(request: Request, db: DB = Database):
    """What the app shows first: making the first account, logging in, or the desktop."""
    try:
        user = public(db, signed_in(request, db)["id"])
    except HTTPException:
        user = None
    return {"setup": nobody_yet(db), "user": user, "needs_key": bool(settings.SETUP_KEY or settings.PUBLIC)}


@router.post("/setup", status_code=201)
def setup(body: NewAccount, response: Response, db: DB = Database):
    """The first account, which is an admin. Only while there are no users."""
    if (settings.SETUP_KEY or settings.PUBLIC) and not (
            settings.SETUP_KEY and hmac.compare_digest(body.setup_key.encode(), settings.SETUP_KEY.encode())):
        raise HTTPException(status_code=403, detail="Wrong setup key. It is FOLDERMIND_SETUP_KEY on the server.")
    db.execute("SELECT pg_advisory_xact_lock(hashtext('foldermind first user'));")
    if not nobody_yet(db):
        raise HTTPException(status_code=409, detail="FolderMind already has an account. Log in.")
    user_id = add_user(db, body.username, body.password, "admin", temporary=False)
    start_session(db, response, user_id)
    return public(db, user_id)


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: DB = Database):
    name = body.username.strip().lower()
    address = f"from {request.client.host if request.client else ''}"  # no user name has a space
    since = time.monotonic() - WAIT
    recent = [at for at in _failed.get(name, []) if at > since]
    there = [at for at in _failed.get(address, []) if at > since]
    if len(recent) >= TRIES or len(there) >= TRIES * 5:
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Wait five minutes.")
    user = db.execute("SELECT id, password_hash, active FROM users WHERE username = %s;", (name,)).fetchone()
    right = check_password(body.password, user["password_hash"] if user else _NOBODY)
    if not (user and right and user["active"]):
        _failed[name] = [*recent, time.monotonic()]
        _failed[address] = [*there, time.monotonic()]
        raise HTTPException(status_code=401, detail="Wrong user name or password")
    _failed.pop(name, None)
    start_session(db, response, user["id"])
    return public(db, user["id"])


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: DB = Database):
    db.execute("DELETE FROM sessions WHERE token_hash = %s;", (token_hash(request.cookies.get(COOKIE, "")),))
    response.delete_cookie(COOKIE, path="/")


@router.post("/password")
def change_password(body: NewPassword, response: Response, user: dict = Depends(signed_in), db: DB = Database):
    """Ends every other login of this user."""
    if user["by"] != "session":
        raise HTTPException(status_code=403, detail="Log in to the app to do this")
    saved = db.execute("SELECT password_hash FROM users WHERE id = %s;", (user["id"],)).fetchone()
    if not check_password(body.current, saved["password_hash"]):
        raise HTTPException(status_code=400, detail="The current password is wrong")
    if body.password == body.current:
        raise HTTPException(status_code=400, detail="Choose a different password")
    db.execute("UPDATE users SET password_hash = %s, must_change_password = false WHERE id = %s;",
               (hash_password(body.password), user["id"]))
    db.execute("DELETE FROM sessions WHERE user_id = %s;", (user["id"],))
    start_session(db, response, user["id"])
    return public(db, user["id"])


@router.get("/tokens")
def tokens(user: dict = Depends(in_the_app), db: DB = Database):
    return db.execute("""SELECT id, name, created_at, last_used_at FROM api_tokens
                         WHERE user_id = %s ORDER BY created_at;""", (user["id"],)).fetchall()


@router.post("/tokens", status_code=201)
def create_token(body: NewToken, user: dict = Depends(in_the_app), db: DB = Database):
    """The token is in this reply and nowhere else."""
    token = f"fm_{secrets.token_urlsafe(32)}"
    saved = db.execute("""INSERT INTO api_tokens (user_id, name, token_hash) VALUES (%s, %s, %s)
                          RETURNING id, name, created_at;""", (user["id"], body.name, token_hash(token))).fetchone()
    return {**saved, "token": token}


@router.delete("/tokens/{token_id}", status_code=204)
def delete_token(token_id: UUID, user: dict = Depends(in_the_app), db: DB = Database):
    if not db.execute("DELETE FROM api_tokens WHERE id = %s AND user_id = %s RETURNING id;",
                      (token_id, user["id"])).fetchone():
        raise HTTPException(status_code=404, detail="Token not found")


@router.get("/users")
def users(user: dict = Depends(admin_in_the_app), db: DB = Database):
    return db.execute("""SELECT id, username, role, active, must_change_password FROM users
                         ORDER BY username;""").fetchall()


@router.post("/users", status_code=201)
def create_user(body: NewUser, user: dict = Depends(admin_in_the_app), db: DB = Database):
    """With a temporary password, which they change when they first log in."""
    created = add_user(db, body.username, body.password, body.role, temporary=True)
    record(db, user["id"], created, "user created")
    return public(db, created)


def record(db: DB, actor: UUID, user_id: UUID, action: str) -> None:
    db.execute("INSERT INTO auth_log (actor_id, user_id, action) VALUES (%s, %s, %s);", (actor, user_id, action))


@router.patch("/users/{user_id}")
def change_user(user_id: UUID, body: UserChange, user: dict = Depends(admin_in_the_app), db: DB = Database):
    if not public(db, user_id):
        raise HTTPException(status_code=404, detail="User not found")
    if user_id == user["id"]:  # so there is always an admin
        raise HTTPException(status_code=400, detail="Ask another admin to change your own account")
    if body.role:
        db.execute("UPDATE users SET role = %s WHERE id = %s;", (body.role, user_id))
        record(db, user["id"], user_id, f"role {body.role}")
    if body.active is not None:
        db.execute("UPDATE users SET active = %s WHERE id = %s;", (body.active, user_id))
        record(db, user["id"], user_id, "enabled" if body.active else "disabled")
    if body.password:
        db.execute("UPDATE users SET password_hash = %s, must_change_password = true WHERE id = %s;",
                   (hash_password(body.password), user_id))
        record(db, user["id"], user_id, "password reset")
    if body.password or body.active is False:  # nothing made before still works
        db.execute("DELETE FROM sessions WHERE user_id = %s;", (user_id,))
        db.execute("DELETE FROM api_tokens WHERE user_id = %s;", (user_id,))
    return public(db, user_id)
