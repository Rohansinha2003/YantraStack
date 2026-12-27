#!/usr/bin/env python3
"""Writes docs/reference/ from the source code, so that it cannot say something else than the code.

    scripts/docs.py           write every page again (scripts/generate.sh does it, too)
    scripts/docs.py --check   only say whether they are up to date; the tests do that

It starts a runtime of its own with simulated devices to ask them what they offer, so the runtime has to be built.
"""

from __future__ import annotations

import argparse
import contextlib
import inspect
import json
import os
import re
import sys
import tempfile
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "sdk/python"), str(ROOT / "services/api"), str(ROOT / "ai")]
OUT = ROOT / "docs/reference"
NOTE = "<!-- Written by scripts/docs.py. Change the source instead. -->\n"
Json = dict[str, Any]


def table(head: list[str], rows: list[list[str]]) -> str:
    used = [i for i, title in enumerate(head) if i == 0 or title or any(row[i] for row in rows)]  # no column without a title and without content
    head, rows = [head[i] for i in used], [[row[i] for i in used] for row in rows]
    clean = [[re.sub(r"\s+", " ", str(c)).replace("|", "\\|") for c in row] for row in rows]
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(row) + " |" for row in clean)]) + "\n"


def code(language: str, text: str) -> str:
    return f"```{language}\n{textwrap.dedent(text).strip()}\n```\n"


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + ("." if text and not text.endswith(".") else "")


def number(n: Any) -> str:
    return f"[{', '.join(map(number, n))}]" if isinstance(n, list) else f"{n:g}"


# --- A runtime to ask ---

DEVICES: list[tuple[str, str, Json]] = [
    ("sim-arm-01", "sim-arm", {"model": "six-axis"}), ("sim-scara-01", "sim-arm", {"model": "scara"}), ("sim-gantry-01", "sim-arm", {"model": "gantry"}), ("sim-rover-01", "sim-mobile", {}),
    ("sim-quadruped-01", "sim-mobile", {"model": "quadruped"}), ("sim-humanoid-01", "sim-humanoid", {}), ("uno-1", "virtual-uno", {}), ("pi-1", "virtual-pi", {}), ("this-computer", "computer", {})]


@contextlib.contextmanager
def runtime() -> Iterator[Any]:
    from conftest import Daemon

    with tempfile.TemporaryDirectory(prefix="yd-", dir="/tmp") as home:
        daemon = Daemon(Path(home)).start()
        try:
            r = daemon.connect()
            for name, driver, config in DEVICES:
                r.call("devices.add", device=name, driver=driver, config=config, auto_connect=False)
            waiting = [r.submit("devices.connect", device=name) for name, _, _ in DEVICES]
            for w in waiting:
                w.result(60)
            yield r
        finally:
            daemon.stop()


# --- Interfaces and capabilities ---

def params(p: Json) -> str:
    out = []
    for name, spec in p.items():
        kind = {"vector3": "x, y and z", "numbers": "x and y" if spec.get("length") == 2 else "list of numbers"}.get(spec["type"], spec["type"])
        facts = [kind] if not spec.get("enum") else [", ".join(f"`{v}`" for v in spec["enum"])]
        facts += [f"in {spec['unit']}"] if spec.get("unit", "1") != "1" else []
        facts += [f"frame {spec['frame']}"] if spec.get("frame") else []
        if "min" in spec and "max" in spec:
            facts.append(f"{number(spec['min'])} to {number(spec['max'])}")
        elif "min" in spec or "max" in spec:
            facts.append(f"at least {number(spec['min'])}" if "min" in spec else f"at most {number(spec['max'])}")
        if spec.get("required"):
            facts.append("required")
        out.append(f"`{name}`: {', '.join(facts)}" + (f" ({spec['help'].rstrip('.')})" if spec.get("help") else ""))
    return "<br>".join(out) or "none"


