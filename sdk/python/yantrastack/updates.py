"""Signed releases, installed side by side so that a bad one can be undone.

    /opt/yantrastack/releases/0.3.0/   bin, drivers, studio, wheels, python (its own environment)
    /opt/yantrastack/releases/0.4.0/
    /opt/yantrastack/current  -> releases/0.4.0      (switched in one step)
    /opt/yantrastack/previous -> releases/0.3.0

An update file (.yup) holds release.tar.gz, MANIFEST.json and SIGNATURE.json. Only a key in
keys/trusted whose name starts with "release" may sign one.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import packaging
from .client import home_dir
from .errors import YantraError
from .paths import is_checkout, root


class UpdateError(YantraError):
    """An update was refused or did not work."""


def target_name() -> str:
    machine = {"aarch64": "arm64", "arm64": "arm64", "amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
    return f"{'macos' if sys.platform == 'darwin' else 'linux'}-{machine}"


def _python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def prefix() -> Path:
    if is_checkout():
        raise UpdateError("SOURCE_CHECKOUT", "This is a source checkout. Update it with git, then run: make build")
    return root().resolve().parent.parent


def pack(archive: Path, version: str, output: Path, key: str, *, target: str = "", python: str = "") -> Path:
    data = archive.read_bytes()
    manifest = json.dumps({"schema": "yantra.release/v1", "version": version, "target": target or target_name(), "python": python or _python(), "sha256": hashlib.sha256(data).hexdigest()}, sort_keys=True).encode()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as z:
        for name, content in (("MANIFEST.json", manifest), ("SIGNATURE.json", json.dumps(packaging.sign(manifest, packaging.load_key(key))).encode()), ("release.tar.gz", data)):
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), content)
    return output


def check(path: Path, home: Path | None = None) -> tuple[dict[str, Any], bytes]:
    try:
        with zipfile.ZipFile(path) as z:
            raw, signature, data = z.read("MANIFEST.json"), json.loads(z.read("SIGNATURE.json")), z.read("release.tar.gz")
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise UpdateError("INVALID_UPDATE", f"{path} is not a YantraStack update: {exc}") from None
    signer = packaging.verify_signature(raw, signature, home)
    if not signer.startswith("release"):
        raise UpdateError("UNTRUSTED_PUBLISHER", f"The key {signer} may sign applications but not system updates.")
    info = json.loads(raw)
    if hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise UpdateError("INVALID_UPDATE", "The update was damaged or changed after it was signed.")
    if info["target"] != target_name():
        raise UpdateError("WRONG_TARGET", f"This update is for {info['target']}, but this computer is {target_name()}.")
    if info["python"] != _python():
        raise UpdateError("WRONG_TARGET", f"This update needs Python {info['python']}, and this computer uses {_python()}.")
    return info, data


def switch(link: Path, target: Path) -> None:
    """Point a symbolic link somewhere else without a moment in which it does not exist."""
    temporary = link.with_name(f".{link.name}.new")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(os.path.relpath(target, link.parent))
    temporary.replace(link)


def prepare(release: Path) -> None:
    """Create the release's own Python environment from the wheels it carries, without a network."""
    subprocess.run([sys.executable, "-m", "venv", str(release / "python")], check=True, capture_output=True)
    wheels = sorted(str(p) for p in (release / "wheels").glob("*.whl"))
    subprocess.run([str(release / "python/bin/python"), "-m", "pip", "install", "--quiet", "--no-index", "--no-deps", *wheels], check=True, capture_output=True)
    shutil.rmtree(release / "wheels")  # installed now, and more than 100 MB


def self_check(release: Path, version: str) -> None:
    for argv in ([release / "bin/yantrad", "--version"], [release / "python/bin/python", "-m", "yantrastack.cli.main", "version"]):
        done = subprocess.run(list(map(str, argv)), capture_output=True, text=True, timeout=60, env={**os.environ, "YANTRA_ROOT": str(release)})
        if done.returncode or version not in done.stdout:
            raise UpdateError("SELF_CHECK_FAILED", f"The new release does not work on this computer: {(done.stderr or done.stdout).strip()[-300:]}")


def install(path: Path, *, base: Path | None = None, home: Path | None = None, prepare_release: Callable[[Path], None] = prepare, before_switch: Callable[[], None] | None = None) -> dict[str, Any]:
    """Unpack next to the current release, test it, then switch. The current one is untouched until the switch.

    Whoever gives ``before_switch`` checks afterwards whether the new release works, and calls ``tidy`` then."""
    base, home = base or prefix(), home or home_dir()
    info, data = check(path, home)
    version = info["version"]
    current = base / "current"
    now = current.resolve().name if current.exists() else "0.0.0"
    if packaging.version_tuple(version) < packaging.version_tuple(now):
        raise UpdateError("OLDER_VERSION", f"Version {version} is older than {now}. To go back, use: yantra update rollback")
    if version == now:
        raise UpdateError("SAME_VERSION", f"Version {version} is already installed.")
    release = base / "releases" / version
    release.parent.mkdir(parents=True, exist_ok=True)
    if (base / "previous").exists() and (base / "previous").resolve() == release.resolve():
        (base / "previous").unlink()  # it is about to be replaced, so for a while there is nothing to go back to
    if release.exists():
        shutil.rmtree(release)  # left over from an update that did not finish
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(release, filter="data")  # refuses links and paths that leave the folder
        prepare_release(release)
        self_check(release, version)
    except (tarfile.TarError, subprocess.SubprocessError, OSError, UpdateError) as exc:
        shutil.rmtree(release, ignore_errors=True)
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError("SELF_CHECK_FAILED", f"The new release could not be set up: {exc}") from None
    os.sync()  # if the power fails after the switch, everything that it points to has to be on the disk
    if before_switch:
        before_switch()
    if current.exists():
        switch(base / "previous", current.resolve())
    switch(current, release)
    if not before_switch:
        tidy(base)
    return {"version": version, "previous": now, "path": str(release)}


def tidy(base: Path | None = None) -> None:
    """Keep only the two releases that can be switched between."""
    base = base or prefix()
    kept = [(base / name).resolve() for name in ("current", "previous") if (base / name).exists()]
    for old in (base / "releases").iterdir():
        if kept and old.resolve() not in kept:
            shutil.rmtree(old, ignore_errors=True)


def state(base: Path | None = None) -> dict[str, Any]:
    """The release in use, and the one that can be gone back to."""
    base = base or prefix()
    return {name: (base / name).resolve().name if (base / name).exists() else None for name in ("current", "previous")}


def rollback(base: Path | None = None, *, before_switch: Callable[[], None] | None = None) -> dict[str, Any]:
    base = base or prefix()
    current, previous = base / "current", base / "previous"
    if not previous.exists():
        raise UpdateError("NO_OLDER_VERSION", "There is no previous release to go back to.")
    here, there = current.resolve(), previous.resolve()
    if before_switch:
        before_switch()
    switch(current, there)
    switch(previous, here)
    return {"version": there.name, "previous": here.name}
