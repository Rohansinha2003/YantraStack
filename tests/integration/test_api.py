"""The API in front of a real runtime: signing in, roles, devices, tasks, applications, live data."""

import json
import re
import time

import pytest
from conftest import COMMISSIONING, ROOT, Daemon
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from yantra_api import access
from yantra_api.app import Settings, create_app
from yantrastack import packaging

BASE = "http://127.0.0.1:8787"
STREAM = "ws://127.0.0.1:8787/api/v1/stream"
HERE = {"origin": BASE}


class Api:
    def __init__(self, daemon, **settings):
        self.daemon, self.home = daemon, daemon.home
        packaging.create_key("developer", self.home)
        self.app = create_app(Settings(self.home, **settings))
        self.state = self.app.state.yantra

    def client(self, role=None):
        c = TestClient(self.app, base_url=BASE, client=("127.0.0.1", 50000), headers=HERE)
        if role:
            name = f"{role}-user"
            if name not in [u["name"] for u in self.state.access.users()]:
                self.state.access.add_user(name, "correct horse battery", role)
            r = c.post("/api/v1/auth/login", json={"name": name, "password": "correct horse battery"})
            assert r.status_code == 200, r.text
        return c


@pytest.fixture
def api(daemon, monkeypatch):
    monkeypatch.setenv("YANTRA_HOME", str(daemon.home))
    a = Api(daemon)
    with TestClient(a.app, base_url=BASE):  # runs startup and shutdown
        yield a


@pytest.fixture
def admin(api):
    return api.client("admin")


def ok(response, status=200):
    assert response.status_code == status, f"{response.status_code} {response.text}"
    return response.json()


def refused(response, status, code):
    assert (response.status_code, response.json()["error"]["code"]) == (status, code), response.text


def finish(client, task, timeout=30):
    return Daemon.until(lambda: (t := ok(client.get(f"/api/v1/tasks/{task}")))["finished_at"] and t, timeout)


# --- Coming in ---

def test_nothing_is_offered_without_signing_in(api):
    c = api.client()
    document = ok(c.get("/api/v1/openapi.json"))
    open_paths = {"/healthz", "/api/v1/auth/login", "/api/v1/auth/code", "/api/v1/fleet/join"}
    checked = 0
    for path, methods in document["paths"].items():
        for method in methods:
            if path not in open_paths:
                r = c.request(method, re.sub(r"\{action\}", "cancel", re.sub(r"\{(?!action)\w+\}", "x", path)), json={})
                assert r.status_code == 401, f"{method} {path} gave {r.status_code}"
                checked += 1
    assert checked > 50
    assert ok(c.get("/healthz")) == {"ok": True, "runtime": True, "database": True}


def test_a_one_time_code_works_once(api):
    code = access.create_login_code(api.home)
    c = api.client()
    r = c.post("/api/v1/auth/code", json={"code": code})
    assert ok(r)["role"] == "admin"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert ok(c.get("/api/v1/auth/me"))["name"] == "owner"
    refused(api.client().post("/api/v1/auth/code", json={"code": code}), 401, "INVALID_CODE")
    ok(c.post("/api/v1/auth/logout"))
    refused(c.get("/api/v1/auth/me"), 401, "UNAUTHENTICATED")


def test_guessing_passwords_is_slowed_down(api):
    api.state.access.add_user("asha", "a long enough password", "operator")
    c = api.client()
    answers = [c.post("/api/v1/auth/login", json={"name": "asha", "password": f"guess number {i}"}) for i in range(8)]
    assert [r.status_code for r in answers[:5]] == [401] * 5 and answers[-1].status_code == 429
    refused(c.post("/api/v1/auth/login", json={"name": "asha", "password": "a long enough password"}), 429, "RATE_LIMITED")
    same = api.client().post("/api/v1/auth/login", json={"name": "nobody-here", "password": "guess"})
    assert same.json()["error"]["message"] == answers[0].json()["error"]["message"], "a wrong name and a wrong password look the same"