def interfaces(r: Any) -> str:
    from yantrastack.interfaces import INTERFACES

    out = [NOTE, "# Interfaces and capabilities\n", "An interface is a promise. A device that names one reports these channels in these units, answers these queries and offers these operations. It may offer more. The conformance suite checks it (`yantra drivers test FOLDER`), and an application can rely on it.\n", "## Interfaces\n"]
    rows = []
    for name, i in INTERFACES.items():
        channels = "<br>".join(f"`{c}`: " + ", ".join(f"{'any name' if k == '*' else k} ({u if u != '1' else 'no unit'})" for k, u in values.items()) for c, values in i.channels.items())
        rows.append([f"`{name}`", i.about, channels or "–", ", ".join(f"`{q}`" for q in i.queries) or "–", ", ".join(f"`{o}`" for o in i.operations) or "–"])
    out += [table(["Interface", "Meaning", "Channels", "Queries", "Operations"], rows), "Positions are in metres and angles in radians. A value is written as `{\"value\": 0.3, \"unit\": \"m\", \"frame\": \"world\"}`, and the runtime never converts one into another.\n",
            "## What the shipped devices offer\n", "Asked from the devices themselves, with their usual settings. The limits belong to these models; ask your own device with `yantra devices show NAME`. Drivers for hardware are described next to their code: [Universal Robots](../../drivers/robotic-arms/universal-robots/README.md), [Unitree](../../drivers/humanoids/unitree/README.md), [boards with Yantra Micro](../yantra-micro.md), [ROS 2 bases](../ros2.md).\n"]
    for name, driver, _ in DEVICES:
        d = r.call("devices.get", device=name)
        offered = [i for i in d["interfaces"] if i not in ("Camera", "Battery")] if name == "this-computer" else d["interfaces"]  # depends on the computer
        out += [f"### {name}\n", f"Driver `{driver}`, {'simulated' if d['simulated'] else 'hardware'}. Interfaces: {', '.join(offered)}.\n"]
        rows = []
        for c in sorted(d["capabilities"], key=lambda c: str(c["name"])):
            marks = [m for m, on in (("moves", c.get("physical_motion")), ("can pause", c.get("pausable")), ("can be steered", c.get("steering"))) if on]
            given = params(c.get("params", {})) + (f"<br>Kept up to date while it runs: {params(c['steering']['params'])}" if c.get("steering") else "")
            rows.append([f"`{c['name']}`", c.get("description", ""), given, ", ".join(marks) or "–"])
        out.append(table(["Operation", "What it does", "Parameters", ""], rows) if rows else "It offers no operations.\n")
    return "\n".join(out)


# --- The protocol of the runtime ---

