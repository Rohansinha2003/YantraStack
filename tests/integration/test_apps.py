"""Applications: packages, permissions, isolation, limits and rollback."""

import json
import os
import shutil
import socket
import textwrap
import zipfile
from pathlib import Path

import pytest
import yantrastack as y
from conftest import ROOT, Daemon, raises
from yantrastack import packaging
from yantrastack.cli import service

MANIFEST = "schema: yantra.app/v1\nname: {name}\nversion: {version}\ndescription: A test\npublisher: Tests\nruntime: python\nentrypoint: main.py\npermissions: [{permissions}]\nresources: {{memory_mb: {memory}}}\n"


@pytest.fixture
def make_app(tmp_path):
    def make(code, name="probe", version="1.0.0", permissions="devices.read", memory=128, extra=""):
        folder = tmp_path / f"{name}-{version}"
        folder.mkdir()
        (folder / "yantra.yaml").write_text(MANIFEST.format(name=name, version=version, permissions=permissions, memory=memory) + extra)
        (folder / "main.py").write_text(textwrap.dedent(code))
        return folder
    return make


def run(runtime, folder, device="", **args):
    m = packaging.read_manifest(folder)
    runtime.call("apps.install", name=m["name"], version=m["version"], path=str(folder), manifest=m)
    started = runtime.call("apps.start", app=m["name"], device=device, args=args)["run"]["id"]
    done = Daemon.until(lambda: next((r for r in runtime.call("apps.get", app=m["name"])["runs"] if r["id"] == started and r["finished_at"]), None), 30)
    return done["outcome"], runtime.call("apps.logs", app=m["name"]), done


@pytest.mark.parametrize(("app", "args"), [("battery-monitor", {"seconds": 1}), ("sensor-monitor", {"seconds": 1, "hz": 5}), ("robot-diagnostics", {}), ("camera-viewer", {"count": 1})])
def test_applications_expect_no_more_than_an_interface_promises(runtime, app, args):
    runtime.call("devices.add", device="least", driver="minimal")
    y.Robot.connect("least", runtime)
    outcome, log, _ = run(runtime, ROOT / "examples/apps" / app, "least", **args)
    assert outcome == "completed", log


@pytest.mark.parametrize(("driver", "config"), [("sim-mobile", {}), ("sim-mobile", {"model": "quadruped"}), ("sim-humanoid", {})], ids=["wheels", "four-legs", "two-legs"])
def test_the_same_application_runs_on_wheels_and_on_legs(runtime, driver, config):
    runtime.call("devices.add", device="robot", driver=driver, config={**config, "speed": 0})
    robot = y.Robot.connect("robot", runtime)
    outcome, log, _ = run(runtime, ROOT / "examples/apps/warehouse-navigation", "robot", route="station_a,dock")
    assert outcome == "completed" and any("Route finished" in line for line in log), log
    assert robot.read("base")["base"]["docked"]
    assert ("HumanoidRobot" in robot.interfaces, "Encoder" in robot.interfaces) == (driver == "sim-humanoid", not config and driver == "sim-mobile")


def test_an_application_cannot_leave_its_sandbox(daemon, runtime, make_app, tmp_path):
    secret = daemon.home / "app-data" / "other" / "secret.txt"
    secret.parent.mkdir(parents=True)
    secret.write_text("another application's data")
    private = [str(p) for p in Path.home().iterdir() if p.is_file() and os.access(p, os.R_OK)]
    outside = tmp_path / "escape"
    listening = socket.create_server(("127.0.0.1", 0))
    outcome, log, _ = run(runtime, make_app(f"""
        import json, os, socket, subprocess, pathlib
        home = pathlib.Path({str(daemon.home)!r})
        def any_of(paths):
            opened = 0
            for path in paths:
                try:
                    open(path).close()
                    opened += 1
                except OSError:
                    pass
            if not opened:
                raise OSError("none of them")
        def attempt(name, fn):
            try:
                fn()
                print(name, "ALLOWED")
            except Exception as e:
                print(name, "blocked")
        attempt("token", lambda: (home / "run/admin.token").read_text())
        attempt("journal", lambda: (home / "journal.db").read_bytes())
        attempt("config", lambda: (home / "config.json").write_text("{{}}"))
        attempt("other-app", lambda: (home / "app-data/other/secret.txt").read_text())
        attempt("user-files", lambda: any_of({private!r}))
        attempt("write-outside", lambda: open({str(outside)!r}, "w"))
        attempt("write-temporary", lambda: open("/tmp/yantra-escape", "w"))
        attempt("network", lambda: socket.create_connection(("127.0.0.1", {listening.getsockname()[1]}), 1))
        attempt("shell", lambda: subprocess.run(["/bin/sh", "-c", "true"], check=True))
        attempt("own-data", lambda: open(os.environ["YANTRA_DATA_DIR"] + "/mine", "w").write("x"))
        import yantrastack
        runtime = yantrastack.Runtime()
        attempt("read-devices", lambda: runtime.call("devices.list"))
        attempt("settings", lambda: runtime.call("config.set", key="safety.allow_physical_motion", value=True))
        attempt("impersonate", lambda: runtime.call("devices.list", _as={{"actor": "admin", "role": "admin"}}))
        attempt("audit", lambda: runtime.call("audit.list"))
        attempt("stop", lambda: runtime.call("system.stop"))
    """))
    assert outcome == "completed", log
    verdicts = dict(line[line.index("Z") + 4:].split() for line in log if line.split()[-1] in ("ALLOWED", "blocked"))
    allowed = {k for k, v in verdicts.items() if v == "ALLOWED"}
    assert len(verdicts) == 15 and allowed == {"own-data", "read-devices"}, verdicts
    assert private and not outside.exists() and not Path("/tmp/yantra-escape").exists()
    listening.close()


