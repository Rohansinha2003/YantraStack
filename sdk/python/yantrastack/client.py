"""Connection to the local runtime. One background thread reads replies and events."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import queue
import socket
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

from .errors import ConnectionFailed, from_code
from .units import to_json

Json = dict[str, Any]
Listener = Callable[[Json], None]


def home_dir() -> Path:
    return Path(os.environ.get("YANTRA_HOME") or Path.home() / ".yantra")


class Subscription:
    """A stream of events or telemetry. Close it, or use it in a ``with`` block."""

    def __init__(self, runtime: Runtime, stream: int) -> None:
        self._runtime, self._stream = runtime, stream

    def close(self) -> None:
        """End the stream."""
        self._runtime._listeners.pop(self._stream, None)
        with contextlib.suppress(ConnectionFailed):
            self._runtime.call("streams.close", stream=self._stream)

    def __enter__(self) -> Subscription:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class Runtime:
    """A session with yantrad. Safe to use from several threads."""

    def __init__(self, socket_path: str | os.PathLike[str] | None = None, token: str | None = None, *,
                 act_as: tuple[str, str] | None = None) -> None:
        home = home_dir()
        path = str(socket_path or os.environ.get("YANTRA_SOCKET") or home / "run" / "yantrad.sock")
        self._act_as = act_as
        self._ids = itertools.count(1)
        self._pending: dict[int, Future[Any]] = {}
        self._listeners: dict[int, Listener] = {}
        self._early: dict[int, list[Json]] = {}
        self._inboxes: list[queue.SimpleQueue[Json | None]] = []
        self._lock = threading.Lock()
        self._closed = False
        if token is None:
            token = os.environ.get("YANTRA_TOKEN")
        if token is None:
            try:
                token = (home / "run" / "admin.token").read_text().strip()
            except OSError:
                raise ConnectionFailed("RUNTIME_UNREACHABLE", "The runtime is not running. Start it with: yantra start") from None
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._socket.settimeout(5)
            self._socket.connect(path)
            self._socket.settimeout(None)
        except OSError as exc:
            self._socket.close()
            raise ConnectionFailed("RUNTIME_UNREACHABLE", f"Cannot reach the runtime at {path}: {exc.strerror or exc}") from None
        self._events: queue.SimpleQueue[tuple[Listener, Json] | None] = queue.SimpleQueue()
        threading.Thread(target=self._read, name="yantra-reader", daemon=True).start()
        threading.Thread(target=self._deliver, name="yantra-events", daemon=True).start()
        try:
            self.session = self.call("session.open", token=token)
        except Exception:
            self.close()
            raise

    # --- Calls ---

    def submit(self, method: str, **params: Any) -> Future[Any]:
        """Send a request and return its future."""
        body = to_json(params)
        if self._act_as and method != "session.open":
            body["_as"] = {"actor": self._act_as[0], "role": self._act_as[1]}
        future: Future[Any] = Future()
        number = next(self._ids)
        data = json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": body}, allow_nan=False).encode() + b"\n"
        with self._lock:
            if self._closed:
                raise ConnectionFailed("RUNTIME_STOPPED", "The connection to the runtime is closed.")
            self._pending[number] = future
            try:
                self._socket.sendall(data)
            except OSError as exc:
                self._pending.pop(number, None)
                raise ConnectionFailed("RUNTIME_STOPPED", f"The runtime closed the connection: {exc}") from None
        return future

    def call(self, method: str, _timeout: float | None = 60, **params: Any) -> Any:
        """Send a request and wait for its answer. Raises the error that the runtime reports."""
        try:
            return self.submit(method, **params).result(_timeout)
        except FutureTimeout:
            raise ConnectionFailed("RUNTIME_TIMEOUT", f"The runtime did not answer {method} within {_timeout} s.") from None

    async def acall(self, method: str, **params: Any) -> Any:
        """``call`` for asyncio."""
        return await asyncio.wrap_future(self.submit(method, **params))

    # --- Streams ---

    def on(self, topic: str, listener: Listener) -> Subscription:
        """Call ``listener`` for every event whose topic matches, for example ``task.*``."""
        return self._listen(self.call("events.subscribe", topic=topic)["stream"], listener)

    def watch(self, device: str, listener: Listener, hz: float = 5) -> Subscription:
        """Call ``listener`` with the device's state, up to ``hz`` times a second."""
        return self._listen(self.call("devices.watch", device=device, hz=hz)["stream"], listener)

    @contextlib.contextmanager
    def events(self, topic: str = "*") -> Iterator[Iterator[Json]]:
        """Iterate over events: ``with runtime.events("task.*") as events: for e in events: ...``

        Raises ``ConnectionFailed`` when the runtime stops, so that nobody waits for events that cannot come."""
        with self._each(lambda put: self.on(topic, put)) as events:
            yield events

    @contextlib.contextmanager
    def states(self, device: str, hz: float = 5) -> Iterator[Iterator[Json]]:
        """Iterate over the state of a device as it changes, up to ``hz`` times a second. Ends like ``events``."""
        with self._each(lambda put: self.watch(device, put, hz)) as states:
            yield states

    @contextlib.contextmanager
    def _each(self, subscribe: Callable[[Listener], Subscription]) -> Iterator[Iterator[Json]]:
        inbox: queue.SimpleQueue[Json | None] = queue.SimpleQueue()

        def messages() -> Iterator[Json]:
            while (message := inbox.get()) is not None:
                yield message
            raise ConnectionFailed("RUNTIME_STOPPED", "The runtime stopped.")

        with subscribe(inbox.put):
            with self._lock:
                self._inboxes.append(inbox)
                if self._closed:
                    inbox.put(None)
            try:
                yield messages()
            finally:
                with self._lock:
                    self._inboxes.remove(inbox)

    def _listen(self, stream: int, listener: Listener) -> Subscription:
        with self._lock:
            self._listeners[stream] = listener
            waiting = self._early.pop(stream, [])
        for message in waiting:
            self._events.put((listener, message))
        return Subscription(self, stream)

    # --- Background threads ---

    def _read(self) -> None:
        reason = "The runtime stopped."
        try:
            with self._socket.makefile("rb") as stream:
                for line in stream:
                    self._receive(json.loads(line))
        except (OSError, ValueError) as exc:
            reason = f"The connection to the runtime failed: {exc}"
        with self._lock:
            self._closed = True
            pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(ConnectionFailed("RUNTIME_STOPPED", reason))
        self._events.put(None)

    def _receive(self, message: Json) -> None:
        if "method" in message:
            params = message["params"]
            with self._lock:
                listener = self._listeners.get(params["stream"])
                if listener is None:  # the event arrived before the subscribe call returned
                    self._early.setdefault(params["stream"], []).append(params)
                    del self._early[params["stream"]][:-100]
                    return
            self._events.put((listener, params))
            return
        with self._lock:
            future = self._pending.pop(message.get("id", 0), None)
        if future is None or not future.set_running_or_notify_cancel():
            return
        if "error" in message:
            data = message["error"].get("data", {})
            future.set_exception(from_code(data.get("code", "INTERNAL"), message["error"]["message"], data.get("details")))
        else:
            future.set_result(message["result"])

    def _deliver(self) -> None:
        while (item := self._events.get()) is not None:
            listener, message = item
            try:
                listener(message)
            except Exception:  # a faulty listener must not stop the others
                import logging
                logging.getLogger("yantrastack").exception("An event listener failed")
        with self._lock:  # the connection has ended
            for inbox in self._inboxes:
                inbox.put(None)

    @property
    def closed(self) -> bool:
        """Whether the connection has ended."""
        return self._closed

    def close(self) -> None:
        """End the session."""
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()

    def __enter__(self) -> Runtime:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