RPC: dict[str, tuple[str, str, str]] = {  # method: permission, parameters, meaning
    "session.open": ("–", "token", "Signs in. The first call of every connection. Answers with name, role and version."),
    "session.whoami": ("any session", "", "Name, role and grants of this session."),
    "system.status": ("system.read", "", "Version, uptime, memory, number of devices, tasks and applications, and whether physical motion is allowed."),
    "system.methods": ("system.read", "", "The names of these methods."),
    "system.doctor": ("system.read", "", "Checks of the installation, each with a result and a message."),
    "system.stop": ("system.admin", "", "Stops the runtime in order: tasks are cancelled, machines brought to rest, applications ended."),
    "config.list": ("config.read", "", "Every setting with its value, default, limits and explanation. See [settings](settings.md)."),
    "config.set": ("config.write", "key, value", "Changes one setting. Turning off physical motion disarms every machine."),
    "logs.tail": ("logs.read", "limit, component, level", "The newest lines of the log."),
    "audit.list": ("audit.read", "limit, before", "Who changed what, newest first."),
    "events.recent": ("events.read", "topic, limit, before", "Recorded events, newest first. `*` stands for anything. Whoever may read tasks may read `task.*`."),
    "events.subscribe": ("events.read", "topic", "Sends each new event as the notification `event`, until `streams.close`."),
    "streams.close": ("any session", "stream", "Ends a subscription."),
    "drivers.list": ("drivers.read", "", "Installed drivers with their manifests and why one cannot be used."),
    "drivers.get": ("drivers.read", "name", "One driver."),
    "drivers.rescan": ("devices.manage", "", "Looks for new drivers."),
    "devices.list": ("devices.read", "", "Every device with descriptor, capabilities, state, commissioning and fault."),
    "devices.get": ("devices.read", "device", "One device."),
    "devices.discover": ("devices.read", "", "USB devices, and which driver knows them."),
    "devices.add": ("devices.manage", "device, driver, config, auto_connect", "Registers a device. Hardware is connected when somebody asks for it, or at the next start with auto_connect."),
    "devices.remove": ("devices.manage", "device", "Forgets a device."),
    "devices.connect": ("devices.control", "device", "Starts the driver and connects."),
    "devices.disconnect": ("devices.control", "device", "Ends the driver. Running tasks are stopped first."),
    "devices.read": ("devices.read", "device, channels", "The present state, measured by the driver."),
    "devices.query": ("devices.read", "device, name, params", "Something larger or rarer than the state, such as `camera`, `scene`, `map` or `locations`."),
    "devices.watch": ("devices.read", "device, hz", "Sends the state as the notification `telemetry`, 0.1 to 60 times a second."),
    "devices.commission": ("devices.commission", "device, record", "Records that a person has checked a physical machine. See [safety](../safety.md)."),
    "devices.arm": ("devices.arm", "device, ttl_s", "Allows a commissioned machine to move for a limited time."),
    "devices.disarm": ("devices.control", "device", "Takes that back at once, and stops what moves."),
    "resources.list": ("devices.read", "", "Who uses which part of which machine."),
    "resources.lease": ("resources.lease", "resource, ttl_s", "Reserves a part, such as `sim-arm-01/motion`, so that nobody else can use it."),
    "resources.release": ("resources.lease", "resource", "Gives it back."),
    "tasks.check": ("tasks.run", "device, capability, args", "Asks whether this would be possible, without creating a task."),
    "tasks.create": ("tasks.run", "device, capability, args, timeout_ms, priority, on_busy, while_connected", "Creates a task. Nothing moves. With `while_connected` it is cancelled when this connection ends."),
    "tasks.plan": ("the task's owner", "task", "Lets the driver check it against the machine as it is now. The plan has a basis that a start can insist on."),
    "tasks.start": ("tasks.run", "task, basis, issued_at", "Checks it again and starts it. A physical task needs `issued_at`, the time of the decision in milliseconds."),
    "tasks.run": ("tasks.run", "like tasks.create and tasks.start", "Both in one."),
    "tasks.steer": ("tasks.run", "task, set_points, issued_at", "New aims for a task that can be steered. It stops when they stop coming."),
    "tasks.cancel": ("tasks.cancel", "task, reason", "Asks for a stop and answers at once. The task has ended when `tasks.wait` says so."),
    "tasks.pause": ("tasks.cancel", "task", "Holds a task that can pause."),
    "tasks.resume": ("tasks.cancel", "task", "Lets it go on."),
    "tasks.get": ("tasks.read", "task", "One task with every change of its state."),
    "tasks.list": ("tasks.read", "device, state, owner, active, limit, before", "Tasks, newest first."),
    "tasks.wait": ("tasks.read", "task, timeout_ms", "Answers when the task has ended, or with its present state after the time."),
    "apps.list": ("apps.read", "", "Installed applications."),
    "apps.get": ("apps.read", "app", "One application with its newest 20 runs."),
    "apps.install": ("apps.manage", "name, version, path, manifest", "Registers an unpacked application. Packages are checked and unpacked before by `yantra apps install` or the API."),
    "apps.uninstall": ("apps.manage", "app", "Forgets it. Its files are deleted afterwards by `yantra apps uninstall` or the API, its data only on request."),
    "apps.start": ("apps.control", "app, device, args", "Starts it in its sandbox."),
    "apps.stop": ("apps.control", "app", "Ends it, and cancels what it started."),
    "apps.logs": ("logs.read", "app, limit", "What it wrote."),
}


