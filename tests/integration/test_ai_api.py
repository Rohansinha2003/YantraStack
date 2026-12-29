"""Requests in words, seeing, models and secrets, over the API."""

import importlib.util
import json
import time

import pytest
from conftest import ROOT, Daemon, raises
from starlette.testclient import TestClient
from test_api import BASE, Api, ok, refused
from yantra_ai.assistant import Proposal, Step, Store
from yantra_ai.models import pack
from yantrastack import packaging


@pytest.fixture
def api(daemon, monkeypatch):
    monkeypatch.setenv("YANTRA_HOME", str(daemon.home))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    a = Api(daemon)
    with TestClient(a.app, base_url=BASE):
        yield a


@pytest.fixture
def admin(api):
    return api.client("admin")


@pytest.fixture
def arm(admin):
    ok(admin.post("/api/v1/devices", json={"id": "arm", "driver": "sim-arm", "config": {"model": "scara", "speed": 0}}), 201)
    ok(admin.post("/api/v1/devices/arm/connect"))
    return "arm"


def test_a_request_in_words_is_reviewed_and_run(api, admin, arm):
    operator = api.client("operator")
    p = ok(operator.post("/api/v1/ai/proposals", json={"device": arm, "text": "Put the red box on the second shelf and go home"}), 201)
    assert p["state"] == "ready" and p["rehearsed"] and [s["capability"] for s in p["steps"]] == ["arm.pick_and_place", "arm.home"]
    refused(api.client("viewer").post(f"/api/v1/ai/proposals/{p['id']}/run", json={"simulation": True}), 403, "PERMISSION_DENIED")
    refused(operator.post(f"/api/v1/ai/proposals/{p['id']}/run", json={"simulation": False}), 409, "HARDWARE_NOT_CONFIRMED")
    started = ok(operator.post(f"/api/v1/ai/proposals/{p['id']}/run", json={"simulation": True}), 202)
    assert started["state"] in ("running", "completed") and started["approved_by"] == "user:operator-user"
    done = Daemon.until(lambda: (q := ok(operator.get(f"/api/v1/ai/proposals/{p['id']}")))["state"] != "running" and q, 40)
    assert done["state"] == "completed" and done["steps"][0]["confirmed"] is True, done["report"]
    refused(operator.post(f"/api/v1/ai/proposals/{p['id']}/run", json={"simulation": True}), 400, "PROPOSAL_NOT_READY")
    owner = ok(admin.get(f"/api/v1/tasks/{done['steps'][0]['task']}"))["owner"]
    assert owner == "user:operator-user", "the task belongs to the person who approved it"
    said = [(a["action"], a["actor"]) for a in ok(admin.get("/api/v1/audit"))["items"]]
    assert ("ai.propose", "user:operator-user") in said and ("ai.approve", "user:operator-user") in said
    assert ok(admin.get("/api/v1/ai/proposals"))[0]["id"] == p["id"]


def test_questions_rejections_and_who_may_ask(api, admin, arm):
    p = ok(admin.post("/api/v1/ai/proposals", json={"device": arm, "text": "put the block on the tray"}), 201)
    assert p["state"] == "question" and "Which block" in p["message"]
    p = ok(admin.post("/api/v1/ai/proposals", json={"device": arm, "text": "put the red box on the tray"}), 201)
    assert p["state"] == "impossible" and "outside the workspace" in p["message"], "this arm cannot reach the tray"
    p = ok(admin.post("/api/v1/ai/proposals", json={"device": arm, "text": "put the red box on the first shelf"}), 201)
    assert ok(admin.post(f"/api/v1/ai/proposals/{p['id']}/reject"))["state"] == "rejected"
    refused(admin.post(f"/api/v1/ai/proposals/{p['id']}/run", json={"simulation": True}), 400, "PROPOSAL_NOT_READY")
    refused(admin.get("/api/v1/ai/proposals/p-0-1"), 404, "UNKNOWN_PROPOSAL")
    refused(api.client("viewer").post("/api/v1/ai/proposals", json={"device": arm, "text": "go home"}), 403, "PERMISSION_DENIED")
    refused(admin.post("/api/v1/ai/proposals", json={"device": "nothing", "text": "go home"}), 404, "UNKNOWN_DEVICE")