def test_an_application_only_commands_its_own_device_and_capability(runtime, armed, make_app):
    runtime.call("devices.add", device="rig-2", driver="test-rig")
    y.Robot.connect("rig-2", runtime)
    outcome, log, _ = run(runtime, make_app("""
        import yantrastack as y
        app = y.App()
        robot = app.robot()
        print("own", robot.tasks.create("io.read").run(simulation=False).state)
        for device, capability in (("rig-2", "io.read"), (robot.id, "arm.hold")):
            try:
                y.Robot.connect(device, app.runtime).tasks.create(capability).run(simulation=False)
                print(device, capability, "ALLOWED")
            except y.PermissionDenied as e:
                print(device, capability, e.code)
    """, permissions='devices.read, tasks.read, "tasks.run:io.*"'), device=armed.id)
    text = "\n".join(log)
    assert outcome == "completed" and "own completed" in text and "rig-2 io.read PERMISSION_DENIED" in text and "arm.hold PERMISSION_DENIED" in text


def test_crashes_and_memory_limits_are_reported(daemon, runtime, make_app):
    outcome, _, done = run(runtime, make_app("raise RuntimeError('boom')", name="crasher"))
    assert outcome == "failed" and "boom" in "".join(done["details"]["errors"])
    report = json.loads(next((daemon.home / "crash").glob("*.json")).read_text())
    assert report["app"] == "crasher" and report["outcome"] == "failed"
    outcome, _, done = run(runtime, make_app("import time\nx = bytearray(200 << 20)\nfor i in range(0, len(x), 4096): x[i] = 1\ntime.sleep(60)", name="hog", memory=64))
    assert outcome == "memory_limit" and done["details"]["peak_memory_bytes"] > 64 << 20


def test_a_crashing_application_stops_what_it_started(runtime, armed, make_app):
    outcome, log, _ = run(runtime, make_app("""
        import yantrastack as y
        app = y.App()
        robot = app.robot()
        robot.tasks.move(target=y.metres([0.1, 0, 0.1], "world")).start(simulation=False)
        robot.tasks.move(target=y.metres([0.2, 0, 0.1], "world")).start(simulation=False)
        import os; os._exit(7)
    """, permissions='devices.read, tasks.read, "tasks.run:arm.*"'), device=armed.id)
    assert outcome == "failed", log
    Daemon.until(lambda: not runtime.call("tasks.list", active=True))
    assert {t["state"] for t in runtime.call("tasks.list")} == {"cancelled"}


def test_incompatible_devices_are_refused_before_anything_starts(runtime, rig, make_app):
    folder = make_app("print('hi')", extra="requires: {capabilities: [arm.pick_and_place, arm.move]}\n")
    m = packaging.read_manifest(folder)
    runtime.call("apps.install", name="probe", version="1.0.0", path=str(folder), manifest=m)
    with raises("DEVICE_REQUIRED"):
        runtime.call("apps.start", app="probe")
    with raises("INCOMPATIBLE_DEVICE"):
        runtime.call("apps.start", app="probe", device=rig.id)
    m["requires"] = {"interfaces": ["MobileBase"]}
    runtime.call("apps.install", name="probe", version="1.0.0", path=str(folder), manifest=m)
    with raises("INCOMPATIBLE_DEVICE"):
        runtime.call("apps.start", app="probe", device=rig.id)
    m |= {"requires": {}, "permissions": ["devices.arm"]}
    with raises("PERMISSION_NOT_GRANTABLE"):
        runtime.call("apps.install", name="probe", version="1.0.0", path=str(folder), manifest=m)
    assert runtime.call("apps.get", app="probe")["runs"] == []