def protocol(r: Any) -> str:
    real = {"session.open": ""} | {m["method"]: m["permission"] for m in r.call("system.methods")}
    if set(RPC) != set(real):
        raise SystemExit(f"scripts/docs.py does not describe the methods of the runtime. Missing: {sorted(set(real) - set(RPC))}. Gone: {sorted(set(RPC) - set(real))}")
    if wrong := [m for m, permission in real.items() if permission and permission != RPC[m][0]]:
        raise SystemExit(f"scripts/docs.py names another permission than the runtime for {', '.join(wrong)}.")
    roles = {}
    source = (ROOT / "core/permissions/permissions.hpp").read_text()
    for role, grants in re.findall(r'\{"(admin|operator|viewer)",\s*\{([^}]*)\}\}', source):
        roles[role] = re.findall(r'"([^"]+)"', grants)
    out = [NOTE, "# Protocol of the runtime\n", textwrap.dedent("""\
        `yantrad` listens on the Unix socket `run/yantrad.sock` in the YantraStack folder. Each message is one line of JSON-RPC 2.0, at most 8 MB. The SDKs, the command line and the API all use it. Only the owner of the folder can open the socket, and every connection signs in with a token first: the administrator token in `run/admin.token`, which is new after each start, or the token that an application gets for one run.
        """), code("json", '{"jsonrpc": "2.0", "id": 1, "method": "session.open", "params": {"token": "…"}}\n{"jsonrpc": "2.0", "id": 2, "method": "tasks.run", "params": {"device": "sim-arm-01", "capability": "arm.home"}}'),
           "An error has a code that programs can rely on, a message for people, and details: `{\"code\": -32000, \"message\": \"…\", \"data\": {\"code\": \"DEVICE_OFFLINE\", \"details\": {…}}}`. Requests are answered in the order in which they are ready, not in which they were sent.\n",
           table(["Method", "Permission", "Parameters", "What it does"], [[f"`{m}`", f"`{p}`" if "." in p else p, ", ".join(f"`{x.strip()}`" for x in a.split(",")) if a and not a.startswith("like") else a or "–", about] for m, (p, a, about) in RPC.items()])]
    if roles:
        out += ["## Roles\n", table(["Role", "May"], [[role, ", ".join(f"`{g}`" for g in grants)] for role, grants in roles.items()]), "An application has exactly the permissions that its manifest asks for and that a person accepted at the installation.\n"]
    return "\n".join(out)


def settings(r: Any) -> str:
    rows = [[f"`{s['key']}`", s["help"], f"`{json.dumps(s['default'])}`" if s["key"] != "runtime.python" else "the Python of the installation", f"{number(s['min'])} to {number(s['max'])}" if "min" in s else "–", "at the next start" if s["restart_required"] else "at once"] for s in r.call("config.list")]
    return "\n".join([NOTE, "# Settings\n", "Read and change them with `yantra config`, in Studio under Settings, or in `config.json` in the YantraStack folder while the runtime does not run. Safety settings ask for confirmation, and turning them on is written into the audit log.\n", table(["Setting", "Meaning", "Default", "Limits", "Takes effect"], rows)])


# --- The command line ---