def test_other_web_pages_cannot_use_the_session(api, admin):
    refused(admin.post("/api/v1/auth/tokens", json={"label": "x"}, headers={"origin": "https://evil.example"}), 403, "ORIGIN_REFUSED")
    refused(admin.post("/api/v1/auth/login", json={"name": "a", "password": "b"}, headers={"origin": "https://evil.example"}), 403, "ORIGIN_REFUSED")
    # A page that points its own name at this computer sends that name as the host.
    assert admin.get("/api/v1/system", headers={"host": "evil.example"}).status_code == 421
    with admin.websocket_connect(STREAM, headers={"origin": "https://evil.example"}) as ws:
        assert ws.receive_json()["error"]["code"] == "ORIGIN_REFUSED"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect), admin.websocket_connect("ws://evil.example/api/v1/stream"):
        pass


def test_replies_carry_protective_headers(admin):
    h = admin.get("/api/v1/auth/me").headers
    assert "frame-ancestors 'none'" in h["content-security-policy"] and h["x-content-type-options"] == "nosniff" and h["cache-control"] == "no-store"


def test_tokens_have_their_own_role_and_can_be_revoked(api, admin):
    made = ok(admin.post("/api/v1/auth/tokens", json={"label": "dashboard", "role": "viewer", "days": 1}), 201)
    script = TestClient(api.app, base_url=BASE, headers={"authorization": f"Bearer {made['token']}"})
    assert ok(script.get("/api/v1/auth/me"))["role"] == "viewer"
    refused(script.post("/api/v1/devices", json={"id": "x", "driver": "virtual-uno"}), 403, "PERMISSION_DENIED")
    refused(script.post("/api/v1/auth/tokens", json={"label": "more", "role": "admin"}), 403, "PERMISSION_DENIED")
    assert made["token"] not in (api.home / "central.db").read_bytes().decode(errors="ignore"), "only a hash is stored"
    ok(admin.delete(f"/api/v1/auth/tokens/{made['id']}"))
    refused(script.get("/api/v1/auth/me"), 401, "UNAUTHENTICATED")


