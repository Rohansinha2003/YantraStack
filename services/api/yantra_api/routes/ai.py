"""Requests in words, what the camera sees, and the models on this computer."""

from __future__ import annotations

import base64
import importlib.util
import os
import threading
import time
from pathlib import Path
from typing import Any

import cv2
from fastapi import APIRouter, Query, Request
from sqlalchemy import delete, select
from starlette.concurrency import run_in_threadpool
from yantra_ai.assistant import Assistant, Proposal, Store
from yantra_ai.classify import classify
from yantra_ai.models import devices
from yantra_ai.providers import create
from yantra_ai.tracking import Tracker
from yantra_ai.vision import detect, grab
from yantrastack.errors import YantraError
from yantrastack.robot import Robot

from ..access import Identity
from ..models import AiModel, Configuration, Credential, now
from ..schemas import (
    AiHardware,
    AiSettings,
    Benchmark,
    BenchmarkOut,
    CredentialOut,
    Decide,
    Done,
    ModelOut,
    NewProposal,
    ProposalOut,
    ProviderOut,
    Secret,
    SeenOut,
    TracksOut,
)
from ..web import Admin, Operator, Who
from .common import Shared
from .system import note, save

router = APIRouter(prefix="/api/v1", tags=["ai"])
SECRETS = {"claude": "API key for Claude"}


# --- Who interprets requests ---

def settings(shared: Any) -> AiSettings:
    with shared.db.session() as s:
        row = s.scalar(select(Configuration).where(Configuration.scope == "service", Configuration.key == "ai"))
        return AiSettings(**(row.value if row else {}))


def provider(shared: Any, name: str = "") -> Any:
    chosen = settings(shared)
    name = name or chosen.provider
    options: dict[str, Any] = {"share_picture": chosen.share_picture}
    if name == "claude":
        with shared.db.session() as s:
            options |= {"api_key": shared.vault.load(s, "claude"), "model": chosen.claude_model}
    elif name == "local":
        options |= {"url": chosen.local_url, "model": chosen.local_model}
    return create(name, **options)


@router.get("/ai/providers", response_model=list[ProviderOut])
def list_providers(who: Who, shared: Shared) -> Any:
    """Who can turn words into steps, and what each one is told."""
    chosen = settings(shared)
    with shared.db.session() as s:
        stored = s.scalar(select(Credential.id).where(Credential.name == "claude")) is not None
    installed = importlib.util.find_spec("anthropic") is not None
    key = stored or bool(os.environ.get("ANTHROPIC_API_KEY"))
    told = "your words, the names, sizes and positions of the objects, the places, and sensor values" + (", and the camera picture" if chosen.share_picture else "")
    return [
        {"name": "offline", "title": "Rules on this computer", "ready": True, "note": "Understands short English requests. Asks when it is not sure.", "sends": "Nothing leaves this computer."},
        {"name": "claude", "title": "Claude", "ready": installed and key, "sends": f"Anthropic receives {told}.",
         "note": f"Uses {chosen.claude_model}." if installed and key else "Store an API key to use it." if installed else "Needs an extra package: uv pip install 'yantrastack[claude]'"},
        {"name": "local", "title": "Model server in this network", "ready": bool(chosen.local_model), "sends": f"The server at {chosen.local_url} receives {told}.", "note": f"Uses {chosen.local_model}." if chosen.local_model else "Enter the address and the name of a model."}]


@router.get("/ai/settings", response_model=AiSettings)
def get_ai_settings(who: Who, shared: Shared) -> Any:
    """Who interprets requests in words, and with which model."""
    return settings(shared)


@router.put("/ai/settings", response_model=AiSettings)
def change_ai_settings(body: AiSettings, who: Admin, shared: Shared) -> Any:
    """A model server must be in this network. Interpreters outside this computer only get what `GET /ai/providers` says."""
    if body.provider == "local" or body.local_model:
        create("local", url=body.local_url, model=body.local_model or "?")  # refuses addresses outside this network
    with shared.db.session() as s:
        row = s.scalar(select(Configuration).where(Configuration.scope == "service", Configuration.key == "ai"))
        if row is None:
            s.add(Configuration(scope="service", key="ai", value=body.model_dump(), updated_by=who.actor))
        else:
            row.value, row.updated_by, row.updated_at = body.model_dump(), who.actor, now()
    note(shared, who, "ai.settings", body.provider, body.model_dump())
    return body