def command_line() -> str:
    os.environ["COLUMNS"] = "110"
    from yantrastack.cli.main import build_parser

    parser = build_parser()
    out = [NOTE, "# Command line\n", "Every command knows `--help`, and with `--json` it prints JSON for programs. Exit codes: 0 done, 1 refused or failed, 2 wrong use, 3 the runtime does not run, 4 the task did not succeed. `yantra completion zsh` (or `bash`, `fish`) prints completion for your shell.\n",
           "On a computer that was set up with the system image or the installer there are two more: `sudo yantra setup` gives it a name, an account and a network, and `yantra system health` checks the services. See [operating system](../operating-system.md).\n"]

    def children(p: argparse.ArgumentParser) -> tuple[dict[str, argparse.ArgumentParser], dict[str, str]]:
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                return dict(action.choices), {c.dest: c.help or "" for c in action._choices_actions}
        return {}, {}

    commands, about = children(parser)
    out.append(table(["Command", ""], [[f"[`yantra {name}`](#yantra-{name})", about.get(name, "")] for name in commands]))
    for name, p in commands.items():
        out += [f"## yantra {name}\n", sentence(about.get(name, "")) + "\n"]
        below, meaning = children(p)
        for title, q, text in [(f"{name} {sub}", q, meaning.get(sub, "")) for sub, q in below.items()] or [(name, p, "")]:
            usage = re.sub(r"\s+", " ", q.format_usage().removeprefix("usage: ")).replace(" [-h] [--json] [--home HOME]", "").strip()
            out.append((f"**{title}**: {text}\n\n" if text else "") + code("text", usage))
            rows = []
            for a in q._actions:
                if a.help == argparse.SUPPRESS or a.dest in ("help", "json", "home") or isinstance(a, argparse._SubParsersAction):
                    continue
                rows.append([f"`{', '.join(a.option_strings) or a.metavar or a.dest}`", (a.help or "").replace("%%", "%"), ", ".join(map(str, a.choices)) if a.choices else ""])
            if any(row[1] or row[2] for row in rows):
                out.append(table(["Argument", "Meaning", "Choices"], rows))
    return "\n".join(out)


# --- SDKs ---

class Bare(str):
    """Annotations are strings here, and a signature shows strings in quotes."""

    __slots__ = ()

    def __repr__(self) -> str:
        return str(self)


def signature(f: Any) -> str:
    s = inspect.signature(f)
    plain = [p.replace(annotation=Bare(p.annotation)) if isinstance(p.annotation, str) else p for p in s.parameters.values()]
    return str(s.replace(parameters=plain, return_annotation=Bare(s.return_annotation) if isinstance(s.return_annotation, str) else s.return_annotation)).replace("'", '"')


def words(text: str | None) -> str:
    """A docstring as Markdown."""
    return re.sub(r":(?:func|class|meth):`(\w+)`", r"`\1`", inspect.cleandoc(text or "")).replace("``", "`")


def described(name: str, thing: Any, level: int = 2) -> list[str]:
    out = [f"{'#' * level} {name}\n"]
    if inspect.isclass(thing):
        if thing.__doc__ and not thing.__doc__.startswith(f"{thing.__name__}("):
            out.append(words(thing.__doc__) + "\n")
        rows = []
        for key, member in sorted(vars(thing).items(), key=lambda kv: (kv[0] != "__init__", list(vars(thing)).index(kv[0]))):
            raw = member.__func__ if isinstance(member, classmethod | staticmethod) else member
            if key == "__init__" and "__init__" in vars(thing) and not hasattr(thing, "__dataclass_fields__"):
                rows.append([f"`{thing.__name__}{re.sub(r'^\(self(, )?', '(', signature(raw)).split(' ->')[0]}`", words(raw.__doc__)])
            elif key.startswith("_"):
                continue
            elif inspect.isfunction(raw):
                rows.append([f"`{key}{re.sub(r'^\((self|cls)(, )?', '(', signature(raw))}`", words(raw.__doc__)])
            elif isinstance(member, property):
                rows.append([f"`{key}`", words(member.__doc__)])
        remarks = dict(re.findall(r"(?m)^    (\w+): [^#\n]*#\s*(.+)$", inspect.getsource(thing))) if hasattr(thing, "__dataclass_fields__") else {}
        for key, f in getattr(thing, "__dataclass_fields__", {}).items():
            if not key.startswith("_"):
                rows.append([f"`{key}: {f.type}`", sentence(remarks.get(key, ""))])
        if rows:
            out.append(table(["", ""], rows))
    else:
        out += [code("python", f"{name}{signature(thing)}"), words(thing.__doc__) + "\n"]
    return out


