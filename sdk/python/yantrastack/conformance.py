"""Checks that a driver keeps the promises every driver must keep.

    yantra drivers test drivers/virtual/virtual-uno
    yantra drivers test my-driver --set port=/dev/ttyACM0

The driver runs as its own process and is spoken to exactly as the runtime does. Operations that
can move hardware are never executed unless the driver is simulated.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from . import interfaces, schema
from .driver import Json


@dataclass
class Check:
    name: str
    result: str  # ok, fail or skip
    message: str = ""


@dataclass
class Report:
    driver: str
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.result != "fail" for c in self.checks)


class Refused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Process:
    """The driver under test, over standard input and output."""

    def __init__(self, folder: Path, manifest: Json) -> None:
        entry = str(folder / manifest["entrypoint"])
        argv = [sys.executable, "-u", entry] if manifest["runtime"] == "python" else [entry]
        self.popen = subprocess.Popen(argv, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      env={**os.environ, "YANTRA_DEVICE_ID": "conformance", "YANTRA_PYTHON": sys.executable}, start_new_session=True)
        self.replies: queue.Queue[Json] = queue.Queue()
        self.notes: list[Json] = []
        self.stray: list[str] = []
        self.errors: list[str] = []
        self.number = 0
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.errors.extend(self.popen.stderr or []), daemon=True).start()

    def _read(self) -> None:
        for line in self.popen.stdout or []:
            try:
                message = json.loads(line)
            except ValueError:
                self.stray.append(line)
                continue
            (self.replies.put if "id" in message else self.notes.append)(message)

    def send(self, method: str, params: Json) -> int:
        self.number += 1
        assert self.popen.stdin
        self.popen.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.number, "method": method, "params": params}) + "\n")
        self.popen.stdin.flush()
        return self.number

    def call(self, method: str, timeout: float = 30, **params: Any) -> Any:
        number = self.send(method, params)
        deadline = time.monotonic() + timeout
        while True:
            try:
                reply = self.replies.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                last = "".join(self.errors[-5:]).strip()
                raise AssertionError(f"no answer to {method} within {timeout:g} s" + (f". Its last output was: {last}" if last else "")) from None
            if reply["id"] == number:
                break
        if "error" in reply:
            raise Refused(reply["error"].get("data", {}).get("code", ""), reply["error"].get("message", ""))
        return reply["result"]

    def outcome(self, task: str, timeout: float) -> Json | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for n in list(self.notes):
                if n["method"] == "done" and n["params"].get("task") == task:
                    return n["params"]
            time.sleep(0.01)
        return None

    def close(self) -> None:
        if self.popen.poll() is None:
            os.killpg(self.popen.pid, signal.SIGKILL)  # with everything it has started
        self.popen.wait()


def _example(spec: Json) -> Any:
    """A value inside the declared limits."""
    kind = spec["type"]
    if kind == "string":
        return spec["enum"][0] if spec.get("enum") else "conformance-test"
    if kind == "boolean":
        return True
    count = {"vector3": 3, "numbers": spec.get("length", 1)}.get(kind)

    def middle(i: int) -> float:
        def limit(key: str, other: float) -> float:
            v = spec.get(key, other)
            return float(v[i] if isinstance(v, list) else v)
        value = (limit("min", -1) + limit("max", 1)) / 2
        return round(value) if kind == "integer" else value
    value: Any = [middle(i) for i in range(count)] if count else middle(0)
    if spec.get("unit") == "1":
        return value
    out = {"value": value, "unit": spec["unit"]}
    return out | {"frame": spec["frame"]} if "frame" in spec else out


def run(folder: Path, config: Json | None = None, *, execute: bool = True, on_check: Callable[[Check], None] | None = None) -> Report:
    config = config or {}
    report = Report(folder.name)

    def check(name: str, test: Callable[[], str | None]) -> bool:
        try:
            result = Check(name, "ok", test() or "")
        except Refused as exc:
            result = Check(name, "fail", f"{exc} [{exc.code}]")
        except (AssertionError, KeyError, TypeError, ValueError, OSError) as exc:
            result = Check(name, "fail", str(exc) or repr(exc))
        report.checks.append(result)
        if on_check:
            on_check(result)
        return result.result == "ok"

    manifest: Json = {}

    def read_manifest() -> None:
        manifest.update(json.loads((folder / "driver.json").read_text()))
        bad = schema.problems("driver", manifest)
        assert not bad, "; ".join(bad)
        assert (folder / manifest["entrypoint"]).is_file(), "the entry point does not exist"
        missing = [k for k, s in manifest.get("config", {}).items() if s.get("required") and k not in config]
        assert not missing, f"this driver needs settings: {', '.join(missing)} (use --set)"
    if not check("manifest is valid", read_manifest):
        return report

    p = Process(folder, manifest)
    descriptor: Json = {}
    capabilities: list[Json] = []

    def initialize() -> None:
        descriptor.update(p.call("initialize", protocol=1, device_id="conformance", config=config)["descriptor"])

    def connect() -> None:
        descriptor.update(p.call("connect")["descriptor"])

    def describe() -> str:
        bad = schema.problems("descriptor", descriptor)
        assert not bad, "; ".join(bad)
        assert descriptor["simulated"] == manifest["simulated"], "the manifest and the device disagree about being simulated"
        extra = set(descriptor.get("interfaces", [])) - set(manifest["interfaces"])
        assert not extra, f"the manifest does not declare the interface {', '.join(sorted(extra))}"
        return f"{descriptor['manufacturer']} {descriptor['model']}, firmware {descriptor['firmware_version']}"

    def discover() -> str:
        capabilities[:] = p.call("discover_capabilities")["capabilities"]
        for c in capabilities:
            bad = schema.problems("capability", c)
            assert not bad, f"{c.get('name')}: {'; '.join(bad)}"
            assert not c["physical_motion"] or c.get("exclusive"), f"{c['name']} moves hardware but does not name what it needs exclusively"
            for name, spec in c.get("params", {}).items():
                assert spec["type"] in ("string", "boolean") or "unit" in spec, f"{c['name']}.{name} has no unit"
            assert any(fnmatchcase(c["name"], g) for g in manifest["capabilities"]), f"the manifest does not declare {c['name']}"
        assert len({c["name"] for c in capabilities}) == len(capabilities), "a capability is listed twice"
        assert p.call("discover_capabilities")["capabilities"] == capabilities, "the list changed between two calls"
        return ", ".join(c["name"] for c in capabilities) or "none (read-only device)"

    def status() -> str:
        s = p.call("get_status", timeout=5)
        assert s["health"] in ("ok", "warning", "fault"), f"unknown health {s['health']!r}"
        assert s["connection"] in ("ok", "lost"), f"unknown connection state {s['connection']!r}"
        return s["health"]

    def read() -> str:
        state = p.call("read_state")
        assert abs(state["timestamp_ms"] - time.time() * 1000) < 5000, "the timestamp is not the current time"

        def walk(value: Any, at: str) -> None:
            if isinstance(value, dict):
                if "value" in value:
                    assert isinstance(value.get("unit"), str), f"{at} has a value without a unit"
                for k, v in value.items():
                    walk(v, f"{at}.{k}")
            elif isinstance(value, float):
                assert abs(value) < 1e12, f"{at} is not a sensible number"
        walk(state["channels"], "channels")
        return ", ".join(state["channels"]) or "no channels"

    def promises() -> str:
        declared = descriptor.get("interfaces") or manifest["interfaces"]
        broken = interfaces.problems(declared, p.call("read_state")["channels"], [c["name"] for c in capabilities], lambda q: p.call("query", name=q, params={}))
        assert not broken, "; ".join(broken)
        return ", ".join(declared)

    def unknown_operation() -> None:
        try:
            p.call("execute", task="c-unknown", capability="conformance.unknown", args={})
        except Refused:
            return
        done = p.outcome("c-unknown", 5)
        assert done and done["outcome"] == "failed", "an operation it does not offer was not refused"

    def unknown_method() -> None:
        try:
            p.call("conformance_unknown")
        except Refused:
            return
        raise AssertionError("an unknown method was accepted")

    def validate() -> str:
        for c in capabilities:
            args = {k: _example(s) for k, s in c.get("params", {}).items() if s.get("required")}
            for group in c.get("one_of", []):
                args[group[0]] = _example(c["params"][group[0]])
            v = p.call("validate_command", capability=c["name"], args=args)
            assert isinstance(v["valid"], bool) and isinstance(v["issues"], list), f"{c['name']}: the answer has no valid/issues"
            assert v["valid"] or all(i.get("code") and i.get("message") for i in v["issues"]), f"{c['name']}: a refusal has no code or message"
        return f"{len(capabilities)} checked"

    def execute_one(c: Json) -> Callable[[], str]:
        def test() -> str:
            args = {k: _example(s) for k, s in c.get("params", {}).items() if s.get("required")}
            v = p.call("validate_command", capability=c["name"], args=args)
            task = f"c-{c['name']}"
            p.call("execute", task=task, capability=c["name"], args=args, basis=v.get("basis", ""))
            assert p.call("get_status", timeout=5)["health"], "it stopped answering while working"
            done = p.outcome(task, 60)
            assert done, "it never reported an outcome"
            assert done["outcome"] in ("completed", "failed", "cancelled", "faulted"), f"unknown outcome {done['outcome']}"
            assert done["outcome"] == "completed" or done.get("error", {}).get("code"), "it did not say why it failed"
            assert not c.get("steering") or done["outcome"] == "completed", "it did not end by itself when nobody steered it"
            return done["outcome"]
        return test

    def cancel_unknown() -> None:
        try:
            p.call("cancel", task="c-never-started")
        except Refused:
            return
        raise AssertionError("cancelling a task that is not running was accepted")

    def clean_output() -> None:
        assert not p.stray, f"it printed text into the protocol: {p.stray[0]!r}"

    def shutdown() -> None:
        p.call("shutdown", timeout=5)
        try:
            code = p.popen.wait(5)
        except subprocess.TimeoutExpired:
            raise AssertionError("it was still running 5 s after shutdown") from None
        assert code == 0, f"it exited with code {code}"

    try:
        if check("initializes", initialize) and check("connects", connect):
            check("descriptor is complete", describe)
            check("capabilities are declared", discover)
            check("reports its status", status)
            check("reads its state", read)
            check("keeps the promises of its interfaces", promises)
            check("checks commands without acting", validate)
            check("refuses unknown operations", unknown_operation)
            check("refuses unknown methods", unknown_method)
            check("refuses to cancel an unknown task", cancel_unknown)
            for c in capabilities:
                name = f"runs {c['name']}"
                if c["name"].startswith("sim.inject") or c.get("one_of") or any(s.get("required") and s["type"] == "string" and not s.get("enum") for s in c.get("params", {}).values()):
                    report.checks.append(Check(name, "skip", "needs arguments only this device understands"))
                elif not execute or (c["physical_motion"] and not manifest["simulated"]):
                    report.checks.append(Check(name, "skip", "moves hardware"))
                else:
                    check(name, execute_one(c))
                    continue
                if on_check:
                    on_check(report.checks[-1])
            check("keeps its output clean", clean_output)
            check("shuts down", shutdown)
    finally:
        p.close()
    return report
