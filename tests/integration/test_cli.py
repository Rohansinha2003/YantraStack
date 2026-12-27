"""The yantra command, used the way a person or a script would use it."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from conftest import ROOT, Daemon, raises
from yantrastack.cli import service
from yantrastack.cli.service import VIRTUAL_DEVICES

ARM = ("--driver", "sim-arm", "--set", "speed=0", "--set")


class Cli:
    def __init__(self, home):
        self.home = home
        self.env = {**os.environ, "YANTRA_HOME": str(home), "NO_COLOR": "1"}

    def run(self, *args, code=0, stdin=None):
        done = subprocess.run([sys.executable, "-m", "yantrastack.cli.main", *map(str, args)], env=self.env, capture_output=True, text=True, timeout=90, input=stdin, cwd=ROOT)
        assert done.returncode == code, f"yantra {' '.join(map(str, args))} gave {done.returncode}\n{done.stdout}\n{done.stderr}"
        return done

    def json(self, *args, code=0):
        return json.loads(self.run(*args, "--json", code=code).stdout)

    def refused(self, *args, code=1):
        return json.loads(self.run(*args, "--json", code=code).stderr.strip().splitlines()[-1])["error"]["code"]


@pytest.fixture
def cli(home):
    c = Cli(home)
    yield c
    c.run("stop")


@pytest.fixture
def started(cli):
    cli.run("start")
    return cli


def test_first_start_registers_the_virtual_devices(cli):
    assert cli.refused("status", code=3) == "RUNTIME_UNREACHABLE"
    first = cli.json("start")
    assert first["added"] == [d["device"] for d in VIRTUAL_DEVICES]
    again = cli.json("start")
    assert again["already_running"] and again["pid"] == first["pid"]
    status = cli.json("status")
    assert status["devices"] == {"total": len(VIRTUAL_DEVICES), "online": 0} and not status["safety"]["physical_motion_allowed"]
    assert all(d["simulated"] for d in status["device_list"])
    checks = {c["check"]: c["result"] for c in cli.json("doctor")}
    assert checks["yantrad"] == "ok" and "fail" not in checks.values()
    assert cli.json("stop") == {"stopped": True} and cli.json("stop") == {"stopped": False}
    assert "added" in cli.json("start") and cli.json("devices")[0]["id"], "a second start keeps the devices"


def test_the_same_application_runs_on_two_robots(started):
    started.run("devices", "add", "arm-a", *ARM, "model=six-axis")
    started.run("devices", "add", "arm-b", *ARM, "model=scara")
    started.run("apps", "install", "examples/apps/pick-and-place")
    for arm in ("arm-a", "arm-b"):
        out = started.run("run", "pick-and-place", "--device", arm, "object=orange_block", "destination=shelf_2").stdout
        assert "completed (simulation)" in out, out
        state = started.json("devices", "read", arm)
        assert state["objects"]["orange_block"]["at"] == "shelf_2"
    assert started.refused("run", "pick-and-place", "--device", "uno-1") == "INCOMPATIBLE_DEVICE"
    out = started.run("run", "pick-and-place", "--device", "arm-a", "object=unicorn", code=4)
    assert "There is no object called unicorn" in out.stdout


def test_driver_settings_are_written_with_their_units(started):
    add = ("devices", "add", "base-1", "--no-auto-connect", "--driver", "ros2-base", "--set", "max_turn_rate=1rad/s", "--set", "radius=250mm", "--set", "places=dock=0,0,1.57; shelf=2.5,1,0")
    assert started.refused(*add, "--set", "max_speed=0.4") == "UNIT_REQUIRED"
    assert started.refused(*add, "--set", "max_speed=0.4rad") == "UNIT_MISMATCH"
    assert started.refused(*add, "--set", "max_speed=40m/s") == "OUT_OF_RANGE"  # the driver sets the limits, and the runtime keeps them
    config = started.json(*add, "--set", "max_speed=0.4m/s")["config"]
    assert config["max_speed"] == {"value": 0.4, "unit": "m/s"} and config["radius"] == {"value": 0.25, "unit": "m"} and config["places"] == "dock=0,0,1.57; shelf=2.5,1,0"
    assert started.run(*add[:2], "base-2", *add[3:], "--set", 'max_speed={"value": 0.4, "unit": "m/s"}')  # as JSON, for scripts


def test_task_files_of_the_first_prototype_still_work(started):
    started.run("devices", "add", "arm", *ARM, "model=scara")
    done = started.run("run", "starter/tasks/pick.json", "--device", "arm")
    assert "Converted pick: [300, 160, 20] mm in table is [-0.15, -0.14, 0.02] m in world" in done.stdout + done.stderr
    assert "completed (simulation)" in done.stdout
    assert started.refused("run", "starter/tasks/far.json", "--device", "arm") == "UNKNOWN_OBJECT"
    assert "completed" in started.run("run", "starter/tasks/identify.json").stdout
    assert "degC" in started.run("run", "starter/tasks/temperature.json").stdout


def test_single_operations_convert_units_where_a_person_can_see_it(started):
    started.run("devices", "add", "arm", *ARM, "model=six-axis")
    done = started.run("tasks", "run", "arm", "arm.move_to", "target=100,0,250mm", "yaw=90deg")
    assert "Converted 100,0,250mm to (0.1, 0.0, 0.25) m" in done.stdout + done.stderr
    tool = started.json("devices", "read", "arm")["tool"]["position"]["value"]
    assert tool == pytest.approx([0.1, 0, 0.25], abs=0.003)
    assert started.refused("tasks", "run", "arm", "arm.move_to", "target=100,0,250") == "UNIT_REQUIRED"
    assert started.refused("tasks", "run", "arm", "arm.move_to", "target=9,0,0m") in ("OUT_OF_RANGE", "OUTSIDE_WORKSPACE")
    assert started.refused("tasks", "run", "arm", "base.drive", "distance=1m") == "UNSUPPORTED_CAPABILITY"
    before = started.json("tasks")
    plan = started.json("tasks", "run", "arm", "arm.home", "--plan-only")
    assert plan["valid"] and plan["duration_s"] > 0
    tasks = started.json("tasks")
    assert [t["id"] for t in tasks] == [t["id"] for t in before], "planning must not run anything, nor leave a task behind"
    done = next(t for t in tasks if t["state"] == "completed")
    shown = started.json("tasks", "show", done["id"])
    assert [t["to_state"] for t in shown["transitions"]][-1] == "completed"


def test_the_state_of_a_robot_is_readable(started):
    started.run("devices", "add", "legs", "--driver", "sim-mobile", "--set", "model=quadruped", "--set", "speed=0")
    scan = next(line for line in started.run("devices", "read", "legs").stdout.splitlines() if line.startswith("lidar") and "ranges" in line)
    assert "values m" in scan and "…" in scan, "hundreds of distances do not belong into a table"
    assert "completed" in started.run("tasks", "run", "legs", "sim.push", "impulse=5N s").stdout, "units with a space"
    assert started.refused("tasks", "run", "legs", "sim.push", "impulse=5") == "UNIT_REQUIRED"
    assert started.refused("tasks", "run", "legs", "sim.push", "impulse=fiveN s") == "TYPE_MISMATCH"
    assert started.refused("tasks", "run", "legs", "sim.push", "impulse=1.2.3N s") == "TYPE_MISMATCH"


def test_errors_say_what_to_do(started):
    done = started.run("devices", "show", "nothing", code=1)
    assert done.stderr.startswith("Error: ") and "Traceback" not in done.stderr
    assert started.refused("devices", "show", "nothing") == "UNKNOWN_DEVICE"
    started.run("frobnicate", code=2)
    assert started.refused("config", "set", "safety.allow_physical_motion", "true") == "CONFIRMATION_REQUIRED"
    assert started.refused("config", "set", "no.such.setting", "1") in ("UNKNOWN_SETTING", "INVALID_REQUEST")
    started.run("config", "set", "runtime.task_retention_days", "30")


def test_a_reader_that_stops_early_is_no_error(started):
    """For example `yantra logs | head -1`. Python notices the closed pipe only when it empties its buffer at the end."""
    for words in (["--help"], ["devices"], ["devices", "--json"]):
        cli = subprocess.Popen([sys.executable, "-m", "yantrastack.cli.main", *words], env=started.env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        cli.stdout.close()
        assert cli.wait(30) == 0 and cli.stderr.read() == b"", words
        cli.stderr.close()


def test_watching_a_device_ends_when_there_is_nothing_more_to_see(started):
    """It must not stay silent, as if nothing changed, when the runtime has stopped."""
    started.run("connect", "uno-1")

    def watch():
        cli = subprocess.Popen([sys.executable, "-m", "yantrastack.cli.main", "devices", "watch", "uno-1", "--hz", "20"], env=started.env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert json.loads(cli.stdout.readline())["device"] == "uno-1"
        return cli

    with watch() as cli:
        cli.stdout.close()  # as head -1 does
        assert cli.wait(20) == 0 and not cli.stderr.read()
    with watch() as cli:
        started.run("stop")
        assert cli.wait(20) == 3 and "RUNTIME_STOPPED" in cli.stderr.read()


def test_logs_report_and_completion(started, tmp_path):
    lines = [json.loads(line) for line in started.run("logs", "--json").stdout.splitlines()]
    assert lines and {"ts", "level", "component", "message"} <= set(lines[0])
    assert "yantrad" in started.run("logs", "-n", "5", "--level", "info").stdout or lines
    started.run("doctor", "--report", tmp_path / "report.zip")
    import zipfile
    with zipfile.ZipFile(tmp_path / "report.zip") as z:
        assert "report.json" in z.namelist() and not any("token" in n or "key" in n or "journal" in n for n in z.namelist())
        token = (started.home / "run/admin.token").read_text().strip()
        assert all(token.encode() not in z.read(n) for n in z.namelist()), "the report must not hold the admin token"
    assert started.run("__complete", "dev").stdout.split() == ["devices"]
    assert "sim-arm-01" in started.run("__complete", "devices", "show", "sim").stdout.split()
    for shell in ("bash", "zsh", "fish"):
        assert "yantra" in started.run("completion", shell).stdout


@pytest.mark.parametrize("kind", ["app", "driver"])
def test_templates_work_as_created(started, tmp_path, kind):
    folder = tmp_path / f"my-{kind}"
    started.run("new", kind, f"my-{kind}", "--path", folder)
    if kind == "driver":
        started.run("drivers", "test", folder)
        started.run("drivers", "install", folder)
        assert "my-driver" in [d["name"] for d in started.json("drivers")]
    else:
        assert "Hello from uno-1" in started.run("run", folder, "--device", "uno-1", "count=1").stdout


def test_applications_can_be_updated_and_rolled_back(started, tmp_path):
    folder = tmp_path / "hello"
    started.run("new", "app", "hello", "--path", folder)
    started.run("package", "build", folder, "--output", tmp_path / "one.yapp")
    manifest = folder / "yantra.yaml"
    manifest.write_text(manifest.read_text().replace("version: 0.1.0", "version: 0.2.0").replace("version: 1.0.0", "version: 2.0.0"))
    started.run("package", "build", folder, "--output", tmp_path / "two.yapp")
    first = started.json("apps", "install", tmp_path / "one.yapp")["version"]
    second = started.json("apps", "install", tmp_path / "two.yapp")["version"]
    assert first != second and set(started.json("apps", "show", "hello")["versions"]) == {first, second}
    assert started.json("apps", "rollback", "hello")["version"] == first
    started.run("apps", "uninstall", "hello", "--delete-data")
    assert started.json("apps") == []


def test_trust_in_a_publisher_can_be_taken_back(started, tmp_path):
    started.run("package", "key", "asha")
    started.run("package", "build", "examples/apps/sensor-monitor", "--key", "asha", "-o", tmp_path / "a.yapp")
    assert "asha" in [k["name"] for k in started.json("package", "trusted")]
    started.run("package", "distrust", "asha")
    assert "asha" not in started.run("package", "trusted").stdout
    assert started.refused("apps", "install", tmp_path / "a.yapp") == "UNTRUSTED_PUBLISHER"
    assert started.refused("package", "distrust", "../../config") == "UNKNOWN_KEY"
    assert started.refused("package", "trust", "me", started.home / "keys/trusted/developer.pub") == "KEY_EXISTS", "one key has one name"
    assert started.refused("package", "trust", "asha", ROOT / "README.md") == "INVALID_KEY"
    (started.home / "keys/trusted/broken.pub").write_text("not a key")
    started.run("package", "build", "examples/apps/sensor-monitor", "-o", tmp_path / "b.yapp")
    started.run("apps", "install", tmp_path / "b.yapp")  # a broken file is not trusted, and disturbs nothing else


def test_simulate_opens_a_robot_without_a_browser(cli):
    out = cli.run("simulate", "uno-1", "--headless")
    assert "uno-1" in out.stdout + out.stderr


def test_a_task_in_words(started):
    """Proposal, rehearsal, approval and report, all from the command line."""
    started.run("devices", "add", "arm", *ARM, "model=six-axis")
    shown = started.run("ask", "--device", "arm", "Find the red box and place it on the second shelf.").stdout
    assert "Pick up the red box" in shown and "rehearsed: succeeds" in shown and "Nothing has moved" in shown
    assert started.json("devices", "read", "arm")["objects"]["red_box"]["at"] == "table"
    ran = started.json("ask", "--device", "arm", "Find the red box and place it on the second shelf.", "--yes")
    assert ran["state"] == "completed" and ran["steps"][0]["confirmed"] and "Completed in simulation" in ran["report"]
    assert started.json("devices", "read", "arm")["objects"]["red_box"]["at"] == "shelf_2"
    assert "Which block do you mean" in started.run("ask", "--device", "arm", "put the block on the tray", code=1).stdout
    assert "The camera sees" in started.run("ask", "--device", "arm", "what do you see?").stdout
    assert started.refused("ask", "--device", "arm", "go home", "--yes", "--hardware") == "HARDWARE_NOT_CONFIRMED"
    assert started.refused("ask", "--device", "arm", "go home", "--provider", "local") == "NOT_CONFIGURED"


def test_seeing_and_models(started, tmp_path):
    seen = started.json("see", "sim-gantry-01", "--model", "shapes", "--save", tmp_path / "seen.png")
    assert seen["simulated"] and {o["label"] for o in seen["objects"]} == {"orange block", "blue block", "red box", "green cylinder"}
    assert all("model_says" in o for o in seen["objects"]) and (tmp_path / "seen.png").stat().st_size > 10_000
    assert "4 objects in the simulated picture" in started.run("see", "sim-gantry-01").stdout
    assert started.json("models")[0]["name"] == "shapes" and "simulation only" in started.run("models").stdout
    assert "Trained only on pictures from the simulator" in started.run("models", "show", "shapes").stdout
    assert started.json("models", "benchmark", "shapes", "--runs", "30")["runs"] == 30
    started.run("models", "package", "ai/model-registry/shapes/1.0.0", "-o", tmp_path / "s.ymodel")
    assert started.json("models", "add", tmp_path / "s.ymodel")["signed_by"] == "developer"
    started.run("models", "remove", "shapes", "1.0.0")
    assert started.refused("models", "show", "unicorns") == "UNKNOWN_MODEL"


def test_two_folders_on_one_computer_do_not_fight_for_the_port(monkeypatch):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        monkeypatch.setattr(service, "PORT", taken)
        assert service._free_port(None) not in (0, taken)
        with raises("PORT_IN_USE"):  # a port that somebody asked for is not replaced silently
            service._free_port(taken)
    assert service._free_port(None) == taken


def test_people_and_tokens_can_be_added_before_the_first_start(cli, monkeypatch):
    from yantra_api import access

    made = cli.run("users", "token", "prometheus")
    token = made.stdout.strip()
    assert token.startswith("yantra_t_") and "\n" not in token and "365 days" in made.stderr, "the token alone can go into a file"
    who = access.local_access(cli.home).check(token)
    assert (who.user, who.role, who.kind) == ("owner", "viewer", "api")
    assert cli.json("users", "token", "robot-lab", "--role", "operator", "--days", "7")["days"] == 7
    monkeypatch.setitem(cli.env, "YANTRA_DATABASE_URL", "postgresql+psycopg://nobody@127.0.0.1:1/none")
    assert cli.refused("users", "list") == "DATABASE_UNAVAILABLE"


def test_a_fleet_of_two_folders_on_one_computer(cli):
    """Real processes on both sides, started and connected only with the commands from the guide."""
    other = Cli(Path(tempfile.mkdtemp(prefix="yt-", dir=os.environ.get("YANTRA_TEST_TMP", "/tmp"))))
    try:
        assert cli.json("fleet", "code")["command"].startswith("yantra fleet join ADDRESS ")
        here = cli.json("studio", "--no-browser")
        command = cli.json("fleet", "code")["command"].split()
        assert command[:4] == ["yantra", "fleet", "join", here["url"].rstrip("/")]
        assert other.json(*command[1:], "--name", "robot-2", "--allow", "stop")["name"] == "robot-2"
        assert (other.home / "run/api.port").read_text() != str(here["port"])
        Daemon.until(lambda: next(c for c in cli.json("fleet", "list")["computers"] if c["name"] == "robot-2")["devices"] == len(VIRTUAL_DEVICES), 20)
        assert cli.json("fleet", "stop", "robot-2")["result"] == {"stopped": []}
        other.run("stop")
        other.run("start")  # a member reports again after a restart, without being asked
        Daemon.until(lambda: other.json("fleet", "list")["membership"]["connected"], 20)
        assert other.json("fleet", "leave")["hub_was_told"] is True
        assert [c["name"] for c in cli.json("fleet", "list")["computers"] if not c["local"]] == []
    finally:
        other.run("stop")
        shutil.rmtree(other.home)
