"""The connection to the runtime on this computer. Every call carries the person it is made for, and
the runtime applies that person's role, so this service cannot grant more than the runtime allows."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

from yantrastack.client import Runtime
from yantrastack.errors import ConnectionFailed

from .access import Identity

Json = dict[str, Any]


class Edge:
    def __init__(self, home: Path) -> None:
        self.home = home
        self._runtime: Runtime | None = None
        self._lock = threading.Lock()

    def open(self, who: Identity | None = None) -> Runtime:
        """A connection of its own, for long streams and for helpers that take a runtime."""
        try:
            token = (self.home / "run" / "admin.token").read_text().strip()
        except OSError:
            raise ConnectionFailed("RUNTIME_UNREACHABLE", "The runtime is not running. Start it with: yantra start") from None
        return Runtime(self.home / "run" / "yantrad.sock", token, act_as=(who.actor, who.role) if who else None)

    @property
    def shared(self) -> Runtime:
        with self._lock:
            if self._runtime is None or self._runtime.closed:
                self._runtime = self.open()
            return self._runtime

    async def call(self, who: Identity, method: str, **params: Any) -> Any:
        runtime = self._runtime if self._runtime and not self._runtime.closed else await asyncio.to_thread(lambda: self.shared)
        future = runtime.submit(method, _as={"actor": who.actor, "role": who.role}, **params)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), 120)
        except TimeoutError:
            raise ConnectionFailed("RUNTIME_TIMEOUT", f"The runtime did not answer {method}.") from None

    def close(self) -> None:
        with self._lock:
            if self._runtime:
                self._runtime.close()
                self._runtime = None