def test_roles_are_enforced(api, admin):
    viewer, operator = api.client("viewer"), api.client("operator")
    ok(admin.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
    ok(viewer.get("/api/v1/devices"))
    ok(admin.post("/api/v1/devices/uno-1/connect"))
    refused(viewer.post("/api/v1/tasks/run", json={"device": "uno-1", "capability": "led.identify", "simulation": True}), 403, "PERMISSION_DENIED")
    refused(viewer.post("/api/v1/devices/uno-1/disconnect"), 403, "PERMISSION_DENIED")
    ok(operator.post("/api/v1/tasks/run", json={"device": "uno-1", "capability": "led.identify", "simulation": True}), 201)
    for c in (viewer, operator):
        refused(c.put("/api/v1/settings/safety.allow_physical_motion", json={"value": True}), 403, "PERMISSION_DENIED")
        for path in ("/api/v1/users", "/api/v1/audit", "/api/v1/system/backups", "/api/v1/system/report"):
            refused(c.get(path), 403, "PERMISSION_DENIED")
        refused(c.post("/api/v1/console/run", json={"code": "print(1)"}), 403, "PERMISSION_DENIED")
    assert ok(operator.get("/api/v1/tasks"))["items"][0]["owner"] == "user:operator-user"


def test_changing_ones_own_password_ends_everything_else(api):
    api.state.limits["login"] = access.Limiter(10, 50)  # guessing is limited together with signing in, and tested above
    here, there = api.client("operator"), api.client("operator")
    token = ok(here.post("/api/v1/auth/tokens", json={"label": "script"}), 201)["token"]
    refused(here.post("/api/v1/auth/password", json={"current": "a wrong guess", "new": "another long password"}), 401, "WRONG_PASSWORD")
    refused(here.post("/api/v1/auth/password", json={"current": "correct horse battery", "new": "short"}), 400, "WEAK_PASSWORD")
    refused(api.client().post("/api/v1/auth/password", headers={"authorization": f"Bearer {token}"}, json={"current": "correct horse battery", "new": "another long password"}), 403, "PERMISSION_DENIED")
    ok(here.post("/api/v1/auth/password", json={"current": "correct horse battery", "new": "another long password"}))
    ok(here.get("/api/v1/auth/me"))
    refused(there.get("/api/v1/auth/me"), 401, "UNAUTHENTICATED")
    refused(api.client().get("/api/v1/auth/me", headers={"authorization": f"Bearer {token}"}), 401, "UNAUTHENTICATED")
    ok(api.client().post("/api/v1/auth/login", json={"name": "operator-user", "password": "another long password"}))


def test_users_can_be_managed_but_not_all_locked_out(api, admin):
    ok(admin.post("/api/v1/users", json={"name": "ravi", "password": "0123456789", "role": "viewer"}), 201)
    refused(admin.post("/api/v1/users", json={"name": "ravi", "password": "0123456789"}), 409, "USER_EXISTS")
    refused(admin.post("/api/v1/users", json={"name": "short", "password": "123"}), 400, "WEAK_PASSWORD")
    ravi = api.client()
    ok(ravi.post("/api/v1/auth/login", json={"name": "ravi", "password": "0123456789"}))
    ok(admin.patch("/api/v1/users/ravi", json={"disabled": True}))
    refused(ravi.get("/api/v1/auth/me"), 401, "UNAUTHENTICATED")
    refused(admin.patch("/api/v1/users/admin-user", json={"role": "viewer"}), 409, "LAST_ADMIN")
    refused(admin.delete("/api/v1/users/admin-user"), 409, "LAST_ADMIN")
    ok(admin.delete("/api/v1/users/ravi"))
    assert "password" not in json.dumps(ok(admin.get("/api/v1/users"))[0]).replace("has_password", "")


# --- Devices and tasks ---

@pytest.fixture
def arm(admin):
    ok(admin.post("/api/v1/devices", json={"id": "arm", "driver": "sim-arm", "config": {"model": "scara", "speed": 0}, "auto_connect": False}), 201)
    ok(admin.post("/api/v1/devices/arm/connect"))
    return "arm"


def test_an_operation_can_be_checked_without_a_task(admin, arm):
    def check(**args):
        return admin.post("/api/v1/tasks/check", json={"device": arm, "capability": "arm.pick_and_place", "args": args})
    plan = ok(check(object_id="orange_block", destination="shelf_1"))
    assert plan["valid"] and plan["basis"] and plan["duration_s"] > 0 and plan["tool_path"]["value"]
    assert ok(check(object_id="unicorn", destination="shelf_1"))["issues"][0]["code"] == "UNKNOWN_OBJECT"
    refused(check(destination="shelf_1", colour="red"), 422, "UNKNOWN_PARAM")
    assert ok(admin.get("/api/v1/tasks"))["items"] == []


def test_a_task_is_planned_reviewed_and_started(admin, arm):
    t = ok(admin.post("/api/v1/tasks", json={"device": arm, "capability": "arm.pick_and_place", "args": {"object_id": "orange_block", "destination": "shelf_1"}}), 201)
    assert t["state"] == "created"
    plan = ok(admin.post(f"/api/v1/tasks/{t['id']}/plan"))["plan"]
    assert plan["valid"] and plan["tool_path"]["value"] and plan["basis"]
    refused(admin.post(f"/api/v1/tasks/{t['id']}/start", json={"simulation": False}), 409, "HARDWARE_NOT_CONFIRMED")
    ok(admin.post(f"/api/v1/tasks/{t['id']}/start", json={"simulation": True, "basis": plan["basis"]}))
    done = finish(admin, t["id"])
    assert done["state"] == "completed" and done["result"]["at"] == "shelf_1" and done["transitions"][-1]["to_state"] == "completed"
    refused(admin.post(f"/api/v1/tasks/{t['id']}/cancel"), 409, "TASK_NOT_ACTIVE")


def test_impossible_and_malformed_requests_are_explained(admin, arm):
    def run(capability, **args):
        return admin.post("/api/v1/tasks/run", json={"device": arm, "capability": capability, "args": args, "simulation": True})
    refused(run("arm.pick_and_place", object_id="unicorn", destination="shelf_1"), 422, "UNKNOWN_OBJECT")
    refused(run("arm.move_to", target={"value": [0.1, 0, 0.1], "unit": "mm", "frame": "world"}), 422, "UNIT_MISMATCH")
    refused(run("arm.move_to", target={"value": [0.1, 0, 0.1], "unit": "m", "frame": "elsewhere"}), 422, "FRAME_MISMATCH")
    refused(run("base.drive"), 422, "UNSUPPORTED_CAPABILITY")
    refused(admin.get("/api/v1/tasks/nope"), 404, "UNKNOWN_TASK")
    refused(admin.get("/api/v1/devices/nope"), 404, "UNKNOWN_DEVICE")
    refused(admin.post("/api/v1/tasks", json={"device": arm, "surprise": 1}), 422, "INVALID_REQUEST")
    refused(admin.post("/api/v1/tasks", content=b"{", headers={"content-type": "application/json"}), 422, "INVALID_REQUEST")
    assert admin.post("/api/v1/tasks", content=b" " * (2 << 20)).status_code == 413


def test_hardware_needs_every_safety_step(admin):
    ok(admin.post("/api/v1/devices", json={"id": "rig", "driver": "test-rig"}), 201)
    ok(admin.post("/api/v1/devices/rig/connect"))
    device = ok(admin.get("/api/v1/devices/rig"))
    move = next(c for c in device["capabilities"] if c["physical_motion"])
    args = {k: {"value": s.get("min", 0) if isinstance(s.get("min", 0), (int, float)) else 0, "unit": s["unit"]} for k, s in move["params"].items() if s.get("required")}

    def start(**extra):
        t = ok(admin.post("/api/v1/tasks", json={"device": "rig", "capability": move["name"], "args": args}), 201)
        return admin.post(f"/api/v1/tasks/{t['id']}/start", json={"simulation": False, "issued_at": int(time.time() * 1000), **extra})
    refused(start(), 409, "PHYSICAL_MOTION_DISABLED")
    ok(admin.put("/api/v1/settings/safety.allow_physical_motion", json={"value": True}))
    refused(start(), 409, "NOT_COMMISSIONED")
    assert admin.post("/api/v1/devices/rig/commission", json=COMMISSIONING | {"emergency_stop_tested": False}).status_code == 422
    ok(admin.post("/api/v1/devices/rig/commission", json=COMMISSIONING))
    refused(start(), 409, "NOT_ARMED")
    ok(admin.post("/api/v1/devices/rig/arm", json={"ttl_s": 30}))
    refused(start(issued_at=int(time.time() * 1000) - 60_000), 409, "STALE_COMMAND")
    refused(start(issued_at=None), 422, "INVALID_REQUEST")
    refused(start(simulation=True), 409, "HARDWARE_NOT_CONFIRMED")
    ok(start())
    trail = Daemon.until(lambda: (a := ok(admin.get("/api/v1/audit"))["items"]) and {"devices.arm", "devices.commission", "config.set"} <= {x["action"] for x in a} and a)
    assert {x["actor"] for x in trail if x["action"].startswith("devices.")} == {"user:admin-user"}


def test_devices_can_be_read_queried_and_diagnosed(admin):
    ok(admin.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
    ok(admin.post("/api/v1/devices/uno-1/connect"))
    state = ok(admin.get("/api/v1/devices/uno-1/state", params={"channels": "sensors"}))
    assert state["sensors"]["temperature"]["unit"] == "degC"
    assert ok(admin.get("/api/v1/devices/uno-1/query/digital", params={"pin": 7})) == {"pin": 7, "high": True}
    checks = {c["check"]: c["result"] for c in ok(admin.post("/api/v1/devices/uno-1/diagnose"))}
    assert checks["connection"] == checks["response time"] == checks["sensors"] == "ok" and checks["calibration"] == "warn"
    report = ok(admin.post("/api/v1/drivers/virtual-uno/check"))
    assert len(report) > 10 and all(c["result"] != "fail" for c in report)
    ok(admin.post("/api/v1/devices/uno-1/disconnect"))
    assert ok(admin.post("/api/v1/devices/uno-1/diagnose"))[0]["result"] == "fail"
    history = Daemon.until(lambda: (h := ok(admin.get("/api/v1/devices/uno-1/history"))["items"]) and h[0]["data"].get("link") == "offline" and h)
    assert len(history) >= 3 and history[0]["id"] > history[-1]["id"]


# --- Applications ---

def test_applications_from_the_local_registry(api, admin, arm):
    names = {p["name"] for p in ok(admin.get("/api/v1/apps/registry"))}
    assert {"pick-and-place", "sensor-monitor", "warehouse-navigation", "robot-diagnostics"} <= names
    app = ok(admin.post("/api/v1/apps/pick-and-place/install", json={}), 201)
    assert app["manifest"]["signed_by"] == "developer"
    ok(admin.post("/api/v1/apps/pick-and-place/start", json={"device": arm, "args": {"destination": "shelf_1"}}))
    Daemon.until(lambda: ok(admin.get("/api/v1/apps/pick-and-place"))["runs"][0]["finished_at"], 30)
    assert ok(admin.get("/api/v1/apps/pick-and-place"))["runs"][0]["outcome"] == "completed"
    assert any("Placed orange_block" in line for line in ok(admin.get("/api/v1/apps/pick-and-place/logs")))
    ok(admin.delete("/api/v1/apps/pick-and-place"))
    assert ok(admin.get("/api/v1/apps")) == []


def test_a_running_application_can_be_watched(admin):
    ok(admin.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
    ok(admin.post("/api/v1/devices/uno-1/connect"))
    app = ok(admin.post("/api/v1/apps/sensor-monitor/install", json={}), 201)
    assert ok(admin.get("/api/v1/apps/sensor-monitor"))["runs"] == [] and app["state"] != "running"
    ok(admin.post("/api/v1/apps/sensor-monitor/start", json={"device": "uno-1", "args": {"hz": 20}}))
    seen = ok(admin.get("/api/v1/apps/sensor-monitor"))
    assert list(seen["manifest"]["args"]) == ["seconds", "hz", "max_temperature"], "in the order of its author, not of the alphabet"
    assert seen["runs"][0]["finished_at"] is None and isinstance(seen["runs"][0]["details"], dict)
    with admin.websocket_connect(STREAM) as ws:
        ws.send_json({"id": 1, "op": "subscribe", "what": "log", "app": "sensor-monitor"})
        first, second = collect(ws, 2, 1)
        assert first["first"] is True and "first" not in second, "what was written before is told apart from what is new"
        assert "temperature" in " ".join(first["lines"] + second["lines"])
    ok(admin.post("/api/v1/apps/sensor-monitor/stop"))
    assert Daemon.until(lambda: ok(admin.get("/api/v1/apps/sensor-monitor"))["runs"][0]["outcome"], 10) == "stopped"


def test_only_trusted_packages_enter_the_registry(api, admin, tmp_path):
    source = ROOT / "examples/apps/sensor-monitor"
    unsigned = packaging.build(source, tmp_path / "unsigned.yapp", None)
    refused(admin.post("/api/v1/apps/packages", content=unsigned.read_bytes()), 400, "UNSIGNED_PACKAGE")
    other = tmp_path / "elsewhere"
    packaging.create_key("stranger", other)
    foreign = packaging.build(source, tmp_path / "foreign.yapp", packaging.load_key("stranger", other))
    assert admin.post("/api/v1/apps/packages", content=foreign.read_bytes()).status_code == 400
    signed = packaging.build(source, tmp_path / "signed.yapp", packaging.load_key("developer", api.home))
    broken = bytearray(signed.read_bytes())
    broken[len(broken) // 3] ^= 0xFF
    assert admin.post("/api/v1/apps/packages", content=bytes(broken)).status_code == 400
    about = ok(admin.post("/api/v1/apps/packages", content=signed.read_bytes()), 201)
    assert about["source"] == "registry" and about["signed_by"] == "developer"
    assert any(p["source"] == "registry" for p in ok(admin.get("/api/v1/apps/registry")))
    assert list((api.home / "tmp").iterdir()) == [], "uploads are cleaned up"


def test_the_console_runs_code_in_the_sandbox(api, admin):
    ok(admin.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
    code = "from yantrastack import App\napp = App()\nprint(app.robot().read('sensors')['sensors']['temperature']['unit'])\ntry:\n    open('/etc/hosts', 'a')\nexcept OSError:\n    print('blocked')\n"
    app = ok(admin.post("/api/v1/console/run", json={"code": code, "device": "uno-1", "permissions": ["devices.read"]}))
    done = Daemon.until(lambda: (r := ok(admin.get(f"/api/v1/apps/{app['name']}"))["runs"][0])["finished_at"] and r, 30)
    lines = ok(admin.get(f"/api/v1/apps/{app['name']}/logs"))
    assert done["outcome"] == "completed", lines
    assert any(line.endswith("degC") for line in lines) and any(line.endswith("blocked") for line in lines)
    refused(admin.post("/api/v1/console/run", json={"code": "print(1)", "permissions": ["devices.arm"]}), 400, "INVALID_APP")
    assert ok(admin.get("/api/v1/apps")) == [], "the console is not listed as an application"


# --- Live data ---

def collect(ws, count, number):
    out = []
    while len(out) < count:
        m = ws.receive_json()
        if m.get("id") == number:
            assert "error" not in m, m
            out.append(m["data"])
    return out


def test_live_data_over_one_connection(admin, arm):
    with admin.websocket_connect(STREAM) as ws:
        first = [ws.receive_json(), ws.receive_json()]
        assert {"runtime": True} in first and any(abs(m.get("now", 0) - time.time() * 1000) < 2000 for m in first)
        ws.send_json({"id": 1, "op": "subscribe", "what": "device", "device": arm, "hz": 30, "channels": ["tool"]})
        ws.send_json({"id": 2, "op": "subscribe", "what": "events", "topic": "task.*"})
        states = collect(ws, 3, 1)
        assert all(set(s["channels"]) == {"tool"} for s in states)
        admin.post("/api/v1/tasks/run", json={"device": arm, "capability": "arm.home", "simulation": True})
        assert any(e["topic"] == "task.state" for e in collect(ws, 3, 2))
        ws.send_json({"id": 3, "op": "subscribe", "what": "device", "device": "nope"})
        ws.send_json({"id": 4, "op": "subscribe", "what": "nonsense"})
        errors = {}
        while len(errors) < 2:
            m = ws.receive_json()
            if "error" in m:
                errors[m["id"]] = m["error"]["code"]
        assert errors == {3: "UNKNOWN_DEVICE", 4: "INVALID_REQUEST"}
        ws.send_json({"id": 5, "op": "subscribe", "what": "system"})
        assert 0 <= collect(ws, 1, 5)[0]["cpu_percent"] <= 100
        ws.send_text("not json")


def test_a_running_task_is_steered_over_the_stream_or_by_requests(api, admin, arm):
    joints = {k: {"value": v["value"], "unit": v["unit"]} for k, v in ok(admin.get(f"/api/v1/devices/{arm}/state", params={"channels": "joints"}))["joints"].items()}
    described = next(c for c in ok(admin.get(f"/api/v1/devices/{arm}"))["capabilities"] if c["name"] == "arm.follow_joints")
    assert set(joints) < set(described["steering"]["params"]) and described["steering"]["timeout_ms"] == 200
    task = ok(admin.post("/api/v1/tasks/run", json={"device": arm, "capability": "arm.follow_joints", "args": {"linger": {"value": 1, "unit": "s"}}, "simulation": True}), 201)["id"]

    def now():
        return int(time.time() * 1000)
    ok(admin.post(f"/api/v1/tasks/{task}/steer", json={"set_points": joints, "issued_at": now()}))
    refused(admin.post(f"/api/v1/tasks/{task}/steer", json={"set_points": joints, "issued_at": now() - 1000}), 409, "STALE_COMMAND")
    refused(api.client("viewer").post(f"/api/v1/tasks/{task}/steer", json={"set_points": joints, "issued_at": now()}), 403, "PERMISSION_DENIED")
    with admin.websocket_connect(STREAM) as ws:
        while ws.receive_json() != {"runtime": True}:
            pass
        for _ in range(10):
            ws.send_json({"id": 7, "op": "steer", "task": task, "set_points": joints, "issued_at": now()})
            time.sleep(0.02)
        ws.send_json({"id": 8, "op": "steer", "task": task, "set_points": {}, "issued_at": now()})
        ws.send_json({"id": 9, "op": "steer", "task": task})
        codes = {}
        while len(codes) < 2:
            m = ws.receive_json()
            if "error" in m:
                codes[m["id"]] = m["error"]["code"]
        assert codes == {8: "MISSING_PARAM", 9: "INVALID_REQUEST"}
    done = finish(admin, task)
    assert done["state"] == "completed" and done["result"]["updates"] == 11


def test_live_data_continues_after_the_runtime_restarts(api, admin):
    ok(admin.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
    ok(admin.post("/api/v1/devices/uno-1/connect"))
    with admin.websocket_connect(STREAM) as ws:
        ws.send_json({"id": 1, "op": "subscribe", "what": "device", "device": "uno-1", "hz": 10})
        collect(ws, 2, 1)
        api.daemon.kill()
        while ws.receive_json() != {"runtime": False}:
            pass
        assert ok(admin.get("/api/v1/system"))["runtime"] is None
        refused(admin.get("/api/v1/devices"), 503, "RUNTIME_UNREACHABLE")
        assert ok(admin.get("/healthz"))["runtime"] is False
        api.daemon.start()
        while ws.receive_json() != {"runtime": True}:
            pass
        assert collect(ws, 2, 1)


# --- The service itself ---

def test_metrics_are_valid_and_count_requests(admin, arm):
    text = admin.get("/api/v1/metrics").text
    for line in text.splitlines():
        assert re.fullmatch(r'# (HELP|TYPE) yantra_\w+ .+|yantra_\w+(\{(\w+="[^"]*",?)*\})? -?[\d.e+-]+', line), line
    assert 'yantra_device_online{device="arm",driver="sim-arm",simulated="true"} 1' in text and "yantra_runtime_up 1" in text
    assert 'route="/api/v1/devices/{device}/connect",status="200"' in text


def test_settings_preferences_and_diagnostics(api, admin):
    keys = {s["key"] for s in ok(admin.get("/api/v1/settings"))}
    assert "safety.allow_physical_motion" in keys
    ok(admin.put("/api/v1/settings/runtime.log_level", json={"value": "debug"}))
    assert next(s["value"] for s in ok(admin.get("/api/v1/settings")) if s["key"] == "runtime.log_level") == "debug"
    ok(admin.put("/api/v1/preferences/theme", json={"value": "dark"}))
    assert ok(admin.get("/api/v1/preferences")) == {"theme": "dark"}
    assert ok(api.client("viewer").get("/api/v1/preferences")) == {}
    assert {c["result"] for c in ok(admin.get("/api/v1/system/doctor"))} <= {"ok", "warn"}
    report = admin.get("/api/v1/system/report")
    assert report.content[:2] == b"PK"
    assert ok(admin.get("/api/v1/logs", params={"limit": 5}))
    assert ok(admin.get("/api/v1/system/updates"))["source_checkout"] is True
    refused(admin.post("/api/v1/system/updates", content=b"x"), 400, "SOURCE_CHECKOUT")
    assert admin.get("/docs").status_code == 404, "no page that loads scripts from elsewhere"


def test_storage_network_and_how_long_records_are_kept(api, admin):
    before = ok(admin.get("/api/v1/system/storage"))
    sizes = {p["name"]: p["bytes"] for p in before["parts"]}
    assert sizes["history"] > 0 and sizes["backups"] == 0 and before["retention_days"] == {"readings": 14, "telemetry": 14, "events": 90, "tasks": 365, "audit": 730}
    ok(admin.post("/api/v1/system/backups"), 201)
    assert {p["name"]: p["bytes"] for p in ok(admin.get("/api/v1/system/storage"))["parts"]}["backups"] > 0
    chosen = {"readings": 3, "telemetry": 7, "events": 30, "tasks": 60, "audit": 400}
    ok(admin.put("/api/v1/system/storage/retention", json=chosen))
    assert ok(admin.get("/api/v1/system/storage"))["retention_days"] == chosen
    refused(admin.put("/api/v1/system/storage/retention", json={**chosen, "audit": 1}), 422, "INVALID_REQUEST")
    refused(api.client("operator").put("/api/v1/system/storage/retention", json=chosen), 403, "PERMISSION_DENIED")
    network = ok(admin.get("/api/v1/system/network"))
    assert network["only_this_computer"] and network["address"] == BASE and not any(a.startswith(("127.", "169.254.", "fe80")) or a == "::1" for i in network["interfaces"] for a in i["addresses"])


def test_the_runtime_can_be_restarted_but_not_under_a_task(admin, arm):
    before = ok(admin.get("/api/v1/system"))["runtime"]["pid"]
    task = ok(admin.post("/api/v1/tasks/run", json={"device": arm, "capability": "arm.pick_and_place", "args": {"object_id": "red_box", "destination": "shelf_1"}, "simulation": True}), 201)["id"]
    refused(admin.post("/api/v1/system/restart"), 409, "TASKS_RUNNING")
    finish(admin, task)
    ok(admin.post("/api/v1/system/restart"))
    assert ok(admin.get("/api/v1/system"))["runtime"]["pid"] != before
    assert ok(admin.get(f"/api/v1/tasks/{task}"))["state"] == "completed", "nothing is run again"
    assert not ok(admin.get("/api/v1/tasks?active=true"))["items"]


def test_backups_can_be_made_and_restored(api, admin):
    ok(admin.post("/api/v1/devices", json={"id": "before", "driver": "virtual-uno", "auto_connect": False}), 201)
    ok(admin.put("/api/v1/settings/safety.allow_physical_motion", json={"value": True}))
    made = ok(admin.post("/api/v1/system/backups"), 201)
    ok(admin.post("/api/v1/devices", json={"id": "after", "driver": "virtual-uno", "auto_connect": False}), 201)
    data = admin.get(f"/api/v1/system/backups/{made['name']}").content
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert "journal.db" in names and "central.db" in names and not any(n.endswith((".pem", ".token", ".key")) for n in names)
    refused(admin.get("/api/v1/system/backups/..%2Fconfig.json"), 404, "NOT_FOUND")
    done = ok(admin.post(f"/api/v1/system/backups/{made['name']}/restore"))
    try:
        again = api.client("admin")
        assert [d["id"] for d in ok(again.get("/api/v1/devices"))] == ["before"]
        assert next(s["value"] for s in ok(again.get("/api/v1/settings")) if s["key"] == "safety.allow_physical_motion") is False, "a restore must not allow motion"
        assert done["replaced_state_saved_as"] in [b["name"] for b in ok(again.get("/api/v1/system/backups"))]
        refused(again.post("/api/v1/system/backups/none.zip/restore"), 404, "UNKNOWN_BACKUP")
        ok(again.delete(f"/api/v1/system/backups/{made['name']}"))
    finally:
        from yantrastack.cli import service
        service.stop(api.home, api=False)


def test_the_published_description_matches_the_code(api):
    assert json.loads((ROOT / "packages/protocols/openapi.json").read_text()) == json.loads(json.dumps(api.app.openapi())), "Run: scripts/generate.sh"


def test_firmware_packages_are_kept_and_never_written_without_confirmation(api, admin, tmp_path):
    from yantrastack import firmware
    (tmp_path / "firmware.hex").write_bytes(b":00000001FF\n")
    package = firmware.package(tmp_path / "firmware.hex", "uno", tmp_path / "uno.yfw")
    about = ok(admin.post("/api/v1/firmware/packages", content=package.read_bytes()), 201)
    assert about["board"] == "uno" and about["signed_by"] == "developer"
    assert about in ok(admin.get("/api/v1/firmware"))
    refused(admin.post("/api/v1/firmware/packages", content=b"nonsense"), 400, "INVALID_FIRMWARE")
    ok(admin.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
    body = {"board": "uno", "version": about["version"], "confirm": True}
    refused(admin.post("/api/v1/devices/uno-1/firmware", json=body), 400, "SIMULATED_DEVICE")
    refused(admin.post("/api/v1/devices/uno-1/firmware", json=body | {"confirm": False}), 422, "INVALID_REQUEST")
    refused(admin.post("/api/v1/devices/uno-1/firmware", json=body | {"version": "8.8.8"}), 404, "UNKNOWN_PACKAGE")
    refused(api.client("operator").post("/api/v1/devices/uno-1/firmware", json=body), 403, "PERMISSION_DENIED")


def test_studio_is_delivered_beside_the_api(daemon, monkeypatch, tmp_path):
    monkeypatch.setenv("YANTRA_HOME", str(daemon.home))
    for name, text in (("index.html", "<h1>start</h1>"), ("404.html", "<h1>nothing here</h1>"), ("devices/index.html", "<h1>devices</h1>"), ("_next/static/a1.js", "1")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    a = Api(daemon, studio=tmp_path)
    with TestClient(a.app, base_url=BASE):
        c = a.client("admin")
        assert ok(c.get("/api/v1/system"))["studio"] is True
        for path, text in (("/", "start"), ("/devices/", "devices"), ("/devices", "devices")):
            page = c.get(path)
            assert (page.status_code, page.headers["cache-control"]) == (200, "no-cache") and text in page.text
            assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert "immutable" in c.get("/_next/static/a1.js").headers["cache-control"]
        missing = c.get("/nowhere")
        assert missing.status_code == 404 and "nothing here" in missing.text
        for path in ("/api/v1/nowhere", "/api/v1/system/backups/..%2Fconfig.json", "/api"):  # programs get JSON, never a page
            refused(c.get(path), 404, "NOT_FOUND")
