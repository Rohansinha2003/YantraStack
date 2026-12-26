"""Live data over one WebSocket.

    client   {"id": 1, "op": "subscribe", "what": "device", "device": "sim-arm-01", "hz": 20, "channels": ["poses"]}
    server   {"id": 1, "data": {...}}
    client   {"id": 1, "op": "unsubscribe"}
    server   {"now": 1767000000000}
    client   {"id": 2, "op": "steer", "task": "tsk_...", "set_points": {...}, "issued_at": 1767000000012}

``what`` is "device" (its state), "events" (with "topic", such as "task.*"), "system" (this computer,
once a second) or "log" (with "app"). A slow reader misses telemetry, never events. When the runtime
restarts, the subscriptions are renewed and {"runtime": false} and {"runtime": true} are sent.

``now`` is the clock of this computer, sent at the beginning and every two seconds. ``issued_at`` has to
follow it, because set-points that were too long on the way are refused. Only refusals are answered.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from typing import Any

import anyio
from fastapi import APIRouter, WebSocket
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect, WebSocketState
from yantrastack.client import Runtime
from yantrastack.errors import YantraError

from ..access import Identity
from ..mirror import host
from ..web import identify

router = APIRouter()
log = logging.getLogger("yantra.stream")
Json = dict[str, Any]
LIMIT = 32  # subscriptions of one connection
MOST = 200  # set-points a second


class Stream:
    def __init__(self, socket: WebSocket, who: Identity) -> None:
        self.socket, self.who = socket, who
        self.state = socket.app.state.yantra
        self.loop = asyncio.get_running_loop()
        self.wanted: dict[int, Json] = {}
        self.active: dict[int, Any] = {}  # things to close when the subscription ends
        self.queue: deque[Json] = deque()
        self.latest: dict[int, Json] = {}  # telemetry: only the newest value of each subscription
        self.ready = asyncio.Event()
        self.runtime: Runtime | None = None
        self.lost = 0
        self.steered = (0, 0)  # the present second, and the set-points in it

    # --- Sending ---

    def push(self, message: Json) -> None:
        if len(self.queue) >= 2000:  # this reader has stopped reading
            self.lost += 1
            self.queue.popleft()
        self.queue.append(message)
        self.ready.set()

    def push_latest(self, number: int, data: Json) -> None:
        self.latest[number] = {"id": number, "data": data}
        self.ready.set()

    def later(self, fn: Any, *args: Any) -> None:
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(fn, *args)

    async def send(self) -> None:
        while True:
            await self.ready.wait()
            self.ready.clear()
            while self.queue or self.latest:
                message = self.queue.popleft() if self.queue else self.latest.pop(next(iter(self.latest)))
                await self.socket.send_text(json.dumps(message, separators=(",", ":"), default=str))

    # --- Subscriptions ---

    async def subscribe(self, number: int, request: Json) -> None:
        what = request.get("what")
        try:
            if what in ("device", "events") and self.runtime is None:
                return  # renewed when the runtime is back
            if what == "device":
                channels = set(request["channels"]) if request.get("channels") else None
                hz = min(60.0, max(0.2, float(request.get("hz", 5))))

                def telemetry(message: Json) -> None:
                    state = message["state"]["channels"]
                    self.later(self.push_latest, number, {"at": message.get("at"), "channels": state if channels is None else {k: v for k, v in state.items() if k in channels}})
                assert self.runtime
                self.active[number] = await run_in_threadpool(self.runtime.watch, str(request["device"]), telemetry, hz)
            elif what == "events":
                assert self.runtime
                self.active[number] = await run_in_threadpool(self.runtime.on, str(request.get("topic", "*")), lambda e: self.later(self.push, {"id": number, "data": {k: v for k, v in e.items() if k != "stream"}}))
            elif what == "system":
                self.active[number] = asyncio.create_task(self._system(number))
            elif what == "log":
                self.active[number] = asyncio.create_task(self._log(number, str(request["app"])))
            else:
                raise YantraError("INVALID_REQUEST", 'what is one of "device", "events", "system" and "log".')
        except YantraError as exc:
            self.push({"id": number, "error": exc.to_dict()})
        except (KeyError, TypeError, ValueError) as exc:
            self.push({"id": number, "error": {"code": "INVALID_REQUEST", "message": f"The subscription is not complete: {exc}", "details": {}}})

    def steer(self, number: int, request: Json) -> None:
        second = int(time.monotonic())
        self.steered = (second, self.steered[1] + 1 if self.steered[0] == second else 1)

        def refuse(exc: YantraError) -> None:
            self.push({"id": number, "error": exc.to_dict()})
        try:
            if self.steered[1] > MOST:
                raise YantraError("RATE_LIMITED", f"One connection can send {MOST} set-points a second.")
            if self.runtime is None or self.runtime.closed:
                raise YantraError("RUNTIME_UNREACHABLE", "The runtime is not running.")
            answer = self.runtime.submit("tasks.steer", task=str(request["task"]), set_points=request["set_points"], issued_at=int(request["issued_at"]))
            answer.add_done_callback(lambda f: self.later(refuse, exc) if isinstance(exc := f.exception(), YantraError) else None)
        except YantraError as exc:
            refuse(exc)
        except (KeyError, TypeError, ValueError) as exc:
            refuse(YantraError("INVALID_REQUEST", f"The set-points are not complete: {exc}"))

    async def tell_time(self) -> None:
        while True:
            self.push({"now": int(time.time() * 1000)})
            await asyncio.sleep(2)

    async def _system(self, number: int) -> None:
        before, at = None, 0.0
        while True:
            h = await run_in_threadpool(host, self.state.settings.home)
            t = time.monotonic()
            if before:
                h |= {f"network_{way}_per_s": max(0, round((h[f"network_{way}_bytes"] - before[f"network_{way}_bytes"]) / (t - at))) for way in ("sent", "received")}
            before, at = h, t
            self.push_latest(number, {"at": int(time.time() * 1000), **h})
            await asyncio.sleep(1)

    async def _log(self, number: int, app: str) -> None:
        """The last lines that an application wrote, marked "first", and then every new one."""
        await self.state.edge.call(self.who, "apps.get", app=app)
        path, position, tail = self.state.settings.home / "logs" / "apps" / f"{app}.log", 0, b""
        first = {"first": True}
        while True:
            size = path.stat().st_size if path.exists() else 0
            position = 0 if size < position else position
            if size > position:
                data = await run_in_threadpool(_read, path, max(position, size - 200_000))
                position = size
                *lines, tail = (tail + data).split(b"\n")
                if lines:
                    self.push({"id": number, "data": {"lines": [line.decode(errors="replace") for line in lines], **first}})
                    first = {}
            await asyncio.sleep(0.15)

    async def end(self, number: int) -> None:
        thing = self.active.pop(number, None)
        self.latest.pop(number, None)
        if isinstance(thing, asyncio.Task):
            thing.cancel()
        elif thing is not None and self.runtime and not self.runtime.closed:
            await run_in_threadpool(thing.close)

    # --- Keeping the runtime connection ---

    async def keep_connected(self) -> None:
        told: bool | None = None
        while True:
            if self.runtime is None or self.runtime.closed:
                self.runtime = None
                try:
                    self.runtime = await run_in_threadpool(self.state.edge.open, self.who)
                except YantraError:
                    if told is not False:
                        self.push({"runtime": False})
                    told = False
                else:
                    self.push({"runtime": True})
                    told = True
                    for number, request in list(self.wanted.items()):
                        if request.get("what") in ("device", "events"):
                            self.active.pop(number, None)
                            await self.subscribe(number, request)
            await asyncio.sleep(0.5)

    async def receive(self) -> None:
        while True:
            try:
                request = json.loads(await self.socket.receive_text())
                number, op = int(request["id"]), request["op"]
            except (ValueError, KeyError, TypeError):
                self.push({"error": {"code": "INVALID_REQUEST", "message": 'Send {"id": number, "op": "subscribe", "unsubscribe" or "steer", ...}.', "details": {}}})
                continue
            if op == "steer":
                self.steer(number, request)
                continue
            await self.end(number)
            self.wanted.pop(number, None)
            if op == "subscribe":
                if len(self.wanted) >= LIMIT:
                    self.push({"id": number, "error": {"code": "TOO_MANY", "message": f"One connection can have {LIMIT} subscriptions.", "details": {}}})
                    continue
                self.wanted[number] = request
                await self.subscribe(number, request)

    async def watch_session(self) -> None:
        """Ends the stream when the person is signed out or their account is locked."""
        while True:
            await asyncio.sleep(15)
            await run_in_threadpool(identify, self.socket, changes=True)

    async def run(self) -> None:
        jobs = [asyncio.create_task(job) for job in (self.receive(), self.send(), self.tell_time(), self.keep_connected(), self.watch_session())]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                job.result()
        finally:
            for job in jobs:
                job.cancel()
            for thing in self.active.values():
                if isinstance(thing, asyncio.Task):
                    thing.cancel()
            with anyio.CancelScope(shield=True):  # also when the server itself is stopping
                await asyncio.gather(*jobs, return_exceptions=True)
                if self.runtime:
                    await run_in_threadpool(self.runtime.close)


def _read(path: Any, start: int) -> bytes:
    with path.open("rb") as f:
        f.seek(start)
        return bytes(f.read())


@router.websocket("/api/v1/stream")
async def stream(socket: WebSocket) -> None:
    try:
        who = await run_in_threadpool(identify, socket, changes=True)
    except YantraError as exc:
        await socket.accept()
        await socket.send_json({"error": exc.to_dict()})
        await socket.close(4401 if exc.code == "UNAUTHENTICATED" else 4403)
        return
    await socket.accept()
    metrics = socket.app.state.yantra.metrics
    metrics.streams += 1
    try:
        await Stream(socket, who).run()
    except (WebSocketDisconnect, RuntimeError):
        pass
    except YantraError:
        if socket.client_state == WebSocketState.CONNECTED:
            await socket.close(4401)
    finally:
        metrics.streams -= 1