def test_arguments_are_checked_and_defaults_come_from_the_manifest(runtime, make_app):
    folder = make_app("import json, yantrastack as y; print(json.dumps(y.App().args))",
                      extra="args:\n  place: {type: string, default: shelf_2, enum: [shelf_1, shelf_2]}\n  count: {type: integer, default: 3}\n  note: {type: string}\n")
    outcome, log, _ = run(runtime, folder, count=5)
    assert outcome == "completed" and json.loads(log[-1].split("   ", 1)[1]) == {"count": 5, "place": "shelf_2"}, log
    for args, code in (({"plaec": "shelf_1"}, "UNKNOWN_PARAM"), ({"count": "5"}, "TYPE_MISMATCH"), ({"count": 5.5}, "TYPE_MISMATCH"), ({"place": "shelf_9"}, "NOT_ALLOWED")):
        with raises(code):
            runtime.call("apps.start", app="probe", args=args)
    assert len(runtime.call("apps.get", app="probe")["runs"]) == 1


# --- Packages ---

def test_signed_packages_install_upgrade_and_roll_back(daemon, runtime, make_app, tmp_path):
    service.init(daemon.home)
    key = packaging.load_key("developer", daemon.home)
    for version in ("1.0.0", "1.1.0"):
        package = packaging.build(make_app(f"print('version {version}')", version=version), tmp_path / f"{version}.yapp", key)
        assert packaging.install(package, runtime, daemon.home)["version"] == version
    assert packaging.versions("probe", daemon.home) == ["1.0.0", "1.1.0"]
    assert packaging.rollback("probe", runtime, daemon.home)["version"] == "1.0.0"
    with raises("NO_OLDER_VERSION"):
        packaging.rollback("probe", runtime, daemon.home)
    packaging.uninstall("probe", runtime, daemon.home)
    assert runtime.call("apps.list") == [] and not (daemon.home / "apps/probe").exists()


def test_altered_and_untrusted_packages_are_refused(daemon, runtime, make_app, tmp_path):
    service.init(daemon.home)
    folder = make_app("print('hi')")
    good = packaging.build(folder, tmp_path / "good.yapp", packaging.load_key("developer", daemon.home))

    def tampered(name, change):
        path = tmp_path / name
        with zipfile.ZipFile(good) as source, zipfile.ZipFile(path, "w") as target:
            files = {i.filename: source.read(i) for i in source.infolist()}
            change(files)
            for n, data in files.items():
                target.writestr(n, data)
        return path

    def relist(files):
        listing = json.loads(files["MANIFEST.json"])
        listing["files"]["main.py"] = "0" * 64
        files["MANIFEST.json"] = json.dumps(listing).encode()

    for package, code in [
        (tampered("changed", lambda f: f.update({"main.py": b"import os"})), "DAMAGED_PACKAGE"), (tampered("added", lambda f: f.update({"extra.py": b""})), "DAMAGED_PACKAGE"),
        (tampered("escape", lambda f: f.update({"../evil.py": b""})), "DAMAGED_PACKAGE"), (tampered("relisted", relist), "BAD_SIGNATURE"),
        (tampered("stripped", lambda f: f.pop("SIGNATURE.json")), "UNSIGNED_PACKAGE")]:
        with raises(code):
            packaging.install(package, runtime, daemon.home)
    packaging.create_key("stranger", tmp_path / "elsewhere")
    foreign = packaging.build(folder, tmp_path / "foreign.yapp", packaging.load_key("stranger", tmp_path / "elsewhere"))
    with raises("UNTRUSTED_PUBLISHER"):
        packaging.install(foreign, runtime, daemon.home)
    (tmp_path / "junk.yapp").write_bytes(b"not a zip")
    with raises("DAMAGED_PACKAGE"):
        packaging.install(tmp_path / "junk.yapp", runtime, daemon.home)
    assert runtime.call("apps.list") == [] and packaging.versions("probe", daemon.home) == []


def test_dependencies_and_manifests_are_checked(daemon, runtime, make_app, tmp_path):
    for extra, code in [("dependencies: [surely-not-installed]\n", "MISSING_DEPENDENCY"), ("dependencies: [pyyaml>=999]\n", "MISSING_DEPENDENCY"), ("min_runtime: 99.0.0\n", "RUNTIME_TOO_OLD")]:
        folder = make_app("", name="needy", version=f"1.0.{len(extra)}", extra=extra)
        with raises(code):
            packaging.install(packaging.build(folder, tmp_path / "needy.yapp"), runtime, daemon.home, allow_unsigned=True)
    for text, expected in [("name: x\n", "missing"), (MANIFEST.format(name="Bad Name", version="1.0.0", permissions="", memory=64), "name is not valid"), (MANIFEST.format(name="ok-name", version="1.0.0", permissions="system.admin", memory=64), "permissions[0]")]:
        folder = tmp_path / "broken"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        (folder / "main.py").write_text("")
        (folder / "yantra.yaml").write_text(text)
        with pytest.raises(packaging.PackageError, match=r"yantra\.yaml") as caught:
            packaging.read_manifest(folder)
        assert expected in str(caught.value.details)


def test_every_example_application_is_valid():
    for folder in sorted((ROOT / "examples/apps").iterdir()):
        packaging.check_dependencies(packaging.read_manifest(folder))