@router.get("/credentials", tags=["ai"], response_model=list[CredentialOut])
def list_credentials(who: Admin, shared: Shared) -> Any:
    """Which secrets are stored. Their values are never given out."""
    with shared.db.session() as s:
        stored = {c.name: c for c in s.scalars(select(Credential))}
    return [{"name": n, "title": t, "stored": n in stored, "stored_by": stored[n].created_by if n in stored else None, "stored_at": stored[n].created_at if n in stored else None} for n, t in SECRETS.items()]


@router.put("/credentials/{name}", tags=["ai"])
def store_credential(name: str, body: Secret, who: Admin, shared: Shared) -> Done:
    """Encrypt and keep a secret for an outside service."""
    if name not in SECRETS:
        raise YantraError("UNKNOWN_CREDENTIAL", f"There is no use for a credential called {name[:40]}.")
    with shared.db.session() as s:
        shared.vault.save(s, name, body.secret.strip(), who.actor)
    note(shared, who, "credentials.store", name)
    return Done(done=f"stored {name}")


@router.delete("/credentials/{name}", tags=["ai"])
def delete_credential(name: str, who: Admin, shared: Shared) -> Done:
    """The service that needed it cannot be used until there is a new one."""
    with shared.db.session() as s:
        s.execute(delete(Credential).where(Credential.name == name))
    note(shared, who, "credentials.delete", name)
    return Done(done=f"deleted {name}")


# --- Requests in words ---

@router.post("/ai/proposals", response_model=ProposalOut, status_code=201)
def make_proposal(body: NewProposal, who: Operator, shared: Shared) -> Any:
    """Interpret a request, let the device check it, and rehearse it on a copy of the simulation. Nothing moves."""
    with shared.edge.open(who) as runtime:
        p = Assistant(shared.settings.home, provider(shared, body.provider)).propose(Robot.connect(body.device, runtime), body.text, who.actor)
    note(shared, who, "ai.propose", body.device, {"proposal": p.id, "text": p.text, "provider": p.provider, "state": p.state})
    return p.to_json()


@router.get("/ai/proposals", response_model=list[ProposalOut])
def list_proposals(who: Who, shared: Shared, limit: int = Query(50, ge=1, le=200)) -> Any:
    """Requests in words and what became of them, newest first."""
    return [p.to_json() for p in Store(shared.settings.home).recent(limit)]


@router.get("/ai/proposals/{proposal}", response_model=ProposalOut)
def get_proposal(proposal: str, who: Who, shared: Shared) -> Any:
    """One proposal with its steps, checks, rehearsal and report."""
    return Store(shared.settings.home).load(proposal).to_json()


@router.post("/ai/proposals/{proposal}/run", response_model=ProposalOut, status_code=202)
def run_proposal(proposal: str, body: Decide, who: Operator, shared: Shared) -> Any:
    """Approve a proposal in your name and start it. Each step still passes every check of the runtime."""
    assistant = Assistant(shared.settings.home)
    p = assistant.approve(proposal, who.actor, simulation=body.simulation)
    note(shared, who, "ai.approve", p.device, {"proposal": p.id, "steps": [s.text for s in p.steps], "simulation": body.simulation})
    threading.Thread(target=_run, args=(shared, assistant, p, who), name=f"proposal-{p.id}", daemon=True).start()
    return Store(shared.settings.home).load(p.id).to_json()


def _run(shared: Any, assistant: Assistant, p: Proposal, who: Identity) -> None:
    try:
        with shared.edge.open(who) as runtime:
            assistant.run(p, Robot.connect(p.device, runtime))
    except YantraError as exc:  # the runtime is gone
        p.state, p.message, p.finished_at = "failed", exc.message, int(time.time() * 1000)
        assistant.store.save(p)


@router.post("/ai/proposals/{proposal}/reject", response_model=ProposalOut)
def reject_proposal(proposal: str, who: Operator, shared: Shared) -> Any:
    """Decide against a proposal. Nothing moves."""
    p = Assistant(shared.settings.home).reject(proposal, who.actor)
    note(shared, who, "ai.reject", p.device, {"proposal": p.id})
    return p.to_json()


# --- Seeing ---

def _robot(shared: Any, runtime: Any, device: str) -> Robot:
    robot = Robot(runtime, runtime.call("devices.get", device=device))
    if "Camera" not in robot.interfaces:
        raise YantraError("NOT_SUPPORTED", f"{device} has no camera.")
    return robot


