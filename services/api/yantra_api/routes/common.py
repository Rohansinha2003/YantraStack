"""Small things every route module uses."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import Depends
from starlette.requests import HTTPConnection

if TYPE_CHECKING:
    from ..app import State
    Shared = Annotated[State, Depends()]


def state(connection: HTTPConnection) -> Any:
    return connection.app.state.yantra


if not TYPE_CHECKING:
    Shared = Annotated[Any, Depends(state)]
