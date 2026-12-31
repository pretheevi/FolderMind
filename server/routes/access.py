"""Who is asking: passwords, login sessions and API tokens.

The app signs in once and gets a cookie. An assistant or a script sends an API token
as "Authorization: Bearer fm_...". Only hashes of passwords, sessions and tokens are
saved."""
import hashlib
import hmac
import secrets
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

import settings
from db.database import DB, get_db
from db.spaces import viewer

COOKIE = "foldermind_session"
SESSION_DAYS = 7
APP_ORIGINS = {"http://localhost:5174"} if not settings.PUBLIC else set()  # the app in client/, in development
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, **SCRYPT).hex()}"


def check_password(password: str, saved: str) -> bool:
    salt, expected = saved.split("$")
    found = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **SCRYPT).hex()
    return hmac.compare_digest(found, expected)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def same_origin(request: Request) -> None:
    """A browser sends the cookie by itself, so a change must come from the app."""
    origin = request.headers.get("origin")
    if request.method in ("GET", "HEAD", "OPTIONS") or not origin or origin in APP_ORIGINS:
        return
    if urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="This request came from another website")


def signed_in(request: Request, db: DB = Depends(get_db, scope="function")) -> dict:
    """The user, also one who still has to choose a new password. `by` says how they
    proved who they are."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        user = db.execute(
            """UPDATE api_tokens t SET last_used_at = now() FROM users u
               WHERE t.token_hash = %s AND u.id = t.user_id AND u.active
               RETURNING u.id, u.username, u.role, u.must_change_password;""",
            (token_hash(token),)).fetchone()
        by = "token"
    else:
        same_origin(request)
        user = db.execute(
            """SELECT u.id, u.username, u.role, u.must_change_password
               FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = %s AND s.expires_at > now() AND u.active;""",
            (token_hash(request.cookies.get(COOKIE, "")),)).fetchone()
        by = "session"
    if not user:
        raise HTTPException(status_code=401, detail="Log in first")
    return {**user, "by": by}


def current_user(user: dict = Depends(signed_in)) -> dict:
    """What every endpoint but those for logging in asks for."""
    if user["must_change_password"]:
        raise HTTPException(status_code=403, detail="Choose a new password first")
    return user


async def as_viewer(user: dict = Depends(current_user)) -> dict:
    """Queries then show what this user may see. Async, so that the endpoint gets it too."""
    viewer.set(user)
    return user


def in_the_app(user: dict = Depends(current_user)) -> dict:
    """For accounts and tokens, which an API token must not be able to change."""
    if user["by"] != "session":
        raise HTTPException(status_code=403, detail="Log in to the app to do this")
    return user


def admin_only(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can do this")
    return user


def admin_in_the_app(user: dict = Depends(in_the_app)) -> dict:
    return admin_only(user)
