"""The fleet: for people on the hub, and for the computers that report to it."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from .. import fleet
from ..access import AccessError
from ..schemas import (
    CollectCommands,
    CollectedCommands,
    Done,
    FleetCode,
    FleetCommandIn,
    FleetCommandOut,
    FleetOut,
    FleetReport,
    Joined,
    JoinFleet,
    Membership,
    NodeDetail,
    NodeSummary,
    Permit,
    Synced,
)
from ..web import Admin, Operator, Who
from .common import Shared
from .system import note

router = APIRouter(prefix="/api/v1/fleet", tags=["fleet"])


# --- For people ---

@router.get("", response_model=FleetOut)
def get_fleet(who: Who, shared: Shared) -> Any:
    """Which fleet this computer belongs to, and how others recognise it."""
    settings = shared.settings
    return {"membership": fleet.membership(settings.home), "certificate": fleet.own_certificate(settings.certificate), "reachable": settings.any_address or bool(settings.hosts - {"127.0.0.1", "localhost", "::1"})}


@router.put("/membership", response_model=Membership)
def permit_fleet(body: Permit, who: Admin, shared: Shared) -> Any:
    """What the fleet may do on this computer."""
    done = fleet.permit(shared.settings.home, body.allow)
    note(shared, who, "fleet.allow", done["hub"], {"allow": body.allow})
    return done


@router.delete("/membership")
def leave_fleet(who: Admin, shared: Shared) -> Done:
    """Stop reporting to the hub. It works without the hub, too."""
    done = fleet.leave(shared.settings.home)
    note(shared, who, "fleet.leave", done["left"])
    return Done(done=f"left {done['left']}")


@router.post("/codes", response_model=FleetCode, status_code=201)
def create_fleet_code(who: Admin, shared: Shared) -> Any:
    """A code with which one computer can join within 15 minutes."""
    return shared.hub.create_code(who.actor)


@router.get("/nodes", response_model=list[NodeSummary])
def list_nodes(who: Who, shared: Shared) -> Any:
    """The computers of this fleet, and when each was last heard."""
    rows = shared.hub.nodes()
    for row in rows:
        if row["local"]:
            row["problem"] = shared.mirror.behind
    return rows


@router.get("/nodes/{node}", response_model=NodeDetail)
def get_node(node: str, who: Who, shared: Shared) -> Any:
    """The last reported state of a computer, and its newest tasks, events and commands."""
    return shared.hub.node(node)


@router.delete("/nodes/{node}")
async def remove_node(node: str, who: Admin, shared: Shared) -> Done:
    """The computer is no longer accepted. What it reported stays in the history."""
    name = await asyncio.to_thread(shared.hub.remove, node, who.actor)
    shared.hub.ring(node)
    return Done(done=f"removed {name}")


@router.post("/nodes/{node}/commands", response_model=FleetCommandOut, status_code=201)
async def send_fleet_command(node: str, body: FleetCommandIn, who: Operator, shared: Shared) -> Any:
    """Ask a computer to do something its owner allows. It collects the command itself, usually at once. This is not an emergency stop."""
    made = await asyncio.to_thread(shared.hub.command, who, node, body.method, body.params, body.lasts_s)
    shared.hub.ring(node)
    return made


# --- For members ---

@router.post("/join", response_model=Joined, status_code=201)
def join_fleet(body: JoinFleet, request: Request, shared: Shared) -> Any:
    """With a code that a person got from this fleet."""
    if not shared.limits["login"].allow(request.client.host if request.client else ""):
        raise AccessError("RATE_LIMITED", "Too many attempts. Wait a minute.")
    return shared.hub.join(body.code, body.name, body.public_key, body.platform, body.version, body.allow)


async def member(request: Request, shared: Shared) -> str:
    """The computer that signed this request."""
    get = request.headers.get
    return str(await asyncio.to_thread(shared.hub.authenticate, get("x-yantra-node", ""), get("x-yantra-time", ""), get("x-yantra-signature", ""), request.url.path, await request.body()))


Member = Annotated[str, Depends(member)]


@router.post("/sync", response_model=Synced)
async def report_to_fleet(body: FleetReport, node: Member, shared: Shared) -> Any:
    """What is new on a member. The reply says up to where its journal has arrived."""
    return await asyncio.to_thread(shared.hub.sync, node, {k: v for k, v in body.model_dump().items() if v is not None})


@router.post("/commands", response_model=CollectedCommands)
async def collect_fleet_commands(body: CollectCommands, node: Member, shared: Shared) -> Any:
    """Hands every command out once. Waits for one if there is none yet."""
    return await shared.hub.collect(node, [r.model_dump() for r in body.results], body.wait_s)


@router.post("/leave")
async def member_leaves(node: Member, shared: Shared) -> Done:
    """Sent by a computer that no longer wants to report here."""
    name = await asyncio.to_thread(shared.hub.remove, node, "member")
    return Done(done=f"removed {name}")