def test_a_run_whose_program_ended_is_not_continued(api, admin):
    step = Step("go_home", "arm.home", {}, "Return the arm")
    p = Proposal("p-00000000001-00000001", int(time.time() * 1000), "go home", "arm", True, "offline", "Asha", "running", steps=[Step(**{**vars(step), "state": "running"}), step], approved_by="Asha", approved_at=int(time.time() * 1000), runner=2**22 - 7)
    Store(api.home).save(p)
    got = ok(admin.get(f"/api/v1/ai/proposals/{p.id}"))
    assert got["state"] == "failed" and [s["state"] for s in got["steps"]] == ["unknown", "skipped"] and "will not be" in got["message"]


def test_seeing_and_following(admin, arm):
    seen = ok(admin.get("/api/v1/ai/see", params={"device": arm, "model": "shapes"}))
    assert seen["simulated"] and {o["label"] for o in seen["objects"]} == {"orange block", "blue block", "red box", "green cylinder"}
    assert all(o["model_says"] in ("block", "box", "cylinder", "other") for o in seen["objects"]) and seen["detect_ms"] > 0
    first = ok(admin.get("/api/v1/ai/track", params={"device": arm}))
    assert first["tracks"] == [], "one picture is not enough to be sure"
    second = ok(admin.get("/api/v1/ai/track", params={"device": arm}))
    numbers = {t["label"]: t["id"] for t in second["tracks"]}
    assert len(numbers) == 4
    ok(admin.post("/api/v1/tasks/run", json={"device": arm, "capability": "arm.pick_and_place", "args": {"object_id": "red_box", "destination": "shelf_2"}, "simulation": True}), 201)
    for _ in range(30):
        tracks = ok(admin.get("/api/v1/ai/track", params={"device": arm}))["tracks"]
        time.sleep(0.05)
    red = next(t for t in tracks if t["label"] == "red box")
    assert red["position"]["value"][1] > 0.2 and red["position"]["value"][2] > 0.08 and red["hidden_s"] == 0, red
    ok(admin.post("/api/v1/devices", json={"id": "uno", "driver": "virtual-uno"}), 201)
    refused(admin.get("/api/v1/ai/see", params={"device": "uno"}), 400, "NOT_SUPPORTED")


def test_an_ordinary_camera_shows_pictures_and_locates_nothing(admin):
    ok(admin.post("/api/v1/devices", json={"id": "eye", "driver": "painted-camera"}), 201)
    ok(admin.post("/api/v1/devices/eye/connect"))
    seen = ok(admin.get("/api/v1/ai/see", params={"device": "eye"}))
    assert (seen["camera"], seen["depth"], seen["objects"], seen["width"], seen["height"]) == ("main", False, [], 640, 360) and seen["image"]
    refused(admin.get("/api/v1/ai/see", params={"device": "eye", "camera": "top"}), 404, "UNKNOWN_CAMERA")
    refused(admin.get("/api/v1/ai/track", params={"device": "eye"}), 400, "NO_DEPTH")


