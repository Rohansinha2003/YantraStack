"""The ``yantra`` command."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .. import __version__, compat, conformance, machine, packaging
from ..client import Runtime, home_dir
from ..errors import ConnectionFailed, InvalidArguments, YantraError
from ..paths import find_binary, is_checkout, root
from ..robot import Result, Robot
from ..units import Quantity
from . import service, show

Args = argparse.Namespace
EXIT = {"failed": 1, "usage": 2, "not_running": 3, "task_failed": 4}


class TaskEnded(Exception):
    """A task ran but did not complete."""


# --- Services ---

def cmd_init(a: Args) -> None:
    done = service.init(home_dir(), virtual=not a.no_virtual)
    show.data(done, f"Ready: {done['home']}" + (f" (created {', '.join(done['created'])})" if done["created"] else " (nothing to change)"))
    show.note("Next: yantra start")


def cmd_start(a: Args) -> None:
    s = service.start(home_dir(), foreground=a.foreground)
    show.data(s, f"YantraStack {s['version']} is {'already ' if s['already_running'] else ''}running (process {s['pid']}).")
    if s.get("added"):
        show.note(f"Registered virtual devices: {', '.join(s['added'])}")


def cmd_stop(a: Args) -> None:
    stopped = service.stop(home_dir())
    show.data({"stopped": stopped}, "Stopped." if stopped else "It was not running.")


def cmd_status(a: Args) -> None:
    with Runtime() as r:
        s = r.call("system.status")
        devices = r.call("devices.list")
    motion = s["safety"]
    show.data({**s, "device_list": devices}, "\n".join([
        f"YantraStack {s['version']}   up {s['uptime_s'] // 3600}h {s['uptime_s'] % 3600 // 60}m   memory {show.size(s['memory_bytes'])}",
        f"Devices {s['devices']['online']} online of {s['devices']['total']}   tasks {s['tasks']['active']} active   apps {s['apps']['running']} running",
        "Physical motion " + (show.colour("ALLOWED", "red") + (f", armed: {', '.join(motion['armed'])}" if motion["armed"] else ", nothing armed") if motion["physical_motion_allowed"] else "off"),
        "" if s["storage"]["ok"] else show.colour("The local journal cannot be written. New tasks are refused.", "red"),
        device_table(devices)]))


def cmd_doctor(a: Args) -> None:
    checks = service.doctor(home_dir())
    show.data(checks, show.table(["check", "result", "message"], [(c["check"], show.state(c["result"]), c["message"]) for c in checks]))
    if a.report:
        show.note(f"Report written: {service.report(home_dir(), Path(a.report)).name}. It holds logs and device names but no keys or tokens.")
    if any(c["result"] == "fail" for c in checks):
        raise SystemExit(EXIT["failed"])


def cmd_studio(a: Args) -> None:
    s = service.studio(home_dir(), a.port)
    show.data(s, f"Studio is running at {s['url']}\nSign in once with: {s['sign_in']}")
    if a.port and s["port"] != a.port:
        show.note(f"It was already running, so it stays on port {s['port']}.")
    if not a.no_browser and not show.as_json:
        webbrowser.open(s["sign_in"])


def cmd_monitor(a: Args) -> None:
    with Runtime() as r:
        if show.as_json:
            with r.events(a.topic) as events:
                for e in events:
                    print(json.dumps(e), flush=True)
        while True:
            s, devices, tasks = r.call("system.status"), r.call("devices.list"), r.call("tasks.list", limit=8)
            lines = [f"YantraStack {s['version']}   {time.strftime('%H:%M:%S')}   memory {show.size(s['memory_bytes'])}   (Ctrl-C to leave)", "", device_table(devices), "", task_table(tasks), "",
                     show.table(["time", "event", "source", ""], [(show.clock(e["at"]), e["topic"], e["source"], json.dumps(e["data"])[:80]) for e in r.call("events.recent", limit=6)])]
            print("\033[H\033[2J" + "\n".join(lines), flush=True)
            if a.once:
                return
            time.sleep(1)


def follow(path: Path, lines: int, keep_going: bool) -> Iterator[str]:
    text = path.read_text(errors="replace").splitlines() if path.exists() else []
    yield from text[-lines:]
    where = path.stat().st_size if path.exists() else 0
    while keep_going:
        time.sleep(0.25)
        now = path.stat().st_size if path.exists() else 0
        if now < where:  # the log was rotated
            where = 0
        if now > where:
            with path.open("rb") as f:
                f.seek(where)
                chunk = f.read()
            end = chunk.rfind(b"\n") + 1
            where += end
            yield from chunk[:end].decode(errors="replace").splitlines()


def cmd_logs(a: Args) -> None:
    wanted = ["debug", "info", "warning", "error"].index(a.level)
    for line in follow(home_dir() / "logs/yantrad.log", 100000 if a.component else a.lines, a.follow):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if ["debug", "info", "warning", "error"].index(e["level"]) < wanted or (a.component and not e["component"].startswith(a.component)):
            continue
        extra = " ".join(f"{k}={v if isinstance(v, str) else json.dumps(v)}" for k, v in e.get("fields", {}).items())
        print(line if show.as_json else f"{e['ts'][11:23]} {show.state(e['level'])} {e['component']}: {e['message']} {show.colour(extra, 'grey')}", flush=True)


def cmd_config(a: Args) -> None:
    with Runtime() as r:
        if a.action == "set":
            try:
                value = json.loads(a.value)
            except ValueError:
                value = a.value
            if a.key == "safety.allow_physical_motion" and value is True:
                confirm(a, "This lets commissioned machines move once they are armed. Keep the emergency stop within reach.", "allow motion")
            show.data(r.call("config.set", key=a.key, value=value), f"{a.key} = {json.dumps(value)}")
            return
        settings = [s for s in r.call("config.list") if not a.key or s["key"] == a.key]
        if not settings:
            raise InvalidArguments("UNKNOWN_SETTING", f"There is no setting called {a.key}.")
        show.data(settings, show.table(["setting", "value", "meaning"], [(s["key"], json.dumps(s["value"]), s["help"] + (" (after a restart)" if s["restart_required"] else "")) for s in settings]))


def confirm(a: Args, warning: str, phrase: str) -> None:
    if a.yes:
        return
    if not sys.stdin.isatty():
        raise InvalidArguments("CONFIRMATION_REQUIRED", f"{warning} Add --yes to confirm.")
    print(show.colour(warning, "yellow"))
    if input(f'Type "{phrase}" to continue: ').strip() != phrase:
        raise InvalidArguments("CONFIRMATION_REQUIRED", "Not confirmed. Nothing was changed.")


# --- Devices and drivers ---

def device_table(devices: list[dict[str, Any]]) -> str:
    def health(d: dict[str, Any]) -> str:
        if d["fault"]:
            return show.colour(d["fault"]["message"][:70], "red")
        return show.state(d["status"].get("health", "")) if d["link"] == "online" else ""
    return show.table(["device", "kind", "link", "model", "health"], [
        (d["id"], "simulated" if d["simulated"] else show.colour("HARDWARE", "yellow"), show.state(d["link"]), d["descriptor"].get("model", d["driver"]) if d["descriptor"] else d["driver"], health(d)) for d in devices],
        "No devices yet. Add a virtual one with: yantra devices add uno-1 --driver virtual-uno")


def pairs(items: list[str], what: str) -> dict[str, Any]:
    out = {}
    for item in items:
        key, equals, value = item.partition("=")
        if not equals:
            raise InvalidArguments("INVALID_REQUEST", f"{what} look like name=value, not {item!r}.")
        try:
            out[key] = json.loads(value)
        except ValueError:  # the runtime works in another folder, so paths are made absolute here
            out[key] = str(Path(value).resolve()) if "/" in value and Path(value).exists() else value
    return out


def settings(items: list[str], config: dict[str, Any]) -> dict[str, Any]:
    """Settings of a driver. Where the driver names a unit, a person writes one too: ``max_speed=0.4m/s``."""
    out = pairs(items, "Settings")
    for item in items:
        name, _, text = item.partition("=")
        spec = config.get(name, {})
        if spec.get("unit", "1") != "1" and not isinstance(out[name], dict):
            out[name] = parse_value(text, spec).to_json()
    return out


def print_device(d: dict[str, Any]) -> None:
    x = d["descriptor"] or {}
    lines = [f"{show.colour(d['id'], 'bold')}   {'simulated' if d['simulated'] else 'HARDWARE'}   {show.state(d['link'])}   driver {d['driver']} {d['driver_version']}"]
    if d["fault"]:
        lines.append(show.colour(f"{d['fault']['message']} [{d['fault']['code']}]", "red"))
    if x:
        lines += [f"{x['manufacturer']} {x['model']}   hardware {x['hardware_revision']}   firmware {x['firmware_version']}   {x['protocol']}",
                  f"calibration {x['calibration']['status']}   frames {', '.join(x['frames']) or 'none'}"]
    for c in d["capabilities"]:
        params = ", ".join(k + ("" if s.get("required") else "?") + (f" [{s['unit']}]" if s.get("unit", "1") != "1" else "") for k, s in c["params"].items())
        lines.append(f"  {c['name']}({params})" + ("   moves" if c["physical_motion"] else "") + (f"   {show.colour(c['description'], 'grey')}" if c["description"] else ""))
    show.data(d, "\n".join(lines))


def cmd_devices(a: Args) -> None:
    with Runtime() as r:
        act = a.action or "list"
        if act == "list":
            devices = r.call("devices.list")
            show.data(devices, device_table(devices))
        elif act == "show":
            print_device(r.call("devices.get", device=a.device))
        elif act == "add":
            r.call("devices.add", device=a.device, driver=a.driver, config=settings(a.set, r.call("drivers.get", name=a.driver).get("config", {})), auto_connect=not a.no_auto_connect)
            print_device(r.call("devices.get", device=a.device) if a.no_auto_connect else r.call("devices.connect", _timeout=90, device=a.device))
        elif act == "remove":
            show.data(r.call("devices.remove", device=a.device), f"Removed {a.device}.")
        elif act == "connect":
            print_device(r.call("devices.connect", _timeout=90, device=a.device))
        elif act == "disconnect":
            print_device(r.call("devices.disconnect", device=a.device))
        elif act == "read":
            robot = Robot.connect(a.device, r)
            state = robot.query(a.query, **pairs(a.set, "Parameters")) if a.query else robot.read()
            if show.as_json or a.query:
                show.data(state)
            else:
                rows = [(ch, name, show.quantity(v)[:110]) for ch, group in state.items() if ch != "poses" and isinstance(group, dict) for name, v in group.items()]
                show.data(state, show.table(["channel", "name", "value"], rows))
        elif act == "watch":
            with r.states(a.device, a.hz) as states:
                for state in states:
                    print(json.dumps(state), flush=True)
        elif act == "commission":
            if not (a.emergency_stop_tested and a.limits_reviewed and a.risk_assessment_done and a.approved_by):
                raise InvalidArguments("COMMISSIONING_INCOMPLETE", "Commissioning needs --approved-by NAME, --emergency-stop-tested, --limits-reviewed and --risk-assessment-done. Read docs/safety.md first.")
            confirm(a, f"You state that {a.approved_by} has checked {a.device} in person. A software stop does not replace an emergency stop.", a.device)
            r.call("devices.commission", device=a.device, record={"approved_by": a.approved_by, "emergency_stop_tested": True, "limits_reviewed": True, "risk_assessment_done": True, "notes": a.notes})
            print_device(r.call("devices.get", device=a.device))
        elif act == "arm":
            confirm(a, f"{a.device} will be able to move for {a.ttl} s. Make sure nobody is within its reach.", a.device)
            show.data(r.call("devices.arm", device=a.device, ttl_s=a.ttl), f"{a.device} is armed for {a.ttl} s.")
        elif act == "disarm":
            r.call("devices.disarm", device=a.device)
            show.data({"disarmed": a.device}, f"{a.device} is disarmed.")


def cmd_discover(a: Args) -> None:
    with Runtime() as r:
        ports = r.call("devices.discover")
        if not ports and r.call("system.status")["uptime_s"] < 3:
            time.sleep(1.5)  # the first scan takes a moment
            ports = r.call("devices.discover")
    show.data(ports, show.table(["port", "looks like", "serial number", "registered as"], [
        (p["path"], " or ".join(m["name"] for m in p["matches"]) or p["product"] or "unknown", p.get("serial"), p["device"]) for p in ports], "No USB serial devices and no cameras found."))
    for p in ports:
        if p["kind"] == "camera" and p["matches"] and not p["device"]:
            show.note(f"\nAdd the camera with the following. That switches it on for a moment:\n  yantra devices add camera-1 --driver {p['matches'][0]['driver']} --set port={shlex.quote(p['path'])}")
            break
    for p in ports:
        if p["kind"] == "serial" and p["matches"] and not p["device"]:
            show.note(f"\nIf it runs Yantra Micro firmware, add it with:\n  yantra devices add board-1 --driver {p['matches'][0]['driver']} --set port={p['path']}")
            break


def cmd_drivers(a: Args) -> None:
    act = a.action or "list"
    if act == "test":
        folder = Path(a.path).resolve()
        if not (folder / "driver.json").exists():
            raise InvalidArguments("INVALID_REQUEST", f"There is no driver.json in {folder}.")

        def line(c: conformance.Check) -> None:
            show.note(f"{show.state(c.result):>4}  {c.name}" + (f"   {show.colour(c.message, 'grey' if c.result != 'fail' else 'red')}" if c.message else ""))
        report = conformance.run(folder, settings(a.set, json.loads((folder / "driver.json").read_text()).get("config", {})), on_check=line)
        if show.as_json:
            show.data({"driver": report.driver, "passed": report.passed, "checks": [vars(c) for c in report.checks]})
        if not report.passed:
            raise SystemExit(EXIT["failed"])
        return
    with Runtime() as r:
        if act == "install":
            folder = Path(a.path).resolve()
            tested = None if a.no_test else conformance.run(folder, execute=False)
            if tested and not tested.passed:
                bad = next(c for c in tested.checks if c.result == "fail")
                raise YantraError("DRIVER_FAILED_TESTS", f"The driver failed its checks: {bad.name}: {bad.message}. Details: yantra drivers test {a.path}")
            name = json.loads((folder / "driver.json").read_text())["name"]
            target = home_dir() / "drivers" / name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(folder, target, ignore=shutil.ignore_patterns(*packaging.SKIP))
            r.call("drivers.rescan")
            show.data(r.call("drivers.get", name=name), f"Installed driver {name}. It runs with your permissions, so only install drivers you trust.")
        else:
            drivers = r.call("drivers.list")
            show.data(drivers, show.table(["driver", "version", "kind", "supports", "used by"], [
                (d["name"], d.get("version"), "simulated" if d.get("simulated") else "hardware", ", ".join(d["capabilities"]) if d["compatible"] else show.colour(d["problems"][0], "red"), ", ".join(d["devices"])) for d in drivers]))


# --- Tasks ---

def parse_value(text: str, spec: dict[str, Any]) -> Any:
    """``0.3,0,0.1m@world`` or ``90deg`` to a value. Units are converted here, where a person can see it."""
    kind = spec["type"]
    if kind == "string":
        return text
    if kind == "boolean":
        return text.lower() in ("true", "yes", "on", "1")
    m = re.fullmatch(r"([-+\d.,eE\s]+?)\s*((?:[a-zA-Z/%]+(?: [a-zA-Z/%]+)*(?:\^\d)?)?)(?:@(\w+))?", text)  # units such as "N s" and "m/s^2" too
    try:
        numbers = [float(v) for v in m[1].split(",")] if m else []
    except ValueError:
        numbers = []
    if not m or not numbers:
        raise InvalidArguments("TYPE_MISMATCH", f"{text!r} is not a number.")
    value: Any = tuple(numbers) if kind in ("vector3", "numbers") else int(numbers[0]) if kind == "integer" else numbers[0]
    unit = spec.get("unit", "1")
    if unit == "1":
        return list(value) if isinstance(value, tuple) else value
    if not m[2]:
        raise InvalidArguments("UNIT_REQUIRED", f"{text!r} needs a unit, for example {m[1]}{unit}.")
    q = Quantity(value, m[2], m[3] or spec.get("frame"))
    if m[2] != unit:
        q = q.to(unit)
        show.note(f"Converted {text} to {q.value} {unit}.")
    return q


def report_result(result: Result) -> None:
    show.data(vars(result), str(result) + (f"\n{json.dumps(result.data, indent=2)}" if result.data else ""))
    if not result.ok:
        raise TaskEnded


def run_task(r: Runtime, a: Args, robot: Robot, task: Any) -> None:
    if not robot.simulated:
        confirm(a, f"{robot.id} is physical hardware.", robot.id)
    if a.plan_only:
        plan = task.plan()
        show.data(plan.data, f"{'Possible' if plan.valid else 'Refused'}" + (f", about {plan.duration_s:.1f} s" if plan.duration_s else "") + (f": {plan.reason}" if plan.reason else ""))
        if not plan.valid:
            raise TaskEnded
        return
    progress = show.Progress()

    def stop(*_: object) -> None:
        show.note("\nStopping...")
        task.cancel()
    before = signal.signal(signal.SIGINT, stop)  # Ctrl-C stops the machine, not just this window
    try:
        result = task.run(simulation=robot.simulated, on_progress=progress)
    finally:
        signal.signal(signal.SIGINT, before)
        progress.clear()
    report_result(result)


def task_table(tasks: list[dict[str, Any]]) -> str:
    return show.table(["task", "state", "device", "operation", "progress", "started by", "when"], [
        (t["id"], show.state(t["state"]), t["device"], t["capability"], f"{t['progress'] * 100:.0f}% {t['stage']}" if t["state"] in ("running", "paused") else (t["error"] or {}).get("code", ""), t["owner"], show.ago(t["created_at"])) for t in tasks], "No tasks yet.")


def cmd_tasks(a: Args) -> None:
    with Runtime() as r:
        act = a.action or "list"
        if act == "list":
            tasks = r.call("tasks.list", limit=a.limit if a.action else 20, active=bool(a.action and a.active))
            show.data(tasks, task_table(tasks))
        elif act == "show":
            t = r.call("tasks.get", task=a.task)
            show.data(t, "\n".join([f"{t['id']}   {show.state(t['state'])}   {t['capability']} on {t['device']} ({'simulated' if t['simulated'] else 'HARDWARE'}), by {t['owner']}", f"arguments {json.dumps(t['args'])}",
                                    *([f"error     {t['error']['message']} [{t['error']['code']}]"] if t["error"] else []), *([f"result    {json.dumps(t['result'])}"] if t["result"] else []),
                                    show.table(["at", "state", "reason"], [(show.clock(x["at"]), show.state(x["to_state"]), "" if x["reason"] == x["to_state"] else x["reason"]) for x in t["transitions"]])]))
        elif act in ("cancel", "pause", "resume"):
            show.data(r.call(f"tasks.{act}", task=a.task), f"{act.capitalize()} requested for {a.task}.")
        elif act == "run":
            robot = Robot.connect(a.device, r)
            spec = robot.describe(a.capability)["params"]
            args = {}
            for item in a.args:
                key, equals, text = item.partition("=")
                if not equals or key not in spec:
                    raise InvalidArguments("UNKNOWN_PARAM", f"{a.capability} takes {', '.join(spec) or 'no arguments'}, not {item!r}.")
                args[key] = parse_value(text, spec[key])
            run_task(r, a, robot, robot.tasks.create(a.capability, timeout_s=a.timeout, **args))


# --- Applications ---

def app_args(r: Runtime, name: str, device: str | None, values: list[str]) -> dict[str, Any]:
    if device:
        Robot.connect(device, r)  # applications cannot bring a device online themselves
    args, declared = pairs(values, "Arguments"), r.call("apps.get", app=name)["manifest"].get("args", {})
    for item in values:
        key, _, text = item.partition("=")
        if declared.get(key, {}).get("type") == "string" and not isinstance(args[key], str):  # a name such as 2026
            args[key] = text
    return {"app": name, "device": device or "", "args": args}


def wait_for_app(r: Runtime, name: str, run: str) -> None:
    path, seen = home_dir() / "logs/apps" / f"{name}.log", False

    def stop(*_: object) -> None:
        r.call("apps.stop", app=name)
    before = signal.signal(signal.SIGINT, stop)
    position = 0
    try:
        while True:
            app = r.call("apps.get", app=name)
            text = path.read_bytes() if path.exists() else b""
            for raw in text[position:].decode(errors="replace").splitlines():
                if f"--- {run}" in raw:
                    seen = True
                elif seen:
                    print(raw[raw.find("Z") + 4:] if " ! " not in raw[:40] else show.colour(raw[raw.find("Z") + 4:], "red"), flush=True)
            position = len(text)
            ended = next((x for x in app["runs"] if x["id"] == run and x["finished_at"]), None)
            if ended:
                show.note(f"{name} {show.state(ended['outcome'])}")
                if ended["outcome"] not in ("completed", "stopped"):
                    raise TaskEnded
                return
            time.sleep(0.1)
    finally:
        signal.signal(signal.SIGINT, before)


def _folder(path: str) -> Path:
    """The examples that come with a release are found by their short path from everywhere: examples/apps/..."""
    return Path(path) if Path(path).exists() or not (root() / path).is_dir() else root() / path


def _install(source: Path, r: Runtime, *, allow_unsigned: bool = False) -> dict[str, Any]:
    if source.is_dir():  # a folder is packaged and signed with this computer's own developer key
        source = packaging.build(source, home_dir() / "tmp" / f"{source.resolve().name}.yapp", packaging.load_key("developer"))
    return packaging.install(source, r, allow_unsigned=allow_unsigned)


def cmd_apps(a: Args) -> None:
    act = a.action or "list"
    with Runtime() as r:
        if act == "list":
            apps = r.call("apps.list")
            show.data(apps, show.table(["app", "version", "state", "needs", "description"], [
                (x["name"], x["version"], show.state(x["state"]), ", ".join(x["manifest"].get("requires", {}).get("capabilities", [])), x["manifest"].get("description", "")[:70]) for x in apps],
                "No applications installed. Try: yantra apps install examples/apps/pick-and-place"))
        elif act == "install":
            app = _install(_folder(a.path), r, allow_unsigned=a.allow_unsigned)
            m = app["manifest"]
            show.data(app, f"Installed {app['name']} {app['version']}, signed by {m.get('signed_by', 'nobody')}.\nIt may use: {', '.join(m.get('permissions', [])) or 'nothing'}")
        elif act == "show":
            app = {**r.call("apps.get", app=a.app), "versions": packaging.versions(a.app)}
            show.data(app, f"{app['name']} {app['version']}   {show.state(app['state'])}\n{app['manifest'].get('description', '')}\npermissions {', '.join(app['manifest'].get('permissions', [])) or 'none'}\nversions    {', '.join(app['versions'])}\n"
                      + show.table(["run", "started", "outcome"], [(x["id"], show.ago(x["started_at"]), show.state(x["outcome"] or "running")) for x in app["runs"][:8]], "It has not run yet."))
        elif act == "start":
            app = r.call("apps.start", **app_args(r, a.app, a.device, a.args))
            show.data(app, f"{a.app} is running (process {app['run']['pid']}).")
        elif act == "stop":
            show.data(r.call("apps.stop", app=a.app), f"Stopping {a.app}.")
        elif act == "logs":
            r.call("apps.get", app=a.app)
            for line in follow(home_dir() / "logs/apps" / f"{a.app}.log", a.lines, a.follow):
                print(line, flush=True)
        elif act == "rollback":
            app = packaging.rollback(a.app, r)
            show.data(app, f"{a.app} is back at version {app['version']}.")
        elif act == "uninstall":
            packaging.uninstall(a.app, r, delete_data=a.delete_data)
            show.data({"removed": a.app}, f"Removed {a.app}." + ("" if a.delete_data else " Its data is kept; delete it with --delete-data."))


def cmd_run(a: Args) -> None:
    """A script, an application folder, the name of an installed application, or a yantra/v1 task file."""
    path = _folder(a.target)
    if path.suffix == ".json" and path.exists():
        document = json.loads(path.read_text())
        if not compat.is_v1(document):
            raise InvalidArguments("INVALID_REQUEST", f"{path} is not a yantra/v1 task file.")
        with Runtime() as r:
            robot = Robot.connect(a.device or ("uno-1" if document["task"]["operation"] != "pickAndPlace" else "sim-scara-01"), r)
            task, notes = compat.task(document, robot)
            for n in notes:
                show.note(f"Converted {n}.")
            if task is None:
                reading = robot.read("sensors")["sensors"]["temperature"]
                show.data(reading, show.quantity(reading))
            else:
                run_task(r, a, robot, task)
        return
    if path.suffix == ".py" and path.exists():
        env = {**os.environ, "YANTRA_HOME": str(home_dir()), "YANTRA_ARGS": json.dumps(pairs(a.args, "Arguments")), **({"YANTRA_DEVICE": a.device} if a.device else {})}
        raise SystemExit(subprocess.run([sys.executable, str(path)], env=env).returncode)
    with Runtime() as r:
        name = a.target
        if path.is_dir():
            manifest = packaging.read_manifest(path)
            packaging.check_dependencies(manifest)
            name = manifest["name"]
            if machine.managed():  # the services cannot see the folders of a person
                _install(path, r)
            else:  # runs in place, still sandboxed
                r.call("apps.install", name=name, version=manifest["version"], path=str(path.resolve()), manifest=manifest)
        app = r.call("apps.start", **app_args(r, name, a.device, a.args))
        wait_for_app(r, name, app["run"]["id"])


def cmd_package(a: Args) -> None:
    if a.action == "key":
        kid = packaging.create_key(a.name)
        show.data({"name": a.name, "key_id": kid}, f"Created signing key {a.name} ({kid}). Share keys/trusted/{a.name}.pub, never {a.name}.pem.")
    elif a.action == "trust":
        kid = packaging.trust(a.name, Path(a.file).read_bytes())
        show.data({"name": a.name, "key_id": kid}, f"Packages signed by {a.name} ({kid}) can now be installed.")
    elif a.action == "trusted":
        keys = [{"name": name, "key_id": kid} for kid, (name, _) in packaging.trusted_keys().items()]
        show.data(keys, show.table(["name", "key"], [(k["name"], k["key_id"]) for k in keys], "No key is trusted. Create your own with: yantra package key NAME"))
    elif a.action == "distrust":
        packaging.distrust(a.name)
        show.data({"name": a.name}, f"Packages signed by {a.name} are refused from now on. What is installed already stays until you uninstall it.")
    elif a.action == "build":
        path = packaging.build(Path(a.path), Path(a.output) if a.output else None, None if a.unsigned else packaging.load_key(a.key))
        show.data({"package": str(path)}, f"Built {path}" + (" (unsigned)" if a.unsigned else f", signed with {a.key}"))
    elif a.action == "verify":
        c = packaging.check(Path(a.path), allow_unsigned=True)
        show.data({"name": c.name, "version": c.version, "signed_by": c.signed_by, "files": sorted(c.files)}, f"{c.name} {c.version}: {len(c.files)} files are intact, " + (f"signed by {c.signed_by}" if c.signed_by else "not signed"))


# --- Simulation, firmware, projects ---

def cmd_simulate(a: Args) -> None:
    service.start(home_dir())
    with Runtime() as r:
        known = {d["id"] for d in r.call("devices.list")}
        for d in service.VIRTUAL_DEVICES:
            if d["device"] == a.device and a.device not in known:
                r.call("devices.add", **d, auto_connect=False)
        robot = Robot.connect(a.device, r)
        if not robot.simulated:
            raise InvalidArguments("INVALID_REQUEST", f"{a.device} is physical hardware, not a simulation.")
        show.note(f"{robot.id}: {robot.info['model']}, {robot.info['protocol']}")
        if a.app:
            a.target, a.args = a.app, a.args or []
            cmd_run(a)
    if not a.headless:
        cmd_studio(a)


def cmd_firmware(a: Args) -> None:
    from .. import firmware

    if a.action == "build":
        path = firmware.build(a.board)
        show.data({"package": str(path)}, f"Built and signed {path}")
    elif a.action == "upload":
        info = firmware.check(Path(a.file))
        confirm(a, f"This replaces the program on the board at {a.port} with Yantra Micro {info['version']} for {info['board']}. A copy of the current program is saved first.", a.port)
        show.data(firmware.upload(Path(a.file), a.port, force=a.force), f"Uploaded Yantra Micro {info['version']} to {a.port}.")


def cmd_new(a: Args) -> None:
    source = root() / ("drivers/template" if a.kind == "driver" else "examples/template")
    target = Path(a.path or a.name)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", a.name):
        raise InvalidArguments("INVALID_REQUEST", "Names use lower-case letters, digits and hyphens.")
    if target.exists():
        raise InvalidArguments("INVALID_REQUEST", f"{target} already exists.")
    shutil.copytree(source, target)
    for path in target.rglob("*"):
        if path.is_file():
            text = path.read_text().replace("{{name}}", a.name).replace("{{publisher}}", a.publisher).replace("{{version}}", __version__).replace("NAME", a.name)
            path.write_text(text)
            if path.suffix == ".template":
                path.rename(path.with_suffix(""))
    show.data({"created": str(target)}, f"Created {target}. " + (f"Check it with: yantra drivers test {target}" if a.kind == "driver" else f"Run it with: yantra run {target} --device uno-1"))


def cmd_update(a: Args) -> None:
    from .. import updates

    if machine.managed() and (a.action or a.file):  # it restarts the services and checks the result
        done = machine.go_back() if a.action else machine.update(Path(a.file))
        show.data(done, f"YantraStack {done['version']} is in use. The release before, {done['previous']}, is kept for: yantra update rollback")
    elif a.action == "rollback":
        show.data(updates.rollback(), "Went back to the previous version. Restart with: yantra stop; yantra start")
    elif a.file:
        done = updates.install(Path(a.file))
        show.data(done, f"Installed YantraStack {done['version']}. The previous version is kept for: yantra update rollback")
    else:
        show.data({"version": __version__, "source_checkout": is_checkout()}, f"YantraStack {__version__}. " + ("This is a source checkout; update it with git, then: make build" if is_checkout() else "Install a newer signed release with: yantra update FILE.yup"))


def cmd_setup(a: Args) -> None:
    if a.boot:
        machine.first_start()
    elif a.file:
        machine.need_root()
        machine.set_up(json.loads(Path(a.file).read_text()))
    else:
        machine.need_root()
        machine.set_up(machine.ask())


def cmd_system(a: Args) -> None:
    if a.what == "provision":
        with Runtime() as r:
            show.data({"added": service.provision(home_dir(), r)}, "")
    elif a.what == "update":
        machine.answer_request()
    else:
        try:
            show.data(machine.health(), "Everything works")
        except YantraError as exc:
            print(exc.message)
            raise SystemExit(EXIT["failed"]) from None


def cmd_backup(a: Args) -> None:
    from .. import backup

    home = home_dir()
    if a.action == "create":
        path = backup.create(home, a.reason)
        backup.check(path)
        show.data({"backup": str(path)}, f"Saved {path}. Signing keys are not in it.")
    elif a.action == "restore":
        path = Path(a.file) if Path(a.file).is_file() else backup.find(home, a.file)
        info = backup.check(path)
        confirm(a, f"This replaces settings, history and applications with the backup from version {info['version']}. The present state is saved first.", "restore")
        running = service.stop(home)
        done = backup.restore(home, path)
        if running:
            service.start(home)
        show.data(done, f"Restored {path.name}. The replaced state was saved as {done['replaced_state_saved_as']}. Physical motion is off.")
    else:
        found = backup.listing(home)
        show.data(found, show.table(["backup", "size", "reason", "version"], [(b["name"], show.size(b["size_bytes"]), b["reason"], b["version"]) for b in found], "No backups yet. Make one with: yantra backup create"))


def cmd_users(a: Args) -> None:
    from yantra_api import access

    if a.action == "add":
        import getpass
        password = os.environ.get("YANTRA_PASSWORD") or getpass.getpass(f"Password for {a.name}: ")
        show.data(access.add_user(home_dir(), a.name, password, a.role), f"Added {a.name} as {a.role}.")
    elif a.action == "remove":
        access.remove_user(home_dir(), a.name)
        show.data({"removed": a.name}, f"Removed {a.name}.")
    elif a.action == "token":
        made = access.create_token(home_dir(), a.label, a.role, a.days)
        show.data(made, made["token"])
        if not show.as_json:  # apart from the token, which may go straight into a file
            print(f"Anyone with this token can use the API as {a.role} for {a.days} days. It is shown only once; end it in Studio under Settings.", file=sys.stderr)
    else:
        users = access.list_users(home_dir())
        show.data(users, show.table(["user", "role", "created"], [(u["name"], u["role"], show.ago(u["created_at"])) for u in users], "No users. Add one with: yantra users add NAME --role operator"))


def cmd_fleet(a: Args) -> None:
    from yantra_api import fleet

    home = home_dir()
    if a.action == "code":
        with fleet.local_hub(home) as hub:
            made = hub.create_code("local")
        if machine.managed():
            here = {"address": f"https://{platform.node()}.local", "certificate": machine.fingerprint()}
        else:
            here = service.address(home) or {"address": "ADDRESS", "certificate": None}
        command = f"yantra fleet join {here['address']} --code {made['code']}" + (f" --certificate {here['certificate']}" if here["certificate"] else "")
        show.data({"code": made["code"], "expires_at": int(made["expires_at"].timestamp() * 1000), "certificate": here["certificate"] or "", "command": command},
                  f"Within 15 minutes, on the computer that should report to this one:\n\n  {command}")
        if here["address"] == "ADDRESS":
            show.note("The service of this computer does not run, so nobody can join yet. Start it with: yantra studio")
        elif here["address"].startswith("http://"):
            show.note("The service listens only for this computer itself, which is enough for a second folder on it. For other computers, see docs/fleet.md.")
    elif a.action == "join":
        certificate = a.certificate
        if not certificate and a.hub.startswith("https://") and (certificate := fleet.certificate_of(a.hub)):
            shown = ":".join(certificate[i:i + 2] for i in range(0, 64, 2)).upper()
            if not sys.stdin.isatty():
                raise InvalidArguments("CONFIRMATION_REQUIRED", f"{a.hub} shows a certificate with the SHA-256 {shown}. If Studio on that computer shows the same under Fleet, add it: --certificate {shown}")
            print(f"{a.hub} shows a certificate with this SHA-256:\n  {shown[:47]}\n  {shown[48:]}\nCompare it with the one that Studio on that computer shows under Fleet.")
            if input("Is it the same? (yes/no) ").strip().lower() != "yes":
                raise InvalidArguments("CONFIRMATION_REQUIRED", "Not confirmed. This computer did not join, and nothing was sent.")
        done = fleet.join(home, a.hub, a.code, a.name or platform.node().split(".")[0], a.allow, certificate)
        if not machine.managed():
            service.start(home)
            service.serve(home)
        meaning = {"watch": "It can see this computer and change nothing", "stop": "It can see this computer, and stop tasks and applications", "operate": "It can see this computer, and run and stop tasks and applications"}[a.allow]
        show.data(done, f"This computer is now {done['name']} in the fleet of {done['hub_name']}. {meaning}.")
    elif a.action == "allow":
        done = fleet.permit(home, a.level)
        show.data(done, f"{done['hub_name']} may now {a.level}.")
    elif a.action == "leave":
        done = fleet.leave(home)
        show.data(done, f"This computer no longer reports to {done['left']}.")
        if not done["hub_was_told"]:
            show.note("The hub could not be reached. Remove this computer there, too, in Studio under Fleet.")
    elif a.action == "stop":
        done = fleet.ask(home, a.name, "stop_all", {})
        said = {"done": f"{a.name} stopped {len((done['result'] or {}).get('stopped', []))} tasks, applications and armed machines.", "refused": f"{a.name} refused: {(done['result'] or {}).get('message')}"}
        show.data({k: done[k] for k in ("id", "state", "result")}, said.get(done["state"], f"{a.name} did not answer. Nobody knows whether anything was stopped."))
        if done["state"] != "done":
            raise SystemExit(EXIT["failed"])
    else:
        with fleet.local_hub(home) as hub:
            nodes = hub.nodes()
        member = fleet.membership(home)
        rows = [(n["name"] + (" (this computer)" if n["local"] else ""), show.state("online" if n["online"] else "offline"), n["version"], f"{n['online_devices']} of {n['devices']}", str(n["active_tasks"]), "" if n["local"] else n["allow"], n["problem"]) for n in nodes]
        text = show.table(["computer", "state", "version", "devices online", "tasks", "fleet may", ""], rows, "No computers yet.")
        if member:
            text += f"\n\nThis computer reports to {member['hub']} as {member['name']}, which may {member['allow']} here. " + ("Connected." if member["connected"] else f"Not connected: {member['message']}")
        show.data({"membership": member, "computers": [{k: int(v.timestamp() * 1000) if hasattr(v, "timestamp") else v for k, v in n.items()} for n in nodes]}, text)


def cmd_ask(a: Args) -> None:
    from yantra_ai.cli import ask

    with Runtime() as r:
        ask(r, a)


def cmd_see(a: Args) -> None:
    with Runtime() as r:
        from yantra_ai.cli import see

        see(r, a)


def cmd_models(a: Args) -> None:
    from yantra_ai.cli import models

    models(a)


def cmd_version(a: Args) -> None:
    out = {"yantrastack": __version__, "python": sys.version.split()[0]}
    try:
        out["yantrad"] = subprocess.run([find_binary("yantrad"), "--version"], capture_output=True, text=True, timeout=10).stdout.split()[-1]
    except YantraError:
        out["yantrad"] = "not built"
    show.data(out, f"yantra {out['yantrastack']} (runtime {out['yantrad']}, Python {out['python']})")


GLUE = {
    "bash": '_yantra() { COMPREPLY=($(yantra __complete "${COMP_WORDS[@]:1:COMP_CWORD}" 2>/dev/null)); }\ncomplete -o default -F _yantra yantra',
    "zsh": '#compdef yantra\n_yantra() { compadd -- ${(f)"$(yantra __complete ${words[2,CURRENT]} 2>/dev/null)"} || _files }\ncompdef _yantra yantra',
    "fish": "complete -c yantra -a '(yantra __complete (commandline -opc)[2..] (commandline -ct) 2>/dev/null)'",
}


def cmd_completion(a: Args) -> None:
    print(GLUE[a.shell])


def complete(parser: argparse.ArgumentParser, words: list[str]) -> list[str]:
    """Candidates for the last word."""
    current = words[-1] if words else ""
    for word in words[:-1]:
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction) and word in action.choices:
                parser = action.choices[word]
                break
    out: list[str] = []
    for action in parser._actions:
        if current.startswith("-"):
            out += action.option_strings
        elif isinstance(action, argparse._SubParsersAction):
            out += [c for c in action.choices if not c.startswith("_")]
        elif action.dest in ("device", "app", "task") and service.is_running() and (not action.option_strings or words[-2:-1] == [f"--{action.dest}"]):
            with Runtime() as r:
                out += [x.get("id") or x["name"] for x in r.call({"device": "devices.list", "app": "apps.list", "task": "tasks.list"}[action.dest])]
        elif action.choices and not action.option_strings:
            out += [str(c) for c in action.choices]
    return sorted(c for c in out if c.startswith(current))


# --- Parser ---

def build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print machine-readable JSON")
    shared.add_argument("--home", default=argparse.SUPPRESS, help="YantraStack folder (default: $YANTRA_HOME or ~/.yantra)")
    yes = argparse.ArgumentParser(add_help=False)
    yes.add_argument("--yes", action="store_true", help="confirm without asking")
    parser = argparse.ArgumentParser(prog="yantra", description="Run the same robot application on different machines.", parents=[shared])
    commands = parser.add_subparsers(metavar="COMMAND", required=True)

    def add(name: str, fn: Callable[[Args], None], text: str, **kw: Any) -> argparse.ArgumentParser:
        p = commands.add_parser(name, help=text, description=text, parents=[shared, *kw.pop("parents", [])])
        p.set_defaults(fn=fn, action=None)
        return p

    def actions(p: argparse.ArgumentParser, *, required: bool = False) -> Callable[..., argparse.ArgumentParser]:
        sub = p.add_subparsers(dest="action", metavar="ACTION", required=required)

        def one(name: str, text: str, **kw: Any) -> argparse.ArgumentParser:
            return sub.add_parser(name, help=text, description=text, parents=[shared, *kw.pop("parents", [])])
        return one

    p = add("init", cmd_init, "create the YantraStack folder")
    p.add_argument("--no-virtual", action="store_true", help="do not register the virtual devices")
    p = add("start", cmd_start, "start the runtime")
    p.add_argument("--foreground", action="store_true", help="stay attached and log to the terminal")
    add("stop", cmd_stop, "stop the runtime and Studio")
    add("status", cmd_status, "show what is running")
    p = add("doctor", cmd_doctor, "check the installation")
    p.add_argument("--report", metavar="FILE.zip", help="also write a diagnostic report")
    p = add("studio", cmd_studio, "open Yantra Studio in the browser")
    p.add_argument("--port", type=int, help="default: 8787, or a free one if that is taken")
    p.add_argument("--no-browser", action="store_true", help="only print the address")

    act = actions(add("devices", cmd_devices, "list and manage devices"))
    act("list", "list registered devices")
    for name, text in (("show", "show one device"), ("remove", "forget a device"), ("connect", "connect a device"), ("disconnect", "disconnect a device"), ("disarm", "stop allowing motion")):
        act(name, text).add_argument("device")
    p = act("add", "register a device")
    p.add_argument("device")
    p.add_argument("--driver", required=True, help="see: yantra drivers list")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="driver setting, such as port=/dev/ttyACM0 or max_speed=0.4m/s")
    p.add_argument("--no-auto-connect", action="store_true", help="do not connect it when the runtime starts")
    p = act("read", "read its current state")
    p.add_argument("device")
    p.add_argument("--query", help="ask for something specific, such as digital")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="parameter of the query, such as pin=7")
    p = act("watch", "print its state as it changes")
    p.add_argument("device")
    p.add_argument("--hz", type=float, default=2, help="how often a second, 0.1 to 60 (2)")
    p = act("commission", "record that a person has checked a physical machine", parents=[yes])
    p.add_argument("device")
    p.add_argument("--approved-by", metavar="NAME", help="who has checked it")
    p.add_argument("--notes", default="", help="anything the next person should know")
    for flag, text in (("--emergency-stop-tested", "the independent emergency stop was pressed and it worked"), ("--limits-reviewed", "speeds, workspace and payload suit this place"), ("--risk-assessment-done", "somebody qualified has assessed the risks")):
        p.add_argument(flag, action="store_true", help=text)
    p = act("arm", "allow a commissioned machine to move for a short time", parents=[yes])
    p.add_argument("device")
    p.add_argument("--ttl", type=int, default=60, help="for how many seconds (60)")
    add("discover", cmd_discover, "find boards and cameras")
    p = add("connect", cmd_devices, "connect a device")
    p.set_defaults(action="connect")
    p.add_argument("device")

    act = actions(add("drivers", cmd_drivers, "list, check and install drivers"))
    act("list", "list installed drivers")
    p = act("install", "install a driver folder")
    p.add_argument("path")
    p.add_argument("--no-test", action="store_true", help="skip the checks")
    p = act("test", "run the driver checks")
    p.add_argument("path")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="driver setting that the checks shall use")

    act = actions(add("apps", cmd_apps, "install and run applications"))
    act("list", "list installed applications")
    p = act("install", "install a .yapp package or an application folder")
    p.add_argument("path")
    p.add_argument("--allow-unsigned", action="store_true", help="accept it without knowing who made it")
    for name, text in (("show", "show one application"), ("stop", "stop an application"), ("rollback", "go back to the previous version")):
        act(name, text).add_argument("app")
    p = act("start", "start an application in the background")
    p.add_argument("app")
    p.add_argument("--device", help="the robot or board it shall use")
    p.add_argument("args", nargs="*", metavar="NAME=VALUE", help="see: yantra apps show APP")
    p = act("logs", "show what an application printed")
    p.add_argument("app")
    p.add_argument("-n", "--lines", type=int, default=50, help="how many (50)")
    p.add_argument("-f", "--follow", action="store_true", help="keep printing new lines")
    p = act("uninstall", "remove an application")
    p.add_argument("app")
    p.add_argument("--delete-data", action="store_true", help="also delete what it has stored")

    running = argparse.ArgumentParser(add_help=False, parents=[yes])
    running.add_argument("--plan-only", action="store_true", help="check without running")
    p = add("run", cmd_run, "run a script, an application, or a yantra/v1 task file", parents=[running])
    p.add_argument("target", help="file.py, file.yaml, or the name or folder of an application")
    p.add_argument("--device", help="the robot or board it shall use")
    p.add_argument("args", nargs="*", metavar="NAME=VALUE", help="arguments of the program")
    act = actions(add("tasks", cmd_tasks, "list, run and stop tasks"))
    p = act("list", "list recent tasks")
    p.add_argument("--active", action="store_true", help="only those that wait or run")
    p.add_argument("--limit", type=int, default=20, help="how many (20)")
    for name, text in (("show", "show one task and its history"), ("cancel", "stop a task"), ("pause", "pause a task"), ("resume", "resume a paused task")):
        act(name, text).add_argument("task")
    p = act("run", "run one operation", parents=[running])
    p.add_argument("device")
    p.add_argument("capability", help="such as arm.move_to")
    p.add_argument("args", nargs="*", metavar="NAME=VALUE", help="such as target=0.1,0,0.2m or yaw=90deg")
    p.add_argument("--timeout", type=float, default=120, help="stop it after so many seconds (120)")

    p = add("simulate", cmd_simulate, "open a simulated robot", parents=[running])
    p.add_argument("device", nargs="?", default="sim-arm-01")
    p.add_argument("--app", help="application folder or name to run on it")
    p.add_argument("--headless", action="store_true", help="do not open Studio")
    p.add_argument("--port", type=int, help="default: 8787, or a free one if that is taken")
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    p.add_argument("args", nargs="*", metavar="NAME=VALUE", help="arguments of the application")
    p = add("ask", cmd_ask, "describe a task in words and review the plan", parents=[yes])
    p.add_argument("text", help="for example: put the red box on the second shelf")
    p.add_argument("--device", default="sim-arm-01", help="which robot shall do it (sim-arm-01)")
    p.add_argument("--provider", default="offline", choices=["offline", "claude", "local"], help="who interprets the words: rules on this computer (default), Claude, or a model server on this computer")
    p.add_argument("--share-picture", action="store_true", help="also send the camera picture to the provider")
    p.add_argument("--hardware", action="store_true", help="confirm that a physical machine may move")
    p = add("see", cmd_see, "find objects in a robot's camera picture")
    p.add_argument("device", nargs="?", default="sim-arm-01")
    p.add_argument("--camera", default="", help="which of its cameras (the one above the scene, or the only one)")
    p.add_argument("--model", default="", help="also ask a model for the shapes, such as shapes")
    p.add_argument("--save", metavar="FILE.png", help="keep the picture with the results drawn into it")
    act = actions(add("models", cmd_models, "manage AI models on this computer"))
    act("list", "list models")
    act("show", "what a model is, and how it was trained and measured").add_argument("model")
    p = act("benchmark", "measure its speed on this computer")
    p.add_argument("model")
    p.add_argument("--runs", type=int, default=200, help="how many pictures (200)")
    p.add_argument("--processor", choices=["cpu", "gpu"], default="cpu", help="where it shall run (cpu)")
    p = act("package", "make a signed .ymodel package from a folder with model.json")
    p.add_argument("path")
    p.add_argument("-o", "--output", metavar="FILE", help="where to write it (this folder)")
    p.add_argument("--key", default="developer", help="signing key, see: yantra package key (developer)")
    p = act("add", "add a .ymodel package")
    p.add_argument("path")
    p.add_argument("--allow-unsigned", action="store_true", help="accept it without knowing who made it")
    p = act("remove", "remove a model that was added")
    p.add_argument("model")
    p.add_argument("version")
    p = add("logs", cmd_logs, "show the runtime's log")
    p.add_argument("-n", "--lines", type=int, default=50, help="how many (50)")
    p.add_argument("-f", "--follow", action="store_true", help="keep printing new lines")
    p.add_argument("--level", choices=["debug", "info", "warning", "error"], default="info", help="smallest severity (info)")
    p.add_argument("--component", help="only one part, such as scheduler")
    p = add("monitor", cmd_monitor, "watch devices, tasks and events live")
    p.add_argument("--topic", default="*", help="with --json: which events to print")
    p.add_argument("--once", action="store_true", help="print the present state and end")
    p = add("config", cmd_config, "read and change settings", parents=[yes])
    p.add_argument("action", choices=["get", "set"], nargs="?", default="get")
    p.add_argument("key", nargs="?", help="such as runtime.log_level; without it all are shown")
    p.add_argument("value", nargs="?", help="for set")

    act = actions(add("package", cmd_package, "build and check application packages"), required=True)
    p = act("build", "build a signed .yapp package")
    p.add_argument("path")
    p.add_argument("-o", "--output", metavar="FILE", help="where to write it (this folder)")
    p.add_argument("--key", default="developer", help="signing key, see: yantra package key (developer)")
    p.add_argument("--unsigned", action="store_true", help="for your own tests; others have to allow it")
    act("verify", "check a package").add_argument("path")
    act("key", "create a signing key").add_argument("name")
    p = act("trust", "trust another publisher's public key")
    p.add_argument("name")
    p.add_argument("file")
    act("trusted", "list the keys that this computer trusts")
    act("distrust", "refuse packages signed with a key from now on").add_argument("name")
    act = actions(add("firmware", cmd_firmware, "build and upload Yantra Micro firmware"), required=True)
    act("build", "compile and sign firmware").add_argument("board", choices=["uno", "nano", "mega", "esp32", "stm32"])
    p = act("upload", "write firmware to a board", parents=[yes])
    p.add_argument("file")
    p.add_argument("--port", required=True, help="see: yantra discover")
    p.add_argument("--force", action="store_true", help="upload even if the board identifies as another type")
    p = add("new", cmd_new, "create an application or driver from a template")
    p.add_argument("kind", choices=["app", "driver"])
    p.add_argument("name")
    p.add_argument("--path", help="folder to create (its name, here)")
    p.add_argument("--publisher", default="Your name", help="who makes it")
    act = actions(add("backup", cmd_backup, "save and restore settings, history and applications"))
    act("list", "list backups")
    act("create", "make a backup now").add_argument("--reason", default="manual", help="a few words that become part of its name")
    act("restore", "put a backup back", parents=[yes]).add_argument("file", help="name from the list, or a file")
    act = actions(add("users", cmd_users, "manage who may sign in to Studio"))
    act("list", "list users")
    p = act("add", "add a user")
    p.add_argument("name")
    p.add_argument("--role", choices=["admin", "operator", "viewer"], default="operator", help="what they may do (operator)")
    act("remove", "remove a user").add_argument("name")
    p = act("token", "create an API token for a script or a monitoring system")
    p.add_argument("label", help="what it is for, such as prometheus")
    p.add_argument("--role", choices=["admin", "operator", "viewer"], default="viewer", help="what it may do (viewer)")
    p.add_argument("--days", type=int, default=365, help="how long it is valid, at most 365")
    act = actions(add("fleet", cmd_fleet, "watch several computers from one of them"))
    act("list", "list the computers that report to this one")
    act("code", "let another computer report to this one")
    p = act("join", "report to another computer")
    p.add_argument("hub", help="its address, such as https://robot-1.local")
    p.add_argument("--code", required=True, help="from Studio on that computer, under Fleet, or from: yantra fleet code")
    p.add_argument("--certificate", default="", metavar="SHA256", help="of that computer; without it you are asked to compare it")
    p.add_argument("--name", help="how this computer is called in the fleet")
    p.add_argument("--allow", choices=["watch", "stop", "operate"], default="stop", help="what may be done here from there (stop)")
    act("allow", "change what may be done here from there").add_argument("level", choices=["watch", "stop", "operate"])
    act("leave", "no longer report to the other computer")
    act("stop", "stop all tasks and applications of a computer in the fleet").add_argument("name")
    p = add("update", cmd_update, "show the version or install a signed update")
    p.add_argument("file", nargs="?", help="signed update (.yup), or the word rollback")
    if machine.managed():
        p = add("setup", cmd_setup, "give this computer a name, an account and a network")
        p.add_argument("file", nargs="?", help="yantra-setup.json with the answers, instead of questions")
        p.add_argument("--boot", action="store_true", help=argparse.SUPPRESS)
        p = add("system", cmd_system, "what the services of this computer use")
        p.add_argument("what", choices=["provision", "health", "update"])
    p = add("completion", cmd_completion, "print shell completion code")
    p.add_argument("shell", choices=list(GLUE))
    add("version", cmd_version, "show versions")
    _placeholders(parser)
    return parser


def _placeholders(parser: argparse.ArgumentParser) -> None:
    """DEVICE instead of device, so that the help shows what has to be replaced."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for p in action.choices.values():
                _placeholders(p)
        elif not action.option_strings and not action.metavar and not action.choices:
            action.metavar = action.dest.upper()


