"""Creating the home folder, and starting, stopping and checking the background services."""

from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import psutil

from .. import __version__, machine, packaging, paths
from ..client import Runtime, home_dir
from ..errors import ConnectionFailed, YantraError
from ..paths import find_binary, is_checkout, root

PORT = 8787  # of the local API and Studio
VIRTUAL_DEVICES: list[dict[str, Any]] = [
    {"device": "uno-1", "driver": "virtual-uno", "config": {}},
    {"device": "pi-1", "driver": "virtual-pi", "config": {}},
    {"device": "sim-arm-01", "driver": "sim-arm", "config": {"model": "six-axis"}},
    {"device": "sim-scara-01", "driver": "sim-arm", "config": {"model": "scara"}},
    {"device": "sim-gantry-01", "driver": "sim-arm", "config": {"model": "gantry"}},
    {"device": "sim-rover-01", "driver": "sim-mobile", "config": {}},
    {"device": "sim-quadruped-01", "driver": "sim-mobile", "config": {"model": "quadruped"}},
    {"device": "sim-humanoid-01", "driver": "sim-humanoid", "config": {}},
]


def is_running(home: Path | None = None) -> bool:
    with socket.socket(socket.AF_UNIX) as s:
        try:
            return s.connect_ex(str((home or home_dir()) / "run" / "yantrad.sock")) == 0
        except OSError:  # the path is too long, or not a socket
            return False


def init(home: Path, *, virtual: bool = True) -> dict[str, Any]:
    """Create the home folder. Existing files are kept."""
    created = []
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    home.chmod(0o700)
    config = home / "config.json"
    if not config.exists():
        config.write_text(json.dumps({"schema": "yantra.config/v1", "runtime.python": paths.python()}, indent=2) + "\n")
        created.append("config.json")
    if not (packaging.keys_dir(home) / "developer.pem").exists():
        packaging.create_key("developer", home)
        created.append("keys/developer.pem")
    if virtual and not (home / "journal.db").exists():
        (home / "provision.json").write_text(json.dumps({"schema": "yantra.provision/v1", "devices": [{**d, "auto_connect": False} for d in VIRTUAL_DEVICES]}, indent=2) + "\n")
        created.append("provision.json")
    return {"home": str(home), "created": created}


def provision(home: Path, runtime: Runtime) -> list[str]:
    """Apply provision.json once: devices to register and settings to change."""
    path = home / "provision.json"
    if not path.exists():
        return []
    plan = json.loads(path.read_text())
    known = {d["id"] for d in runtime.call("devices.list")}
    drivers = {d["name"] for d in runtime.call("drivers.list") if d["compatible"]}
    added = []
    for key, value in plan.get("settings", {}).items():
        if key.startswith("safety."):
            raise YantraError("INVALID_REQUEST", "Provisioning cannot change safety settings. A person has to do that.")
        runtime.call("config.set", key=key, value=value)
    for d in plan.get("devices", []):
        if d["device"] not in known and d["driver"] in drivers:
            runtime.call("devices.add", **d)
            added.append(d["device"])
    path.rename(path.with_suffix(".done.json"))
    return added


def driver_folders(home: Path) -> list[Path]:
    return [root() / "drivers", home / "drivers"]


def start(home: Path, *, foreground: bool = False) -> dict[str, Any]:
    if is_running(home):
        with Runtime() as r:  # started by something else, such as the entry point of a container
            return {**r.call("system.status"), "already_running": True, "added": provision(home, r)}
    if machine.managed() and not foreground:
        return _with_systemd()
    init(home)
    argv = [str(find_binary("yantrad")), "--home", str(home)]
    for folder in driver_folders(home):
        argv += ["--drivers", str(folder)]
    if foreground:
        os.execv(argv[0], [*argv, "--foreground"])  # noqa: S606
    (home / "logs").mkdir(exist_ok=True, mode=0o700)
    with (home / "logs" / "yantrad.stderr").open("w") as log:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    deadline = time.monotonic() + 15
    while not is_running(home):
        if process.poll() is not None or time.monotonic() > deadline:
            why = (home / "logs" / "yantrad.stderr").read_text().strip()
            if why.startswith("{"):
                why = json.loads(why.splitlines()[-1])["message"]
            raise YantraError("START_FAILED", f"The runtime did not start. {why or 'See ' + str(home / 'logs/yantrad.log')}")
        time.sleep(0.03)
    if (home / "fleet.json").exists():  # the service reports to the hub
        serve(home)
    with Runtime() as r:
        return {**r.call("system.status"), "already_running": False, "added": provision(home, r)}


