"""Signing in, users and API tokens."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from ..access import AccessError, Identity
from ..schemas import (
    ChangeUser,
    Code,
    CreatedToken,
    Done,
    Login,
    Me,
    NewPassword,
    NewToken,
    NewUser,
    TokenOut,
    UserOut,
)
from ..web import COOKIE, Admin, Who, same_origin
from .common import Shared, state

router = APIRouter(prefix="/api/v1", tags=["access"])


def _welcome(request: Request, response: Response, token: str, who: Identity) -> Me:
    response.set_cookie(COOKIE, token, max_age=7 * 86400, httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/")
    return Me(name=who.user, role=who.role, kind=who.kind)  # type: ignore[arg-type]


def _slow_down(request: Request, shared: Annotated[Any, Depends(state)], ) -> None:
    address = request.client.host if request.client else ""
    if not same_origin(request, shared):
        raise AccessError("ORIGIN_REFUSED", "This request came from another web page.")
    if not shared.limits["logins"].allow(address):
        raise AccessError("RATE_LIMITED", "Too many attempts to sign in. Wait a minute.")


@router.post("/auth/login", dependencies=[Depends(_slow_down)])
def login(body: Login, request: Request, response: Response, shared: Shared) -> Me:
    """Sign in with a name and a password. Sets a session cookie."""
    if not shared.limits["login"].allow(body.name):
        raise AccessError("RATE_LIMITED", "Too many attempts for this user. Wait a minute.")
    return _welcome(request, response, *shared.access.login(body.name, body.password))


@router.post("/auth/code", dependencies=[Depends(_slow_down)])
def redeem_code(body: Code, request: Request, response: Response, shared: Shared) -> Me:
    """Exchange the one-time code from `yantra studio` for a session."""
    return _welcome(request, response, *shared.access.redeem(body.code))


@router.post("/auth/logout")
def logout(who: Who, response: Response, shared: Shared) -> Done:
    """End this session."""
    shared.access.revoke(who, who.token_id)
    response.delete_cookie(COOKIE, path="/")
    return Done(done="signed out")


@router.get("/auth/me")
def me(who: Who) -> Me:
    """Who is signed in, and with which role."""
    return Me(name=who.user, role=who.role, kind=who.kind)  # type: ignore[arg-type]


@router.post("/auth/password")
def change_password(body: NewPassword, who: Who, shared: Shared) -> Done:
    """Your own password. Ends your other sessions and your API tokens."""
    if not shared.limits["login"].allow(who.user):
        raise AccessError("RATE_LIMITED", "Too many attempts. Wait a minute.")
    shared.access.change_password(who, body.current, body.new)
    return Done(done="changed")


@router.get("/auth/tokens", response_model=list[TokenOut])
def list_tokens(who: Who, shared: Shared) -> Any:
    """Your own sessions and API tokens."""
    return shared.access.tokens(who)


@router.post("/auth/tokens", response_model=CreatedToken, status_code=201)
def create_token(body: NewToken, who: Who, shared: Shared) -> Any:
    """Create an API token for a script. It can have your role or a lower one."""
    token, about = shared.access.create_token(who, body.label, body.role, body.days)
    return {"token": token, **about}


@router.delete("/auth/tokens/{token_id}")
def revoke_token(token_id: str, who: Who, shared: Shared) -> Done:
    """End one of your sessions, or make one of your API tokens invalid."""
    shared.access.revoke(who, token_id)
    return Done(done="revoked")


@router.get("/users", response_model=list[UserOut])
def list_users(who: Admin, shared: Shared) -> Any:
    """Everyone who may sign in, with role and last sign-in."""
    return shared.access.users()


@router.post("/users", response_model=UserOut, status_code=201)
def add_user(body: NewUser, who: Admin, shared: Shared) -> Any:
    """Name, password and role: viewer, operator or admin."""
    return shared.access.add_user(body.name, body.password, body.role, who.actor)


@router.patch("/users/{name}", response_model=UserOut)
def change_user(name: str, body: ChangeUser, who: Admin, shared: Shared) -> Any:
    """Change the role or the password, or lock the account. Ends the user's sessions."""
    return shared.access.update_user(name, who.actor, role=body.role, password=body.password, disabled=body.disabled)


@router.delete("/users/{name}")
def remove_user(name: str, who: Admin, shared: Shared) -> Done:
    """Ends the user's sessions and tokens. The last administrator cannot be removed."""
    shared.access.remove_user(name, who.actor)
    return Done(done=f"removed {name}")