def main(argv: list[str] | None = None) -> int:
    try:
        try:
            return run(sys.argv[1:] if argv is None else argv)
        finally:
            sys.stdout.flush()  # a reader that left early, such as head, is noticed only when something is written
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


def run(argv: list[str]) -> int:
    parser = build_parser()
    if argv[:1] == ["__complete"]:
        print("\n".join(complete(parser, argv[1:])))
        return 0
    a, rest = parser.parse_known_args(argv)
    if any("=" not in word or word.startswith("-") for word in rest) or (rest and not hasattr(a, "args")):
        parser.error(f"unrecognized arguments: {' '.join(rest)}")
    if rest:  # Python 3.12 does not find NAME=VALUE behind an option by itself
        a.args = [*a.args, *rest]
    show.as_json = getattr(a, "json", False)
    if getattr(a, "home", None):
        os.environ["YANTRA_HOME"] = str(Path(a.home).expanduser().resolve())
    if a.fn is cmd_update and a.file == "rollback":
        a.action, a.file = "rollback", None
    try:
        a.fn(a)
        return 0
    except TaskEnded:
        return EXIT["task_failed"]
    except YantraError as exc:
        if show.as_json:
            print(json.dumps({"error": exc.to_dict()}), file=sys.stderr)
        else:
            print(f"{show.colour('Error:', 'red', sys.stderr)} {exc.message} [{exc.code}]", file=sys.stderr)
            for issue in exc.details.get("issues", [])[1:]:
                print(f"       {issue['message']}", file=sys.stderr)
        return EXIT["not_running"] if isinstance(exc, ConnectionFailed) else EXIT["failed"]
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
