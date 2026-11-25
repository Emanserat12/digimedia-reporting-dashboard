"""Sign-in endpoints (MANIFESTO S15). Active only when ``DASH_AUTH_USERS`` is set."""

from __future__ import annotations

import json
import logging
import math

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.auth import MAX_PASSWORD_LENGTH, AuthService, SignInThrottle

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
logger = logging.getLogger("app.auth")

# A sign-in body is two short strings; anything bigger is not one.
MAX_BODY_BYTES = 4096
UNKNOWN_ADDRESS = "unknown"


class SignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class SessionInfo(BaseModel):
    auth_required: bool
    authenticated: bool
    username: str | None = None


def _service(request: Request) -> AuthService | None:
    return getattr(request.app.state, "auth", None)


def _address(request: Request) -> str:
    return request.client.host if request.client else UNKNOWN_ADDRESS


async def _read_body(request: Request) -> SignInRequest:
    """The JSON body, read under a small cap so a huge password field never reaches memory."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Send the sign-in as JSON.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail="That sign-in request is too large.")
    try:
        return SignInRequest.model_validate(json.loads(body))
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Enter your username and password.") from exc


@router.get("/session")
def session(request: Request) -> SessionInfo:
    """Who is signed in, and whether this deployment asks people to sign in at all."""
    auth = _service(request)
    if auth is None:
        return SessionInfo(auth_required=False, authenticated=True)
    live = auth.read(request.cookies.get(auth.cookie_name, ""))
    return SessionInfo(auth_required=True, authenticated=live is not None, username=live.username if live else None)


@router.post("/login")
async def login(request: Request, response: Response) -> SessionInfo:
    auth = _service(request)
    if auth is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Sign-in is not enabled on this deployment.")
    throttle: SignInThrottle = request.app.state.sign_in_throttle

    credentials = await _read_body(request)
    address = _address(request)
    wait = throttle.attempt(credentials.username, address)
    if wait is not None:
        minutes = max(1, math.ceil(wait / 60))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many sign-in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )

    username = await run_in_threadpool(auth.check_credentials, credentials.username, credentials.password)
    if username is None:
        # The typed name is not logged: people sometimes paste a password into the wrong box.
        logger.warning("sign-in refused (account exists: %s) from %s", auth.knows(credentials.username), address)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="The username or password is not right.")

    throttle.forgive(credentials.username, address)
    response.headers.append("set-cookie", auth.set_cookie(auth.issue(username)))
    return SessionInfo(auth_required=True, authenticated=True, username=username)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response) -> None:
    """Ends this browser's session. Safe to call when nobody is signed in."""
    auth = _service(request)
    if auth is not None:
        response.headers.append("set-cookie", auth.clear_cookie())
