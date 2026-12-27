"""Applications, the local registry, and the developer console."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from starlette.concurrency import run_in_threadpool
from yantrastack import packaging
from yantrastack.errors import YantraError

from .. import registry
from ..schemas import AppDetail, AppOut, Done, InstallApp, PackageOut, RunCode, StartApp
from ..web import Admin, Who
from .common import Shared
from .system import save

router = APIRouter(prefix="/api/v1", tags=["applications"])


def _args_in_order(folder: Path) -> list[str]:
    try:
        return list(packaging.read_manifest(folder).get("args", {}))
    except (YantraError, OSError):
        return []


@router.get("/apps", response_model=list[AppOut])
async def list_apps(who: Who, shared: Shared) -> Any:
    """Installed applications and whether they run."""
    return [a for a in await shared.edge.call(who, "apps.list") if not a["name"].startswith("console-")]


@router.get("/apps/registry", response_model=list[PackageOut])
async def list_packages(who: Who, shared: Shared) -> Any:
    """Applications that can be installed from this computer, without a network."""
    installed = {a["name"]: a["version"] for a in await shared.edge.call(who, "apps.list")}
    found = await run_in_threadpool(registry.packages, shared.settings.home)
    return [{**about, "installed_version": installed.get(about["name"])} for about, _ in found]


@router.post("/apps/packages", response_model=PackageOut, status_code=201)
async def upload_package(request: Request, who: Admin, shared: Shared) -> Any:
    """Add a signed .yapp file to the local registry. Send the file as the body of the request."""
    path = await save(request, shared.settings.home / "tmp", ".yapp")
    try:
        about = await run_in_threadpool(registry.add, shared.settings.home, path)
    finally:
        path.unlink(missing_ok=True)
    return {**about, "installed_version": None}


@router.post("/apps/{name}/install", response_model=AppOut, status_code=201)
def install_app(name: str, body: InstallApp, who: Admin, shared: Shared) -> Any:
    """Install a version from the registry of this computer, with the permissions that its manifest asks for."""
    with shared.edge.open(who) as runtime:
        return registry.install(shared.settings.home, runtime, name, body.version)


@router.get("/apps/{name}", response_model=AppDetail)
async def get_app(name: str, who: Who, shared: Shared) -> Any:
    """One application with its last runs and its installed versions."""
    app = await shared.edge.call(who, "apps.get", app=name)
    args = app["manifest"].get("args", {})  # the runtime sorts them by name; people see them as the author wrote them
    order = await run_in_threadpool(_args_in_order, Path(app["path"]))
    app["manifest"]["args"] = {k: args[k] for k in sorted(args, key=lambda k: order.index(k) if k in order else len(order))}
    runs = [{**r, "details": r["details"] or {}} for r in app["runs"]]  # empty until the run has ended
    return {**app, "runs": runs, "versions": await run_in_threadpool(packaging.versions, name, shared.settings.home)}


@router.delete("/apps/{name}")
def uninstall_app(name: str, who: Admin, shared: Shared, delete_data: bool = False) -> Done:
    """Its data stays on this computer unless `delete_data` is given."""
    with shared.edge.open(who) as runtime:
        packaging.uninstall(name, runtime, shared.settings.home, delete_data=delete_data)
    return Done(done=f"removed {name}")


@router.post("/apps/{name}/start", response_model=AppOut)
async def start_app(name: str, body: StartApp, who: Who, shared: Shared) -> Any:
    """Connect the device and start the application in its sandbox."""
    if body.device:  # applications cannot bring a device online themselves
        await shared.edge.call(who, "devices.connect", device=body.device)
    return await shared.edge.call(who, "apps.start", app=name, device=body.device, args=body.args)


@router.post("/apps/{name}/stop", response_model=AppOut)
async def stop_app(name: str, who: Who, shared: Shared) -> Any:
    """Ask the application to end. What it started is cancelled."""
    return await shared.edge.call(who, "apps.stop", app=name)


@router.post("/apps/{name}/rollback", response_model=AppOut)
def roll_back_app(name: str, who: Admin, shared: Shared) -> Any:
    """Go back to the version that was installed before."""
    with shared.edge.open(who) as runtime:
        return packaging.rollback(name, runtime, shared.settings.home)


@router.get("/apps/{name}/logs")
async def app_logs(name: str, who: Who, shared: Shared, limit: int = Query(200, ge=1, le=2000)) -> list[str]:
    """The newest lines that the application wrote."""
    return list(await shared.edge.call(who, "apps.logs", app=name, limit=limit))


@router.post("/console/run", response_model=AppOut, tags=["console"])
async def run_code(body: RunCode, who: Admin, shared: Shared) -> Any:
    """Run a Python program in the application sandbox, with the permissions you choose. One at a time per person."""
    manifest, folder = await run_in_threadpool(registry.write_console_app, shared.settings.home, who.user, body.code, body.permissions)
    if body.device:
        await shared.edge.call(who, "devices.connect", device=body.device)
    await shared.edge.call(who, "apps.install", name=manifest["name"], version=manifest["version"], path=str(folder), manifest=manifest)
    return await shared.edge.call(who, "apps.start", app=manifest["name"], device=body.device, args=body.args)