@router.get("/ai/see", response_model=SeenOut)
def see(who: Who, shared: Shared, device: str, camera: str = "", model: str = "") -> Any:
    """Take a picture and find coloured objects in it, if the camera measures distance. With `model`, a network gives a second opinion on each shape."""
    with shared.edge.open(who) as runtime:
        frame = grab(_robot(shared, runtime, device), camera)
    begin = time.perf_counter()
    found = detect(frame) if frame.depth is not None else []
    detecting = time.perf_counter()
    second = classify(shared.models.load(model), frame.bgr, found) if model else []
    done = time.perf_counter()
    return {"device": device, "camera": frame.camera, "simulated": frame.simulated, "depth": frame.depth is not None, "width": frame.bgr.shape[1], "height": frame.bgr.shape[0],
            "image": base64.b64encode(cv2.imencode(".jpg", frame.bgr, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()).decode(),
            "objects": [{**d.to_json(), "model_says": second[i][0] if second else None, "model_score": round(second[i][1], 3) if second else None} for i, d in enumerate(found)],
            "detect_ms": round((detecting - begin) * 1000, 2), "classify_ms": round((done - detecting) * 1000, 2) if model else None}


@router.get("/ai/track", response_model=TracksOut)
def track(who: Who, shared: Shared, device: str, camera: str = "") -> Any:
    """Ask again and again to follow objects: each keeps its number while you do. Forgotten after 30 s without a question."""
    with shared.edge.open(who) as runtime:
        frame = grab(_robot(shared, runtime, device), camera)
    found = detect(frame)
    with shared.tracking:
        for key, (_, asked) in list(shared.trackers.items()):
            if time.monotonic() - asked > 30:
                del shared.trackers[key]
        tracker = shared.trackers.get((who.token_id, device, camera), (Tracker(), 0))[0]
        shared.trackers[(who.token_id, device, camera)] = (tracker, time.monotonic())
        return {"device": device, "camera": frame.camera, "simulated": frame.simulated, "time_s": frame.time_s, "tracks": [t.to_json() for t in tracker.update(found, frame.time_s)]}


# --- Models ---

@router.get("/ai/models", response_model=list[ModelOut])
def list_models(who: Who, shared: Shared) -> Any:
    """Models on this computer, with their purpose, origin and measurements."""
    return [e.to_json() for e in shared.models.list()]


@router.get("/ai/hardware", response_model=AiHardware)
def ai_hardware(who: Who) -> Any:
    """What models can run on here."""
    return devices()


@router.post("/ai/models", response_model=ModelOut, status_code=201)
async def upload_model(request: Request, who: Admin, shared: Shared) -> Any:
    """Keep a signed .ymodel file. Send the file as the body of the request."""
    path = await save(request, shared.settings.home / "tmp", ".ymodel")
    try:
        return (await run_in_threadpool(_add, shared, who, path)).to_json()
    finally:
        path.unlink(missing_ok=True)


def _add(shared: Any, who: Identity, path: Path) -> Any:
    entry = shared.models.add(path)
    with shared.db.session() as s:
        if s.scalar(select(AiModel).where(AiModel.name == entry.name, AiModel.version == entry.version)) is None:
            s.add(AiModel(name=entry.name, version=entry.version, task=entry.about["task"], format="onnx", sha256=entry.about["sha256"], size_bytes=entry.to_json()["bytes"], license=entry.about["license"], manifest=entry.about))
    note(shared, who, "ai.model.add", f"{entry.name} {entry.version}")
    return entry


@router.delete("/ai/models/{name}/{version}")
def remove_model(name: str, version: str, who: Admin, shared: Shared) -> Done:
    """Only models that somebody added can be removed."""
    shared.models.remove(name, version)
    with shared.db.session() as s:
        s.execute(delete(AiModel).where(AiModel.name == name, AiModel.version == version))
    note(shared, who, "ai.model.remove", f"{name} {version}")
    return Done(done=f"removed {name} {version}")


@router.post("/ai/models/{name}/benchmark", response_model=BenchmarkOut)
def benchmark_model(name: str, body: Benchmark, who: Operator, shared: Shared) -> Any:
    """Measure how long the model takes for one picture on this computer, now."""
    return shared.models.load(name, body.version, body.device).benchmark(body.runs)

