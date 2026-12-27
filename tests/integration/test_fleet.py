"""Two computers, each with its own runtime and service: one reports to the other over an encrypted connection."""

import base64
import datetime as dt
import json
import os
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn
import yantrastack as y
from conftest import COMMISSIONING, Daemon, raises
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from sqlalchemy import func, select
from starlette.testclient import TestClient
from yantra_api import fleet
from yantra_api import models as m
from yantra_api.access import AccessError, Limiter
from yantra_api.app import Settings, create_app
from yantrastack import packaging

BASE = "http://127.0.0.1:8787"
PASSWORD = "correct horse battery"


def own_certificate(folder: Path) -> tuple[Path, Path, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hub")])
    today = dt.datetime.now(dt.UTC)
    made = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(today - dt.timedelta(1)).not_valid_after(today + dt.timedelta(1)).sign(key, hashes.SHA256())
    crt, pem = folder / "tls.crt", folder / "tls.key"
    crt.write_bytes(made.public_bytes(serialization.Encoding.PEM))
    pem.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return crt, pem, made.fingerprint(hashes.SHA256()).hex()


class Computer:
    """A runtime with its service."""

    def __init__(self, daemon: Daemon) -> None:
        self.daemon, self.home = daemon, daemon.home
        packaging.create_key("developer", self.home)
        self.runtime = daemon.connect()

    def build(self, **settings) -> None:
        self.app = create_app(Settings(self.home, **settings))
        self.state = self.app.state.yantra
        self.state.member.every, self.state.member.wait_s = 0.1, 2

    def client(self, role: str) -> TestClient:
        c = TestClient(self.app, base_url=BASE, client=("127.0.0.1", 50000), headers={"origin": BASE})
        if role not in [u["name"] for u in self.state.access.users()]:
            self.state.access.add_user(role, PASSWORD, role)
        assert c.post("/api/v1/auth/login", json={"name": role, "password": PASSWORD}).status_code == 200
        return c


class Hub(Computer):
    """Reached over the network, with a certificate that no authority vouches for."""

    def __init__(self, daemon: Daemon) -> None:
        super().__init__(daemon)
        crt, key, self.certificate = own_certificate(self.home)
        self.build(certificate=crt)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url, self.options = f"https://127.0.0.1:{self.port}", {"ssl_certfile": crt, "ssl_keyfile": key}
        self.start()

    def start(self) -> None:
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning", access_log=False, timeout_graceful_shutdown=3, **self.options))
        self.state.hub.closing = lambda: self.server.should_exit
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        Daemon.until(lambda: self.server.started)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(10)

    def code(self) -> str:
        return self.state.hub.create_code("test")["code"]

    def nodes(self) -> dict:
        return {n["name"]: n for n in self.state.hub.nodes()}

    def ask(self, name: str, method: str, lasts_s: float = 10, **params) -> str:
        return self.state.hub.command(self.state.access.check(self.state.access.login("operator", PASSWORD)[0]), self.nodes()[name]["id"], method, params, lasts_s)["id"]

    def answer(self, name: str, command: str, timeout: float = 10) -> dict:
        node = self.nodes()[name]["id"]
        return Daemon.until(lambda: next((c for c in self.state.hub.node(node)["commands"] if c["id"] == command and c["state"] not in ("waiting", "delivered")), None), timeout)


@pytest.fixture
def pair(daemon):
    """A hub, and another computer that has not joined yet."""
    folder = Path(tempfile.mkdtemp(prefix="yt-", dir=os.environ.get("YANTRA_TEST_TMP", "/tmp")))
    other = Daemon(folder).start()
    hub = Hub(daemon)
    hub.state.access.add_user("operator", PASSWORD, "operator")
    robot = Computer(other)
    robot.build()
    try:
        with TestClient(robot.app, base_url=BASE):
            yield hub, robot
    finally:
        hub.stop()
        other.stop()
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def joined(pair, request):
    """The other computer has joined and lets the hub do what the test says, or stop."""
    hub, robot = pair
    fleet.join(robot.home, hub.url, hub.code(), "robot-2", getattr(request, "param", "stop"), hub.certificate)
    Daemon.until(lambda: fleet.membership(robot.home)["connected"])
    return hub, robot


def add(computer: Computer, name: str, driver: str, **config) -> None:
    computer.runtime.call("devices.add", device=name, driver=driver, config=config)
    y.Robot.connect(name, computer.runtime)  # waits until it is online


def simulated_arm(computer: Computer, name: str = "arm") -> None:
    add(computer, name, "sim-arm", model="six-axis")


def drive(computer: Computer, name: str = "arm") -> str:
    """A long simulated movement."""
    return computer.runtime.call("tasks.run", device=name, capability="arm.pick_and_place", args={"object_id": "orange_block", "destination": "shelf_1"})["id"]


# --- Joining and leaving ---

def test_a_computer_joins_and_what_happens_there_is_seen_here(joined):
    hub, robot = joined
    simulated_arm(hub, "arm")
    simulated_arm(robot, "arm")
    add(robot, "uno-1", "virtual-uno")
    done = robot.runtime.call("tasks.run", device="uno-1", capability="led.identify", args={})
    robot.runtime.call("tasks.wait", task=done["id"], timeout_ms=5000)
    viewer = hub.client("viewer")
    node = hub.nodes()["robot-2"]["id"]

    def complete():
        d = viewer.get(f"/api/v1/fleet/nodes/{node}").json()
        return d if {x["id"] for x in d["devices"]} == {"arm", "uno-1"} and d["tasks"] and d["tasks"][0]["state"] == "completed" and d["measurements"] else None
    seen = Daemon.until(complete)
    assert seen["computer"] | {"last_seen_at": None, "enrolled_at": None, "id": "", "platform": "", "version": ""} == {
        "id": "", "name": "robot-2", "local": False, "platform": "", "version": "", "allow": "stop", "problem": "", "online": True, "last_seen_at": None, "enrolled_at": None}
    assert (seen["tasks"][0]["id"], seen["tasks"][0]["simulated"]) == (done["id"], True)
    assert {c["name"] for d in seen["devices"] if d["id"] == "arm" for c in d["capabilities"]} >= {"arm.move_joints"}
    assert "device.added" in {e["topic"] for e in seen["events"]} or seen["events"]
    assert seen["measurements"]["memory_total_bytes"] > 1e9

    summary = {n["name"]: n for n in viewer.get("/api/v1/fleet/nodes").json()}
    assert summary["robot-2"]["devices"] == 2 and summary["robot-2"]["hardware"] == 0
    # The two computers have devices of the same name. The hub's own pages show only its own.
    assert not [e for e in viewer.get("/api/v1/events?limit=500").json()["items"] if e["source"] == "uno-1"]
    assert viewer.get("/api/v1/devices/uno-1/history").json()["items"] == []
    assert [d["id"] for d in viewer.get("/api/v1/devices").json()] == ["arm"]
    # Every event once, in order.
    with hub.state.db.session() as s:
        numbers = list(s.scalars(select(m.SystemEvent.source_id).where(m.SystemEvent.node_id == node).order_by(m.SystemEvent.id)))
    assert numbers == sorted(set(numbers))
    # The member knows the same about itself.
    here = robot.client("viewer").get("/api/v1/fleet").json()
    assert here["membership"]["connected"] and here["membership"]["name"] == "robot-2"
    assert (robot.home / "fleet.json").stat().st_mode & 0o077 == 0 and (robot.home / "keys/fleet.pem").stat().st_mode & 0o077 == 0


def test_a_code_works_once_and_not_for_long(pair):
    hub, robot = pair
    other = Path(tempfile.mkdtemp(dir=robot.home))
    for _ in range(5):
        with raises("INVALID_CODE"):
            fleet.join(robot.home, hub.url, "ABCD-EFGH", "robot-2", "stop", hub.certificate)
    with raises("RATE_LIMITED"):  # nobody tries all codes
        fleet.join(robot.home, hub.url, "ABCD-EFGH", "robot-2", "stop", hub.certificate)
    hub.state.limits["login"] = Limiter(100, 100)
    code = hub.code()
    fleet.join(robot.home, hub.url, code.lower().replace("-", " "), "robot-2", "stop", hub.certificate)  # as people type
    with raises("ALREADY_A_MEMBER"):
        fleet.join(robot.home, hub.url, hub.code(), "robot-3", "stop", hub.certificate)
    with raises("INVALID_CODE"):
        fleet.join(other, hub.url, code, "robot-3", "stop", hub.certificate)
    second = hub.code()
    with raises("NAME_TAKEN"):
        fleet.join(other, hub.url, second, "robot-2", "stop", hub.certificate)
    fleet.join(other, hub.url, second, "robot-3", "stop", hub.certificate)  # the name was the problem, not the code
    late = hub.code()
    with hub.state.db.session() as s:
        for row in s.scalars(select(m.Configuration).where(m.Configuration.scope == "fleet")):
            row.value = {"expires_at": fleet.ms() - 1}
            assert late.replace("-", "") not in json.dumps([row.key, row.value])  # only its hash is stored
    with raises("INVALID_CODE"):
        fleet.join(Path(tempfile.mkdtemp(dir=robot.home)), hub.url, late, "robot-4", "stop", hub.certificate)
    assert hub.client("operator").post("/api/v1/fleet/codes").status_code == 403


def test_nothing_is_sent_to_a_computer_with_another_certificate(pair):
    hub, robot = pair
    assert fleet.certificate_of(hub.url) == hub.certificate == hub.client("viewer").get("/api/v1/fleet").json()["certificate"]
    before = sum(hub.state.metrics.requests.values())
    with raises("WRONG_HUB"):
        fleet.join(robot.home, hub.url, hub.code(), "robot-2", "stop", "00" * 32)
    with raises("HUB_UNREACHABLE"):  # nobody vouches for it, and no fingerprint was given
        fleet.join(robot.home, hub.url, hub.code(), "robot-2", "stop")
    with raises("INVALID_REQUEST"):
        fleet.join(robot.home, "http://192.0.2.1", hub.code(), "robot-2", "stop")
    assert sum(hub.state.metrics.requests.values()) == before
    assert not (robot.home / "fleet.json").exists()


def test_only_requests_signed_by_a_member_count(joined):
    hub, robot = joined
    settings = fleet.Settings(robot.home)
    known, key = settings.load(), settings.key()
    robot.state.member.stop()
    report = {"allow": "stop", "platform": "test", "problem": ""}

    def link(node=known["node"], with_key=key):
        return fleet.Link(hub.url, hub.certificate, node, with_key)
    with raises("NOT_A_MEMBER"):
        link(with_key=Ed25519PrivateKey.generate()).post("/api/v1/fleet/sync", report)
    with raises("NOT_A_MEMBER"):
        link(node="0" * 32).post("/api/v1/fleet/sync", report)
    local = next(n["id"] for n in hub.state.hub.nodes() if n["local"])
    with raises("NOT_A_MEMBER"):  # the hub itself has no key, so nobody can report in its name
        link(node=local).post("/api/v1/fleet/sync", report)

    # The signature covers the content, the address and the time. The same request does not count twice.
    body, path = json.dumps(report).encode(), "/api/v1/fleet/sync"
    moment = fleet.ms()
    signed = base64.b64encode(key.sign(fleet.to_sign(known["node"], moment, path, body))).decode()
    hub.state.hub.authenticate(known["node"], str(moment), signed, path, body)
    for wrong in ((known["node"], str(moment + 1), signed, path, body), (known["node"], str(moment), signed, "/api/v1/fleet/commands", body), (known["node"], str(moment), signed, path, body + b" "), (known["node"], "now", signed, path, body)):
        with raises("NOT_A_MEMBER"):
            hub.state.hub.authenticate(*wrong)
    with raises("REPEATED_REQUEST"):
        hub.state.hub.authenticate(known["node"], str(moment), signed, path, body)
    old = moment - 120_000
    with raises("CLOCK_OFF"):
        hub.state.hub.authenticate(known["node"], str(old), base64.b64encode(key.sign(fleet.to_sign(known["node"], old, path, body))).decode(), path, body)

    # A report that is not one is refused and changes nothing.
    with raises("INVALID_REQUEST"):
        link().post(path, {**report, "devices": [{"id": 5}]})
    with raises("INVALID_REQUEST"):
        link().post(path, {**report, "organization": "x"})


def test_a_member_with_a_wrong_clock_corrects_itself(joined, monkeypatch):
    hub, robot = joined
    robot.state.member.stop()
    known = fleet.Settings(robot.home).load()
    hours = 5 * 3600_000
    real = fleet.ms
    link = fleet.Link(hub.url, hub.certificate, known["node"], fleet.Settings(robot.home).key())
    monkeypatch.setattr(fleet, "ms", lambda moment=None: real(moment) - (hours if threading.current_thread() is threading.main_thread() else 0))
    reply = link.post("/api/v1/fleet/sync", {"allow": "stop", "platform": "test"})
    assert abs(reply["now"] - real()) < 2000 and abs(link._correction - hours) < 2000
    link.post("/api/v1/fleet/sync", {"allow": "stop", "platform": "test"})


def test_leaving_and_being_removed(joined):
    hub, robot = joined
    node = hub.nodes()["robot-2"]["id"]
    assert fleet.leave(robot.home) == {"left": hub.url, "hub_was_told": True}
    assert "robot-2" not in hub.nodes() and not (robot.home / "keys/fleet.pem").exists()
    with raises("NOT_IN_A_FLEET"):
        fleet.leave(robot.home)

    # The name is free again, and the running service notices the new membership by itself.
    fleet.join(robot.home, hub.url, hub.code(), "robot-2", "watch", hub.certificate)
    Daemon.until(lambda: hub.nodes()["robot-2"]["version"] and hub.nodes()["robot-2"]["allow"] == "watch")
    second = hub.nodes()["robot-2"]["id"]
    assert second != node
    add(robot, "uno-1", "virtual-uno")
    Daemon.until(lambda: hub.nodes()["robot-2"]["devices"] and hub.state.hub.node(second)["events"])
    assert hub.client("operator").delete(f"/api/v1/fleet/nodes/{second}").status_code == 403
    assert hub.client("admin").delete(f"/api/v1/fleet/nodes/{second}").json() == {"done": "removed robot-2"}
    Daemon.until(lambda: not (robot.home / "fleet.json").exists())  # it learned that with its next report
    assert robot.client("admin").get("/api/v1/fleet").json()["membership"] is None
    with hub.state.db.session() as s:  # its history stays
        assert s.scalar(select(func.count()).select_from(m.SystemEvent).where(m.SystemEvent.node_id == second)) > 0

    fleet.join(robot.home, hub.url, hub.code(), "robot-2", "stop", hub.certificate)
    hub.stop()
    assert fleet.leave(robot.home)["hub_was_told"] is False
    assert not (robot.home / "fleet.json").exists()


def test_the_end_of_an_old_membership_does_not_end_the_new_one(tmp_path):
    member = fleet.Member(tmp_path, None)
    known = {"hub": "https://hub.example", "certificate": "", "node": "old", "allow": "stop"}
    fleet.write(member.settings.path, known)

    def work(settings, link):
        if settings["node"] == "old":  # while the hub answers, a person leaves the fleet and joins again
            fleet.write(member.settings.path, {**known, "node": "new"})
            raise AccessError("REMOVED_FROM_FLEET", "old was removed from the fleet.")
        member._stop.set()

    member._forever(work)
    assert member.settings.load()["node"] == "new"


def test_a_hub_that_was_away_gets_everything_afterwards(joined):
    hub, robot = joined
    add(robot, "uno-1", "virtual-uno")
    hub.stop()
    Daemon.until(lambda: not fleet.membership(robot.home)["connected"], 20)
    assert "does not answer" in fleet.membership(robot.home)["message"]
    tasks = [robot.runtime.call("tasks.run", device="uno-1", capability="led.identify", args={})["id"] for _ in range(5)]
    for t in tasks:
        robot.runtime.call("tasks.wait", task=t, timeout_ms=5000)
    node = hub.nodes()["robot-2"]["id"]
    hub.build(certificate=hub.home / "tls.crt")  # a new process
    hub.start()
    Daemon.until(lambda: set(tasks) <= {t["id"] for t in hub.state.hub.node(node)["tasks"] if t["state"] == "completed"}, 40)
    recorded = [e["id"] for e in robot.runtime.call("events.recent", limit=500)]
    with hub.state.db.session() as s:
        numbers = list(s.scalars(select(m.SystemEvent.source_id).where(m.SystemEvent.node_id == node).order_by(m.SystemEvent.id)))
    assert numbers == sorted(set(numbers)) and set(numbers) <= set(recorded) and len(numbers) >= 5 * 3


def test_a_member_whose_runtime_stopped_says_so(joined):
    hub, robot = joined
    robot.daemon.kill()
    problem = Daemon.until(lambda: hub.nodes()["robot-2"]["problem"])
    assert "runtime" in problem and hub.nodes()["robot-2"]["online"]
    robot.daemon.start()
    Daemon.until(lambda: not hub.nodes()["robot-2"]["problem"])


# --- Commands ---

def test_stop_everything_is_quick(joined):
    hub, robot = joined
    simulated_arm(robot)
    add(robot, "rig-1", "test-rig")
    robot.runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    robot.runtime.call("devices.commission", device="rig-1", record=COMMISSIONING)
    robot.runtime.call("devices.arm", device="rig-1", ttl_s=60)
    task = drive(robot)
    Daemon.until(lambda: hub.nodes()["robot-2"]["active_tasks"] == 1 and hub.nodes()["robot-2"]["armed"] == 1)
    node = hub.nodes()["robot-2"]["id"]
    operator = hub.client("operator")
    began = time.monotonic()
    sent = operator.post(f"/api/v1/fleet/nodes/{node}/commands", json={"method": "stop_all"})
    assert sent.status_code == 201, sent.text
    done = hub.answer("robot-2", sent.json()["id"])
    took = time.monotonic() - began
    assert robot.runtime.call("tasks.get", task=task)["state"] == "cancelled"  # it has come to rest, and is not just braking
    assert done["state"] == "done" and done["result"] == {"stopped": [task, "rig-1"]}
    assert took < 2.5, f"It took {took:.1f} s"
    assert robot.runtime.call("devices.get", device="rig-1")["armed_until"] is None
    # Both computers know who it was.
    who = next(a["actor"] for a in robot.runtime.call("audit.list", limit=50) if a["action"] == "devices.disarm")
    assert who.startswith("user:operator@")
    assert "fleet.stop_all" in {a["action"] for a in hub.client("admin").get("/api/v1/audit").json()["items"]}


def test_people_need_a_role_and_the_owner_decides(joined):
    hub, robot = joined
    simulated_arm(robot)
    node = hub.nodes()["robot-2"]["id"]
    path = f"/api/v1/fleet/nodes/{node}/commands"
    assert hub.client("viewer").post(path, json={"method": "stop_all"}).status_code == 403
    run = {"method": "tasks.run", "params": {"device": "arm", "capability": "arm.home", "args": {}, "simulation": True}}
    refused = hub.client("operator").post(path, json=run)
    assert refused.status_code == 403 and "yantra fleet allow operate" in refused.json()["error"]["message"]
    for method in ("devices.arm", "devices.commission", "config.set", "apps.install", "system.stop"):
        assert hub.client("admin").post(path, json={"method": method}).status_code == 422
    assert hub.client("operator").post(path, json={"method": "tasks.cancel", "params": {}}).json()["error"]["message"] == "tasks.cancel needs task."
    assert hub.client("operator").post(path, json={"method": "stop_all", "params": {"force": True}}).json()["error"]["message"] == "stop_all has no parameter force."
    itself = next(n["id"] for n in hub.state.hub.nodes() if n["local"])
    assert hub.client("operator").post(f"/api/v1/fleet/nodes/{itself}/commands", json={"method": "stop_all"}).status_code == 400
    assert hub.client("operator").post("/api/v1/fleet/nodes/unknown/commands", json={"method": "stop_all"}).status_code == 404

    # The hub is wrong about what is allowed, or has been taken over. The member decides for itself.
    with hub.state.db.session() as s:
        s.add(m.FleetCommand(id="forged", node_id=node, method="tasks.run", params=run["params"], requested_by="x", requested_role="admin", expires_at=m.now() + dt.timedelta(seconds=10)))
        s.add(m.FleetCommand(id="arm", node_id=node, method="devices.arm", params={"device": "arm"}, requested_by="x", requested_role="admin", expires_at=m.now() + dt.timedelta(seconds=10)))
    for command in ("forged", "arm"):
        answer = hub.answer("robot-2", command)
        assert (answer["state"], answer["result"]["code"]) == ("refused", "PERMISSION_DENIED")
    assert robot.runtime.call("tasks.list") == []


@pytest.mark.parametrize("joined", ["operate"], indirect=True)
def test_running_a_task_from_the_hub(joined):
    hub, robot = joined
    simulated_arm(robot)
    add(robot, "rig-1", "test-rig")
    Daemon.until(lambda: hub.nodes()["robot-2"]["devices"] == 2)
    ran = hub.answer("robot-2", hub.ask("robot-2", "tasks.run", device="arm", capability="arm.home", args={}, simulation=True))
    assert ran["state"] == "done", ran
    task = robot.runtime.call("tasks.wait", task=ran["result"]["id"], timeout_ms=20000)
    assert task["state"] == "completed" and task["owner"].startswith("user:operator@")

    # The runtime there checks it like any other request.
    unreachable = hub.answer("robot-2", hub.ask("robot-2", "tasks.run", device="arm", capability="arm.move_to", args={"target": {"value": [9, 0, 0.3], "unit": "m", "frame": "world"}}, simulation=True))
    assert unreachable["state"] == "refused" and unreachable["result"]["code"] != "INTERNAL"
    mixed = hub.answer("robot-2", hub.ask("robot-2", "tasks.run", device="rig-1", capability="arm.move", args={}, simulation=True))
    assert mixed["result"]["code"] == "HARDWARE_NOT_CONFIRMED"
    # Hardware moves only after a person has armed it at the machine. Nothing here can do that.
    hardware = hub.answer("robot-2", hub.ask("robot-2", "tasks.run", device="rig-1", capability="arm.move", args={"target": {"value": [0.1, 0, 0.1], "unit": "m", "frame": "world"}}, simulation=False))
    assert hardware["state"] == "refused" and hardware["result"]["code"] not in ("INTERNAL", "PERMISSION_DENIED"), hardware
    off = hub.answer("robot-2", hub.ask("robot-2", "devices.disconnect", device="arm"))
    assert off["state"] == "done" and robot.runtime.call("devices.get", device="arm")["link"] == "offline"


def test_a_command_that_comes_too_late_is_never_carried_out(joined):
    hub, robot = joined
    simulated_arm(robot)
    robot.state.member.stop()
    Daemon.until(lambda: not any(t.is_alive() for t in robot.state.member._threads), 30)
    task = drive(robot)
    waiting = hub.ask("robot-2", "tasks.cancel", 0.3, task=task)
    time.sleep(0.5)
    robot.state.member.start()
    assert hub.answer("robot-2", waiting)["state"] == "expired"
    # It was handed over in time, and arrived late.
    robot.state.member._ahead += 60_000
    settings = fleet.Settings(robot.home).load()
    late = robot.state.member._carry_out({"id": "x", "method": "tasks.cancel", "params": {"task": task}, "by": "operator", "expires_at": fleet.ms() + 10_000}, settings)
    assert late["state"] == "expired"
    assert robot.runtime.call("tasks.get", task=task)["state"] == "running"


def test_a_command_is_handed_out_once(joined):
    hub, robot = joined
    robot.state.member.stop()
    Daemon.until(lambda: not any(t.is_alive() for t in robot.state.member._threads), 30)
    node = hub.nodes()["robot-2"]["id"]
    sent = hub.ask("robot-2", "stop_all")
    assert [c["id"] for c in hub.state.hub._hand_out(node, [])] == [sent]
    assert hub.state.hub._hand_out(node, []) == []  # the connection broke before it arrived: it is not sent again
    with hub.state.db.session() as s:
        s.get_one(m.FleetCommand, sent).expires_at = m.now() - dt.timedelta(minutes=5)
    assert hub.state.hub.node(node)["commands"][0]["state"] == "unanswered"
    # An answer for the command of another computer is ignored.
    second = hub.ask("robot-2", "stop_all")
    hub.state.hub._hand_out(node, [])
    hub.state.hub._hand_out(next(n["id"] for n in hub.state.hub.nodes() if n["local"]), [{"id": second, "state": "done", "result": {}}])
    assert hub.state.hub.node(node)["commands"][0]["state"] == "delivered"


# --- Reports ---

def test_large_reports_are_sent_in_pieces(caplog):
    head = {"allow": "stop", "platform": "test", "problem": ""}
    events = [{"id": n, "data": "x" * 1000} for n in range(2000, 0, -1)]
    parts = list(fleet.pieces(head, {"devices": [{"id": "a"}], "events": events, "tasks": [{"id": "big", "result": "x" * 2_000_000}, {"id": "small"}], "telemetry": []}))
    assert len(parts) > 3 and all(len(json.dumps(p)) < 1 << 20 and p["allow"] == "stop" for p in parts)
    assert [e["id"] for p in parts for e in p.get("events", [])] == list(range(1, 2001))
    assert [p["devices"] for p in parts if "devices" in p] == [[{"id": "a"}]]
    assert [t["id"] for p in parts for t in p.get("tasks", [])] == ["small"] and "too large" in caplog.text


def test_devices_are_only_reported_when_something_changed():
    device = {"id": "a", "link": "online", "status": {"health": "ok", "voltage": 5.0}, "last_seen_at": 1}
    same = {**device, "status": {"health": "ok", "voltage": 5.1}, "last_seen_at": 2, "process": {"memory_bytes": 5}}
    assert fleet._mark([device]) == fleet._mark([same])
    assert fleet._mark([device]) != fleet._mark([{**device, "link": "faulted"}])
    assert fleet._mark([device]) != fleet._mark([{**device, "status": {"health": "warning"}}])
    assert fleet._mark([device]) != fleet._mark([])


# --- Command line ---

def test_the_command_line(pair, monkeypatch, capsys):
    from yantrastack.cli.main import main

    hub, robot = pair

    def run(home, *args, code=0):
        monkeypatch.setenv("YANTRA_HOME", str(home))
        assert main(["fleet", *args, "--json"]) == code
        return json.loads(capsys.readouterr().out or "{}")
    Daemon.until(lambda: any(n["local"] for n in hub.state.hub.nodes()))
    code = run(hub.home, "code")["code"]
    monkeypatch.setattr("yantrastack.cli.service.serve", lambda home, port=0: 0)  # the service of the test runs already
    monkeypatch.setenv("YANTRA_HOME", str(robot.home))
    assert main(["fleet", "join", hub.url, "--code", code, "--name", "robot-2"]) != 0
    assert "--certificate" in capsys.readouterr().err  # nobody could compare it, so it is not simply accepted
    assert run(robot.home, "join", hub.url, "--code", code, "--name", "robot-2", "--certificate", hub.certificate)["allow"] == "stop"
    Daemon.until(lambda: hub.nodes()["robot-2"]["version"])
    assert [c["name"] for c in run(hub.home, "list")["computers"] if not c["local"]] == ["robot-2"]
    assert run(robot.home, "list")["membership"]["hub"] == hub.url
    simulated_arm(robot)
    task = drive(robot)
    stopped = run(hub.home, "stop", "robot-2")
    assert stopped["result"]["stopped"] == [task]
    assert run(robot.home, "allow", "watch")["allow"] == "watch"
    Daemon.until(lambda: hub.nodes()["robot-2"]["allow"] == "watch")
    monkeypatch.setenv("YANTRA_HOME", str(hub.home))
    assert main(["fleet", "stop", "robot-2"]) != 0
    assert "watch only" in capsys.readouterr().err
    assert run(robot.home, "leave")["hub_was_told"] is True
