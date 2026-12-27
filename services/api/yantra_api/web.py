"""What every request passes through: host and origin checks, limits, identity, headers, error format."""

from __future__ import annotations

import ipaddress
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from yantrastack import errors
from yantrastack.errors import YantraError

from .access import AccessError, Identity, Limiter

if TYPE_CHECKING:
    from .app import State

log = logging.getLogger("yantra.api")
COOKIE = "yantra_session"
SMALL, LARGE = 1 << 20, 256 << 20  # request bodies: normal, and package uploads
UPLOADS = ("/api/v1/apps/packages", "/api/v1/system/updates", "/api/v1/firmware/packages", "/api/v1/ai/models")
POLICY = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
          "connect-src 'self' ws: wss:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

STATUS: list[tuple[type[YantraError], int]] = [
    (errors.ConnectionFailed, 503), (errors.PermissionDenied, 403), (errors.DeviceUnavailable, 409), (errors.ResourceBusy, 409), (errors.SafetyRefused, 409),
    (errors.InvalidArguments, 422), (errors.TaskRefused, 422)]
CODES = {"UNAUTHENTICATED": 401, "WRONG_PASSWORD": 401, "INVALID_CODE": 401, "PERMISSION_DENIED": 403, "ORIGIN_REFUSED": 403, "RATE_LIMITED": 429, "TOO_LARGE": 413, "DATABASE_UNAVAILABLE": 503,
         "USER_EXISTS": 409, "LAST_ADMIN": 409, "DEVICE_EXISTS": 409, "APP_RUNNING": 409, "TASKS_RUNNING": 409, "BUSY": 409, "APP_NOT_RUNNING": 409, "TASK_NOT_ACTIVE": 409, "INVALID_TRANSITION": 409, "NOT_INSTALLED": 501, "INTERNAL": 500,
         "NOT_A_MEMBER": 401, "REMOVED_FROM_FLEET": 403, "CLOCK_OFF": 409, "REPEATED_REQUEST": 409, "NAME_TAKEN": 409, "NOT_IN_A_FLEET": 409}


def status_of(exc: YantraError) -> int:
    if exc.code in CODES:
        return CODES[exc.code]
    if exc.code.startswith("UNKNOWN_") and exc.code not in ("UNKNOWN_PARAM", "UNKNOWN_OBJECT", "UNKNOWN_LOCATION"):
        return 404
    return next((status for kind, status in STATUS if isinstance(exc, kind)), 400)


def problem(code: str, message: str, status: int, details: dict[str, Any] | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "details": details or {}}}, status)


class Metrics:
    """Counts requests for /metrics, by route and not by address, so the number of series stays small."""

    def __init__(self) -> None:
        self.requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self.seconds: dict[tuple[str, str], float] = defaultdict(float)
        self.streams = 0


def is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