def python_sdk() -> str:
    import yantrastack as y
    from yantrastack import client, driver, errors

    out = [NOTE, "# Python SDK\n", "`pip install -e .` in a copy of the project, or the Python of an installed release. It needs nothing but Python 3.12 to talk to the runtime on the same computer.\n",
           code("python", (ROOT / "examples/console/pick_and_place.py").read_text()), "More examples: [examples/console](../../examples/console/), [examples/apps](../../examples/apps/).\n"]
    for name in ("Robot", "Task", "Plan", "Result", "App", "Runtime", "Quantity"):
        out += described(name, getattr(y, name))
        if name == "Robot":
            tasks = type("Tasks", (), dict(vars(sys.modules[y.Robot.__module__].Tasks)))
            tasks.__doc__ = sys.modules[y.Robot.__module__].Tasks.__doc__
            out += described("Robot.tasks", tasks)
        if name == "Runtime" and hasattr(client, "Subscription"):
            out += described("Subscription", client.Subscription)
    out += ["## Units\n", "`metres(value, frame=\"\")`, `millimetres(value, frame=\"\")`, `radians(value)` and `degrees(value)` make a `Quantity`. Nothing converts on its own; `quantity.to(\"m\")` does it where you can see it.\n"]
    out += ["## Errors\n", "Every error has `code`, `message` and `details`. Match on the class or the code, never on the text.\n",
            table(["Class", "Meaning"], [[f"`{name}`", words(getattr(errors, name).__doc__)] for name in ("YantraError", "ConnectionFailed", "PermissionDenied", "InvalidArguments", "DeviceUnavailable", "ResourceBusy", "SafetyRefused", "TaskRefused")]),
            "Which class a code belongs to:\n", table(["Class", "Codes"], [[f"`{kind}`", ", ".join(f"`{c}`" for c in sorted(codes))] for kind, codes in sorted(_by_class(errors._CLASSES).items())])]
    out += ["## Writing drivers\n", "`yantrastack.driver`, described with an example in [driver development](../driver-development.md).\n"]
    for name in ("Driver", "Execution"):
        out += described(name, getattr(driver, name), 3)
    for name in ("capability", "value", "refuse", "serve"):
        out += described(name, getattr(driver, name), 3)
    return "\n".join(out)