def _with_systemd() -> dict[str, Any]:
    if machine.recovering():
        raise YantraError("START_FAILED", "This computer is in recovery mode. Restart it to leave.")
    done = subprocess.run(["systemctl", "start", "yantrad.service"], capture_output=True, text=True, timeout=90)
    if done.returncode:
        raise YantraError("START_FAILED", f"The runtime did not start. {done.stderr.strip()[-300:]} See: journalctl -u yantrad")
    with Runtime() as r:
        return {**r.call("system.status"), "already_running": False, "added": []}


def _ours(home: Path, name: str, marker: str) -> psutil.Process | None:
    """The background process recorded in run/<name>.pid, if it is still the same program."""
    path = home / "run" / f"{name}.pid"
    try:
        process = psutil.Process(int(path.read_text()))
        return process if any(marker in part for part in process.cmdline()) else None
    except (OSError, ValueError, psutil.Error):
        return None


def _ended(pid: int) -> bool:
    """A process that has exited but was not collected by its parent is over, too."""
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def stop(home: Path, *, api: bool = True) -> bool:
    if machine.managed():  # Studio belongs to the system and goes on
        if running := is_running(home):
            done = subprocess.run(["systemctl", "stop", "yantrad.service"], capture_output=True, text=True, timeout=60)
            if done.returncode:
                raise YantraError("STOP_FAILED", f"The runtime was not stopped. {done.stderr.strip()[-300:]}")
        return running
    if api and (studio := _ours(home, "api", "yantra_api")):
        studio.send_signal(signal.SIGTERM)
        psutil.wait_procs([studio], timeout=5)
    if not is_running(home):
        return False
    with Runtime() as r:
        pid = r.call("system.status")["pid"]
        try:
            r.call("system.stop")
        except ConnectionFailed:
            pass
    deadline = time.monotonic() + 15
    while not _ended(pid) and time.monotonic() < deadline:
        time.sleep(0.03)
    return True


def _free_port(wanted: int | None) -> int:
    """The usual port may belong to another YantraStack on this computer, with a folder of its own."""
    for port in (wanted or PORT, 0):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return int(s.getsockname()[1])
            except OSError:
                if wanted:
                    raise YantraError("PORT_IN_USE", f"Another program uses port {port}. Choose another one, or none to get a free one.") from None
    raise AssertionError


def serve(home: Path, port: int | None = None) -> int:
    """Start the local API and Studio, unless they run already. Returns their port."""
    if process := _ours(home, "api", "yantra_api"):
        port = int((home / "run" / "api.port").read_text())
    else:
        port = _free_port(port)
        with (home / "logs" / "api.log").open("a") as log:
            process = subprocess.Popen([sys.executable, "-m", "yantra_api", "--port", str(port)], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env={**os.environ, "YANTRA_HOME": str(home)})
    deadline = time.monotonic() + 40
    while True:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return port
        if time.monotonic() > deadline or (isinstance(process, subprocess.Popen) and process.poll() is not None):
            tail = "\n".join((home / "logs" / "api.log").read_text().splitlines()[-5:])
            raise YantraError("START_FAILED", f"The API did not start.\n{tail}")
        time.sleep(0.05)


def address(home: Path) -> dict[str, Any] | None:
    """Where the running service can be reached, and its certificate if it has one."""
    if not _ours(home, "api", "yantra_api"):
        return None
    try:
        return dict(json.loads((home / "run" / "api.json").read_text()))
    except (OSError, ValueError):
        return None


