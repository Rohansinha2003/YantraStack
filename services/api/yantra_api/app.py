"""Puts the service together."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import Scope
from yantra_ai.models import Registry
from yantrastack import __version__
from yantrastack.paths import root

from .access import Access, Limiter, Vault
from .db import Database, default_url
from .edge import Edge
from .fleet import Hub, Member
from .mirror import Mirror
from .web import Guard, Metrics, install_error_handlers

log = logging.getLogger("yantra.api")


@dataclass
class Settings:
    home: Path
    database_url: str = ""
    hosts: set[str] = field(default_factory=lambda: {"127.0.0.1", "localhost", "::1"})
    any_address: bool = False  # listening on every address, so each of them is a right name for this service
    origins: set[str] = field(default_factory=set)  # only for developing Studio on another port
    studio: Path | None = None
    certificate: Path | None = None  # shown to whoever lets another computer join


class State:
    """Everything the routes share."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.database_url or default_url(settings.home))
        self.edge = Edge(settings.home)
        self.access = Access(self.db)
        self.vault = Vault(settings.home)
        self.mirror = Mirror(self.db, self.edge, self.access)
        self.hub, self.member = Hub(self.db, self.access), Member(settings.home, self.edge)
        self.metrics = Metrics()
        self.models = Registry(settings.home)
        self.trackers: dict[tuple[str, str, str], Any] = {}  # session, device, camera -> tracker and when it was last used
        self.tracking = threading.Lock()
        self.limits = {"general": Limiter(100, 400), "person": Limiter(60, 240), "login": Limiter(1 / 12, 5), "logins": Limiter(1 / 3, 20)}


def studio_folder() -> Path | None:
    places = [root() / "share" / "studio", root() / "apps" / "studio" / "out"]
    return next((p for p in places if (p / "index.html").is_file()), None)


class Studio(StaticFiles):
    """The exported pages. Hashed files may be cached for ever, pages must be asked for again."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path.split("/")[0] == "api":  # an unknown address of the API, which answers programs and not people
            raise HTTPException(404, "There is no such address.")
        response = await super().get_response(path, scope)
        response.headers["cache-control"] = "public, max-age=31536000, immutable" if path.startswith("_next/static/") else "no-cache"
        return response


def create_app(settings: Settings) -> FastAPI:
    from .routes import ALL

    state = State(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        state.db.upgrade()
        state.mirror.start()
        state.member.start()
        try:
            yield
        finally:
            state.member.stop()
            state.mirror.stop()
            state.edge.close()
            state.db.close()

    app = FastAPI(title="YantraStack API", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json", generate_unique_id_function=_operation_id,
                  description="Local control and history of robots. Sign in with a session cookie, or send an API token as `Authorization: Bearer`. Errors have the form `{\"error\": {\"code\", \"message\", \"details\"}}`.")
    app.state.yantra = state
    app.add_middleware(Guard, state=state)
    install_error_handlers(app)
    for router in ALL:
        for route in router.routes:
            if isinstance(route, APIRoute):
                route.summary = re.sub(r"\bai\b", "AI", route.name.replace("_", " ").capitalize(), flags=re.I)
        app.include_router(router)
    settings.studio = settings.studio or studio_folder()
    if settings.studio:
        app.mount("/", Studio(directory=settings.studio, html=True), name="studio")
    return app


def _operation_id(route: APIRoute) -> str:
    return route.name