class Guard:
    """Runs before routing, for HTTP and WebSocket alike."""

    def __init__(self, app: ASGIApp, state: State) -> None:
        self.app, self.state = app, state

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        c = HTTPConnection(scope)
        host = urlsplit(f"//{c.headers.get('host', '')}").hostname or ""
        # A web page elsewhere can point its own name at this computer. Its requests carry that name, and never a bare address.
        if host not in self.state.settings.hosts and not (self.state.settings.any_address and is_address(host)):
            return await self.refuse(scope, receive, send, problem("HOST_REFUSED", f"This service does not answer as {host[:80]}. Allow the name with --allow-host.", 421))
        address = c.client.host if c.client else ""
        if not self.state.limits["general"].allow(address):
            return await self.refuse(scope, receive, send, problem("RATE_LIMITED", "Too many requests. Wait a moment.", 429))
        if scope["type"] == "websocket":
            return await self.app(scope, receive, send)

        path, limit = scope["path"], LARGE if scope["path"].startswith(UPLOADS) else SMALL
        length = c.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > limit:
            return await self.refuse(scope, receive, send, problem("TOO_LARGE", f"The request is larger than {limit >> 20} MB.", 413))
        received, status, started = 0, 500, time.perf_counter()

        async def bounded() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise AccessError("TOO_LARGE", f"The request is larger than {limit >> 20} MB.")
            return message

        async def guarded(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                extra = {"x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "x-frame-options": "DENY", "cross-origin-opener-policy": "same-origin", "cross-origin-resource-policy": "same-origin",
                         "permissions-policy": "camera=(), microphone=(), geolocation=()", "content-security-policy": POLICY}
                if path.startswith("/api/"):
                    extra["cache-control"] = "no-store"
                if scope["scheme"] == "https":
                    extra["strict-transport-security"] = "max-age=31536000"
                present = {k for k, _ in message["headers"]}
                message["headers"] = [*message["headers"], *((k.encode(), v.encode()) for k, v in extra.items() if k.encode() not in present)]
            await send(message)
        try:
            await self.app(scope, bounded, guarded)
        finally:
            route = getattr(scope.get("route"), "path", "other")
            self.state.metrics.requests[(scope["method"], route, status)] += 1
            self.state.metrics.seconds[(scope["method"], route)] += time.perf_counter() - started

    async def refuse(self, scope: Scope, receive: Receive, send: Send, response: JSONResponse) -> None:
        if scope["type"] == "websocket":
            await receive()
            return await send({"type": "websocket.close", "code": 1008, "reason": "refused"})
        await response(scope, receive, send)


def same_origin(c: HTTPConnection, state: State) -> bool:
    """Whether a browser request comes from Studio itself. Other clients send no Origin."""
    origin = c.headers.get("origin")
    if origin is None:
        return c.headers.get("sec-fetch-site", "none") in ("same-origin", "none")
    return urlsplit(origin).netloc == c.headers.get("host") or origin in state.settings.origins


def identify(c: HTTPConnection, *, changes: bool) -> Identity:
    state: State = c.app.state.yantra
    scheme, _, bearer = c.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and bearer:
        token = bearer.strip()
    else:
        token = c.cookies.get(COOKIE, "")
        # A cookie is sent by the browser on its own, so the page that asks has to be ours.
        if token and changes and not same_origin(c, state):
            raise AccessError("ORIGIN_REFUSED", "This request came from another web page.")
    who = state.access.check(token) if token else None
    if who is None:
        raise AccessError("UNAUTHENTICATED", "Sign in first. On this computer: yantra studio")
    return who


def current(request: Request) -> Identity:
    who = identify(request, changes=request.method not in ("GET", "HEAD", "OPTIONS"))
    limits: dict[str, Limiter] = request.app.state.yantra.limits
    if not limits["person"].allow(who.token_id):
        raise AccessError("RATE_LIMITED", "Too many requests. Wait a moment.")
    return who


def needs(role: str) -> Callable[[Identity], Identity]:
    def check(who: Annotated[Identity, Depends(current)]) -> Identity:
        who.require(role)
        return who
    return check


Who = Annotated[Identity, Depends(current)]
Operator = Annotated[Identity, Depends(needs("operator"))]
Admin = Annotated[Identity, Depends(needs("admin"))]


def install_error_handlers(app: FastAPI) -> None:
    async def yantra(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, YantraError)
        return problem(exc.code, exc.message, status_of(exc), exc.details)

    async def invalid(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        issues = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()]
        return problem("INVALID_REQUEST", "; ".join(f"{i['field'] or 'body'}: {i['message']}" for i in issues)[:500], 422, {"issues": issues})

    async def http(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, HTTPException)
        return problem("NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR", str(exc.detail), exc.status_code)

    async def database(_: Request, exc: Exception) -> JSONResponse:
        log.error("Database error: %s", str(exc.__cause__ or exc).splitlines()[0])
        return problem("DATABASE_UNAVAILABLE", "The database does not answer. Live control of the robots is not affected.", 503)

    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("Unexpected error in %s %s", request.method, request.url.path, exc_info=exc)
        return problem("INTERNAL", "Unexpected error. Details are in the log of this service.", 500)

    handlers: list[tuple[type[Exception], Callable[[Request, Exception], Awaitable[JSONResponse]]]] = [
        (YantraError, yantra), (RequestValidationError, invalid), (HTTPException, http), (SQLAlchemyError, database), (Exception, unexpected)]
    for kind, handler in handlers:
        app.add_exception_handler(kind, handler)