def studio(home: Path, port: int | None = None) -> dict[str, Any]:
    """Start everything, and return a link that signs in once."""
    try:
        from yantra_api import access
    except ImportError as exc:
        raise YantraError("NOT_INSTALLED", f"The API and Studio need extra packages ({exc.name} is missing). Install them with: pip install 'yantrastack[api]'") from None
    if machine.managed():
        address = f"https://{platform.node()}.local/"
        return {"url": address, "sign_in": f"{address}#code={access.create_login_code(home)}", "port": 443}
    start(home)
    port = serve(home, port)
    return {"url": f"http://127.0.0.1:{port}/", "sign_in": f"http://127.0.0.1:{port}/#code={access.create_login_code(home)}", "port": port}


# --- Checks ---

def doctor(home: Path) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []

    def add(name: str, result: str, message: str) -> None:
        checks.append({"check": name, "result": result, "message": message})

    try:
        path = find_binary("yantrad")
        version = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout.split()[-1]
        add("yantrad", "ok" if version == __version__ else "warn", f"Version {version} at {path}" + ("" if version == __version__ else f", but the SDK is {__version__}"))
    except (YantraError, OSError, IndexError) as exc:
        add("yantrad", "fail", str(exc))
    if not home.exists():
        add("home", "warn", f"{home} does not exist yet. Create it with: yantra init")
    else:
        loose = home.stat().st_mode & 0o077
        add("home", "warn" if loose else "ok", f"{home} can be read by other users of this computer." if loose else str(home))
        free = shutil.disk_usage(home).free
        add("disk", "warn" if free < 2 << 30 else "ok", f"{free / 1e9:.1f} GB free")
    length = len(str(home / "run/yantrad.sock"))
    if length > 100:
        add("socket", "fail", f"The path of the home folder is too long for a Unix socket ({length} characters, the limit is 100).")
    add("memory", "ok" if psutil.virtual_memory().available > 5e8 else "warn", f"{psutil.virtual_memory().available / 1e9:.1f} GB available")
    for name, module, extra in (("simulator", "mujoco", "sim"), ("api", "fastapi", "api"), ("vision", "cv2", "ai")):
        try:
            __import__("importlib").metadata.version({"cv2": "opencv-python-headless"}.get(module, module))
            add(name, "ok", "Installed")
        except Exception:
            add(name, "warn", f"Not installed. Add it with: pip install 'yantrastack[{extra}]'")
    if is_running(home):
        with Runtime() as r:
            checks += r.call("system.doctor")
    else:
        add("runtime", "warn", "Not running. Start it with: yantra start")
    return checks


def report(home: Path, target: Path) -> Path:
    """Collect diagnostics into one ZIP file. Tokens, keys and passwords are left out."""
    facts: dict[str, Any] = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "version": __version__, "python": sys.version.split()[0],
        "system": {"os": platform.system(), "release": platform.release(), "machine": platform.machine(), "memory_bytes": psutil.virtual_memory().total},
        "source_checkout": is_checkout(), "doctor": doctor(home)}
    if is_running(home):
        with Runtime() as r:
            for name, method, params in (("status", "system.status", {}), ("devices", "devices.list", {}), ("drivers", "drivers.list", {}), ("apps", "apps.list", {}),
                                         ("tasks", "tasks.list", {"limit": 100}), ("events", "events.recent", {"limit": 500}), ("settings", "config.list", {})):
                facts[name] = r.call(method, **params)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.json", json.dumps(facts, indent=2))
        for pattern in ("logs/*.log", "logs/yantrad.stderr", "logs/apps/*.log", "crash/*.json"):
            for path in sorted(home.glob(pattern))[-20:]:
                z.writestr(path.relative_to(home).as_posix(), path.read_bytes()[-500_000:])
    # A folder that hands its files to a group is how the installed command line gives this to a person.
    target.chmod(0o640 if target.parent.stat().st_mode & stat.S_ISGID else 0o600)
    return target