def test_models_over_the_api(api, admin, tmp_path):
    [shapes] = ok(admin.get("/api/v1/ai/models"))
    assert shapes["name"] == "shapes" and shapes["measured"]["on_the_simulated_work_cell"]["accuracy"] > 0.9
    assert ok(admin.post("/api/v1/ai/models/shapes/benchmark", json={"runs": 20}))["median_ms"] > 0
    assert ok(admin.get("/api/v1/ai/hardware"))["cpu"] is True
    about = json.loads((ROOT / "ai/model-registry/shapes/1.0.0/model.json").read_text()) | {"version": "1.0.1"}
    contents = {"model.json": json.dumps(about).encode(), "model.onnx": (ROOT / "ai/model-registry/shapes/1.0.0/model.onnx").read_bytes()}
    good = packaging.pack("shapes", "1.0.1", contents, tmp_path / "m.ymodel", packaging.load_key("developer", api.home))
    refused(api.client("operator").post("/api/v1/ai/models", content=good.read_bytes()), 403, "PERMISSION_DENIED")
    refused(admin.post("/api/v1/ai/models", content=pack(ROOT / "ai/model-registry/shapes/1.0.0", tmp_path / "u.ymodel").read_bytes()), 400, "UNSIGNED_PACKAGE")
    assert ok(admin.post("/api/v1/ai/models", content=good.read_bytes()), 201)["signed_by"] == "developer"
    assert [m["version"] for m in ok(admin.get("/api/v1/ai/models"))] == ["1.0.0", "1.0.1"]
    ok(admin.delete("/api/v1/ai/models/shapes/1.0.1"))
    refused(admin.delete("/api/v1/ai/models/shapes/1.0.0"), 400, "NOT_SUPPORTED")


def test_secrets_go_in_and_never_come_out(api, admin):
    secret = "sk-test-1234567890"
    assert ok(admin.get("/api/v1/credentials"))[0] == {"name": "claude", "title": "API key for Claude", "stored": False, "stored_by": None, "stored_at": None}
    claude = lambda: next(p for p in ok(admin.get("/api/v1/ai/providers")) if p["name"] == "claude")  # noqa: E731
    assert not claude()["ready"]
    ok(admin.put("/api/v1/credentials/claude", json={"secret": secret}))
    assert claude()["ready"] is (importlib.util.find_spec("anthropic") is not None), "a key is of no use without the package"
    assert ok(admin.get("/api/v1/credentials"))[0]["stored"]
    assert secret not in admin.get("/api/v1/credentials").text + admin.get("/api/v1/audit").text
    assert all(secret.encode() not in f.read_bytes() for f in api.home.rglob("*") if f.is_file()), "only stored encrypted"
    with api.state.db.session() as s:
        assert api.state.vault.load(s, "claude") == secret
    refused(admin.put("/api/v1/credentials/other", json={"secret": secret}), 404, "UNKNOWN_CREDENTIAL")
    refused(api.client("operator").get("/api/v1/credentials"), 403, "PERMISSION_DENIED")
    ok(admin.delete("/api/v1/credentials/claude"))
    assert not claude()["ready"]
    (api.home / "keys" / "vault.key").unlink(missing_ok=True)


def test_the_provider_is_chosen_by_an_administrator(api, admin, arm):
    assert ok(admin.get("/api/v1/ai/settings"))["provider"] == "offline"
    refused(admin.put("/api/v1/ai/settings", json={"provider": "local", "local_url": "https://models.example.com/v1", "local_model": "m"}), 400, "ADDRESS_REFUSED")
    ok(admin.put("/api/v1/ai/settings", json={"provider": "local", "local_url": "http://127.0.0.1:9/v1", "local_model": "m", "share_picture": True}))
    sends = next(p["sends"] for p in ok(admin.get("/api/v1/ai/providers")) if p["name"] == "local")
    assert "camera picture" in sends
    refused(admin.post("/api/v1/ai/proposals", json={"device": arm, "text": "go home"}), 400, "PROVIDER_UNAVAILABLE")
    assert ok(admin.post("/api/v1/ai/proposals", json={"device": arm, "text": "go home", "provider": "offline"}), 201)["state"] == "ready"
    refused(api.client("operator").put("/api/v1/ai/settings", json={"provider": "offline"}), 403, "PERMISSION_DENIED")
    with raises("ADDRESS_REFUSED"):
        from yantra_ai.providers import create
        create("local", url="http://10.0.0.1.example.com/v1", model="m")