def _by_class(classes: dict[str, type]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for name, kind in classes.items():
        out.setdefault(kind.__name__, []).append(name)
    return out


def cpp_sdk() -> str:
    text = (ROOT / "sdk/cpp/include/yantra/yantra.hpp").read_text()
    head, *parts = re.split(r"(?m)^// --- (.+?) ---$", text)
    parts[1::2] = [re.sub(r"(?ms)\n* private:\n.*?(?=^\};)", "\n", body) for body in parts[1::2]]
    out = [NOTE, "# C++ SDK\n", "C++20, one header and one library, for programs on the same computer as the runtime. How to build and link it is in [sdk/cpp](../../sdk/cpp/README.md); examples are in [sdk/cpp/examples](../../sdk/cpp/examples/).\n",
           code("cpp", "\n".join(line.removeprefix("//").removeprefix(" ") for line in head.splitlines() if line.startswith("//   ")))]
    for title, body in zip(parts[::2], parts[1::2], strict=True):
        name, _, rest = title.partition(". ")
        out += [f"## {name.rstrip('.')}\n", *([rest + "\n"] if rest else []), code("cpp", re.sub(r"\n}  // namespace yantra\s*$", "", body.rstrip()))]
    return "\n".join(out)


def typescript_sdk() -> str:
    out = [NOTE, "# TypeScript SDK\n", "For browsers and Node 22 and newer. It talks to the API, so it also works from another computer. Set up and examples: [sdk/typescript](../../sdk/typescript/README.md).\n"]
    for name, title in (("client", "Client"), ("robot", "Robots and tasks"), ("stream", "Live data"), ("units", "Units"), ("errors", "Errors")):
        source = (ROOT / f"sdk/typescript/src/{name}.ts").read_text()
        out += [f"## {title}\n", code("ts", declarations(source))]
    return "\n".join(out)


def declarations(source: str) -> str:
    """What a TypeScript file exports, without the bodies of its functions. Enough for this SDK, whose code is regular."""
    out, lines, i, inside = [], source.splitlines(), 0, False
    comment: list[str] = []
    while i < len(lines):
        line = lines[i]
        bare = line.strip()
        if bare.startswith("/**"):
            comment = [line]
            while "*/" not in lines[i]:
                i += 1
                comment.append(lines[i])
        elif re.match(r"export (abstract )?class |export interface .*\{$", line):
            out += ["", *comment, line]
            comment, inside = [], True
        elif inside and line == "}":
            out.append(line)
            inside = False
        elif not inside and line.startswith("export ") and not re.match(r"export (\*|\{)", line):
            whole = line
            while whole.count("(") > whole.count(")"):
                i += 1
                whole += " " + lines[i].strip()
            while line.startswith("export type") and not whole.endswith(";"):
                i += 1
                whole += "\n" + lines[i]
            if match := re.match(r"export const (\w+) = (.*\)) => ", whole):
                shown = f"export const {match.group(1)}: {match.group(2)} => Quantity<T>;"
            else:
                shown = whole if whole.startswith(("export type", "export interface")) else re.sub(r"\s*(=>|\{|=)(?![^(]*\)).*$", ";", whole)
            out += ["", *comment, shown]
            comment = []
            while line.rstrip().endswith("{") and i + 1 < len(lines) and lines[i] != "}":
                i += 1
        elif inside and re.match(r"  (?!private |#|protected |\s|\}|//)\S", line):
            whole = line
            while whole.count("(") > whole.count(")"):
                i += 1
                whole += " " + lines[i].strip()
            if match := re.match(r"  (?:constructor|(?:(?:static|async|readonly|get|set|override)\s+)*\*?[\w\[\].]+(?:<.*?>)?)\s*[(:?=]", whole):
                shown = whole
                if "(" in match.group() or re.search(r"\)\s*(:.*)?\{", whole):
                    depth = end = 0
                    for end, c in enumerate(whole):  # the end of the parameters  # noqa: B007
                        depth += (c == "(") - (c == ")")
                        if c == ")" and depth == 0:
                            break
                    rest = whole[end + 1:]
                    result = re.match(r":\s*(.*?)\s*\{(?:[^{}]*\}?\s*)?$", rest) or re.match(r":\s*(.*?)\s*\{", rest)
                    shown = whole[:end + 1] + (f": {result.group(1)}" if result else "") + ";"
                out += [*comment, shown]
            comment = []
        elif bare and not bare.startswith("//"):
            comment = []
        i += 1
    return "\n".join(out)


# --- The API ---

def rest() -> str:
    document = json.loads((ROOT / "packages/protocols/openapi.json").read_text())

    def kind(s: Json) -> str:
        if "$ref" in s:
            name = s["$ref"].split("/")[-1]
            return f"[{name}](#{name.lower()})"
        if "anyOf" in s:
            return " or ".join(dict.fromkeys(kind(x) for x in s["anyOf"]))
        if "enum" in s:
            return "one of " + ", ".join(f"`{x}`" for x in s["enum"])
        if s.get("type") == "array":
            return f"list of {kind(s.get('items', {}))}"
        if s.get("type") == "object" and isinstance(s.get("additionalProperties"), dict):
            return f"object of {kind(s['additionalProperties'])}"
        return s.get("format") or s.get("type") or ("`" + json.dumps(s["const"]) + "`" if "const" in s else "anything")

    out = [NOTE, "# REST API\n", textwrap.dedent("""\
        The service (`yantra studio`, or `yantra-api.service` on an installed computer) offers this under `/api/v1`. The same description for tools is in [openapi.json](../../packages/protocols/openapi.json), and a running service gives it at `/api/v1/openapi.json`. Live data comes over the WebSocket `/api/v1/stream`, see [TypeScript SDK](typescript.md); gRPC for robots is described in [robot.proto](../../packages/protocols/yantra/v1/robot.proto).

        Sign in with an API token: `Authorization: Bearer yantra_t_…`. Create one with `yantra users token LABEL --role viewer`, or in Studio under Settings. An error has the form `{"error": {"code", "message", "details"}}`: 400 and 422 the request is wrong, 401 not signed in, 403 not allowed, 404 does not exist, 409 not possible right now, 413 too large, 429 too many requests, 503 the runtime or the database does not answer.

        Times that are integers count milliseconds since 1970. A value with a unit is an object, see [interfaces](interfaces.md).
        """)]
    groups: dict[str, list[tuple[str, str, Json]]] = {}
    for path, methods in document["paths"].items():
        for method, o in methods.items():
            groups.setdefault((o.get("tags") or ["other"])[0], []).append((method.upper(), path, o))
    for group, operations in sorted(groups.items()):
        out.append(f"## {'AI' if group == 'ai' else group.capitalize()}\n")
        rows = []
        for method, path, o in operations:
            given = [f"`{p['name']}`" + ("" if p.get("required") else "?") for p in o.get("parameters", []) if p["in"] == "query"]
            body = next(iter(o.get("requestBody", {}).get("content", {}).values()), {}).get("schema")
            answer = next((next(iter(a.get("content", {}).values()), {}).get("schema") for c, a in o["responses"].items() if c.startswith("2")), None)
            about = (o.get("description") or o.get("summary") or "").split("\n\n")[0]
            rows.append([f"`{method} {path}`", about, "<br>".join(([kind(body)] if body else []) + ([", ".join(given)] if given else [])) or "–", kind(answer) if answer else "–"])
        out.append(table(["Request", "What it does", "Body, or parameters (? may be left out)", "Answer"], rows))
    out.append("## Objects\n")
    for name, s in sorted(document["components"]["schemas"].items()):
        if name in ("HTTPValidationError", "ValidationError"):
            continue
        out.append(f"### {name}\n")
        if s.get("description"):
            out.append(s["description"].split("\n\n")[0] + "\n")
        if "properties" in s:
            required = s.get("required", [])
            out.append(table(["Field", "Type", ""], [[f"`{f}`" + ("" if f in required else "?"), kind(v), v.get("description", "")] for f, v in s["properties"].items()]))
        else:
            out.append(kind(s) + "\n")
    return "\n".join(out)


def pages() -> dict[str, str]:
    with runtime() as r:
        out = {"interfaces.md": interfaces(r), "runtime.md": protocol(r), "settings.md": settings(r)}
    out |= {"command-line.md": command_line(), "python.md": python_sdk(), "cpp.md": cpp_sdk(), "typescript.md": typescript_sdk(), "rest.md": rest()}
    return {name: re.sub(r"\n{3,}", "\n\n", text).rstrip() + "\n" for name, text in out.items()}


def main() -> None:
    check = "--check" in sys.argv[1:]
    stale = []
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in pages().items():
        path = OUT / name
        if not path.exists() or path.read_text() != text:
            stale.append(name)
            if not check:
                path.write_text(text)
    if check and stale:
        raise SystemExit(f"Out of date in docs/reference: {', '.join(stale)}. Run: scripts/docs.py")
    print("docs/reference is up to date." if check or not stale else f"Wrote {', '.join(stale)}")


if __name__ == "__main__":
    main()
