"""How one YantraStack answers when many people watch it at once. Takes about a minute.

    make load

A private service with two simulated machines gets more and more visitors. Each has the live view of the moving arm
(10 times a second), all events and the load of the computer, and asks for the devices or the tasks twice a second,
as Studio does. Meanwhile the arm works, and is stopped again and again: that must stay quick whoever is watching.
Visitors and service share this computer, so a server that is asked over a network has more room than the numbers say.
All visitors come from one address and under one name, so the limits on requests are lifted here.
The result is printed and written to build/benchmarks/load.json.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx2
import psutil
from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
STEPS, SECONDS, HZ = (1, 10, 25, 45), 10.0, 10


def share(values: list[float], part: float) -> float:
    return sorted(values)[min(len(values) - 1, int(len(values) * part))] if values else float("nan")


class Load:
    def __init__(self, about: dict[str, Any]) -> None:
        self.url, self.tokens = about["url"], about["tokens"]
        self.http = httpx2.AsyncClient(base_url=self.url, headers={"authorization": f"Bearer {self.tokens['admin']}"}, timeout=20, limits=httpx2.Limits(max_connections=200))
        self.measuring = False
        self.asked: list[float] = []
        self.ages: list[float] = []
        self.stops: list[float] = []
        self.errors: list[str] = []
        self.heard: dict[int, int] = {}

    async def call(self, method: str, path: str, **more: Any) -> Any:
        r = await self.http.request(method, f"/api/v1/{path}", **more)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:200]}")
        return r.json()

    async def visitor(self, number: int) -> None:
        async def watch() -> None:
            async with connect(self.url.replace("http", "ws") + "/api/v1/stream", additional_headers={"authorization": f"Bearer {self.tokens['viewer']}"}) as ws:
                for i, request in enumerate(({"what": "device", "device": "slow", "hz": HZ}, {"what": "events"}, {"what": "system"}), 1):
                    await ws.send(json.dumps({"id": i, "op": "subscribe", **request}))
                async for text in ws:
                    message = json.loads(text)
                    if "error" in message:
                        self.errors.append(f"stream: {message['error']}")
                    if self.measuring and message.get("id") == 1 and "data" in message:
                        self.heard[number] = self.heard.get(number, 0) + 1
                        self.ages.append(time.time() * 1000 - message["data"]["at"])

        async def ask() -> None:
            await asyncio.sleep(number % 10 / 20)  # not all in the same moment
            while True:
                for path in ("devices", "tasks?limit=20"):
                    begin = time.perf_counter()
                    await self.call("GET", path, headers={"authorization": f"Bearer {self.tokens['viewer']}"})
                    if self.measuring:
                        self.asked.append((time.perf_counter() - begin) * 1000)
                    await asyncio.sleep(0.5)
        try:
            await asyncio.gather(watch(), ask())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.errors.append(f"visitor {number}: {type(exc).__name__}: {exc}"[:300])

    async def work(self) -> None:
        """Moves the arm and stops it in the middle, for ever."""
        side = 1
        while True:
            side = -side
            target = {"value": [0.25, 0.2 * side, 0.2], "unit": "m", "frame": "world"}
            task = await self.call("POST", "tasks", json={"device": "slow", "capability": "arm.move_to", "args": {"target": target}})
            await self.call("POST", f"tasks/{task['id']}/start", json={"simulation": True})
            await asyncio.sleep(0.6)
            begin = time.perf_counter()
            await self.call("POST", f"tasks/{task['id']}/cancel")
            while (now := await self.call("GET", f"tasks/{task['id']}"))["state"] not in ("cancelled", "completed", "failed", "faulted"):
                await asyncio.sleep(0.01)
            if self.measuring and now["state"] == "cancelled":
                self.stops.append((time.perf_counter() - begin) * 1000)
            if now["state"] not in ("cancelled", "completed"):
                self.errors.append(f"task: {now['state']} {now.get('error')}")

    async def step(self, people: int, processes: list[psutil.Process]) -> dict[str, Any]:
        self.asked, self.ages, self.stops, self.heard = [], [], [], {}
        visitors = [asyncio.create_task(self.visitor(n)) for n in range(people)]
        await asyncio.sleep(3)
        for p in processes:
            p.cpu_percent()
        self.measuring = True
        begin = time.monotonic()
        await asyncio.sleep(SECONDS)
        took, self.measuring = time.monotonic() - begin, False
        row = {"people": people, "requests": len(self.asked), "answer_ms": share(self.asked, 0.5), "answer_p99_ms": share(self.asked, 0.99),
               "updates_per_s": min(self.heard.get(n, 0) for n in range(people)) / took, "age_ms": share(self.ages, 0.5), "age_p99_ms": share(self.ages, 0.99),
               "stops": len(self.stops), "stop_ms": share(self.stops, 0.5), "stop_worst_ms": max(self.stops, default=float("nan")),
               "processor": [round(p.cpu_percent()) for p in processes], "memory_mb": [round(p.memory_info().rss / 2**20) for p in processes], "errors": len(self.errors)}
        for v in visitors:
            v.cancel()
        await asyncio.gather(*visitors, return_exceptions=True)
        print(f"{people:>4} people   answer {row['answer_ms']:6.1f} ms, 99 % below {row['answer_p99_ms']:6.1f}   live {row['updates_per_s']:4.1f}/s, {row['age_ms']:5.1f} ms old, 99 % below {row['age_p99_ms']:6.1f}"
              f"   stop {row['stop_ms']:5.0f} ms, worst {row['stop_worst_ms']:5.0f}   service {row['processor'][0]} % and {row['memory_mb'][0]} MB, runtime {row['processor'][1]} % and {row['memory_mb'][1]} MB", flush=True)
        return row


async def main(server: subprocess.Popen[str]) -> int:
    assert server.stdout
    load = Load(json.loads(server.stdout.readline()))
    service = psutil.Process(server.pid)
    runtime = next(c for c in service.children() if "yantrad" in c.name())
    for device in ("slow", "uno-1"):
        await load.call("POST", f"devices/{device}/connect")
    working = asyncio.create_task(load.work())
    rows = [await load.step(people, [service, runtime]) for people in STEPS]
    if working.done():
        load.errors.append(f"the work ended: {working.exception()!r}")
    working.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await working
    await load.http.aclose()
    for e in dict.fromkeys(load.errors):
        print("Error:", e)
    out = ROOT / "build/benchmarks/load.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "computer": f"{platform.system()} {platform.machine()}, {psutil.cpu_count()} processors, {psutil.virtual_memory().total >> 30} GB", "rows": rows, "errors": load.errors}, indent=2) + "\n")
    return 1 if load.errors else 0


if __name__ == "__main__":
    if not (ROOT / "build/release/yantrad").exists():
        sys.exit("Build the release first: make build")
    with subprocess.Popen([sys.executable, ROOT / "tests/serve.py", "--crowd"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as running:
        try:
            code = asyncio.run(main(running))
        finally:
            assert running.stdin
            running.stdin.close()
            running.wait(30)
    sys.exit(code)
