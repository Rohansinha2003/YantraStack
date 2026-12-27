"""Backups of a YantraStack folder: settings, history, applications and their data.

Signing keys and access tokens are left out, so a backup file cannot be used to sign software or
to take control. Restoring keeps a copy of what it replaces.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from . import __version__
from .errors import YantraError

DATABASES = ("journal.db", "central.db")
FOLDERS = ("apps", "app-data", "drivers", "registry", "keys/trusted")
FORMAT = "yantra.backup/v1"


class BackupError(YantraError):
    pass


def folder(home: Path) -> Path:
    path = home / "backups"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def create(home: Path, reason: str = "manual") -> Path:
    """Write a consistent backup. The runtime may keep running."""
    target = folder(home) / f"{time.strftime('%Y%m%d-%H%M%S')}-{re.sub('[^a-z0-9]+', '-', reason.lower())[:30]}.zip"
    entries: dict[str, str] = {}
    partial = target.with_suffix(".partial")
    with os.fdopen(os.open(partial, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600), "w+b") as raw, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
        def add(name: str, data: bytes) -> None:
            entries[name] = hashlib.sha256(data).hexdigest()
            z.writestr(name, data)
        for name in DATABASES:
            if (home / name).exists():
                add(name, _snapshot(home / name))
        if (home / "config.json").exists():
            add("config.json", (home / "config.json").read_bytes())
        for sub in FOLDERS:
            for path in sorted((home / sub).rglob("*")) if (home / sub).is_dir() else []:
                if path.is_file() and not path.is_symlink():
                    add(path.relative_to(home).as_posix(), path.read_bytes())
        links = {p.relative_to(home).as_posix(): os.readlink(p) for sub in FOLDERS if (home / sub).is_dir() for p in (home / sub).rglob("*") if p.is_symlink()}
        z.writestr("BACKUP.json", json.dumps({"schema": FORMAT, "version": __version__, "created_at": int(time.time() * 1000), "reason": reason, "files": entries, "links": links}, indent=2))
    partial.rename(target)
    os.sync()  # a backup that is announced is on the disk
    return target


def _snapshot(path: Path) -> bytes:
    """A complete copy of a database that may be in use."""
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        copy = Path(tmp) / "copy.db"
        source, target = sqlite3.connect(f"file:{path}?mode=ro", uri=True), sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        return copy.read_bytes()


def check(path: Path) -> dict[str, Any]:
    """Read a backup completely and compare every file with its checksum."""
    try:
        with zipfile.ZipFile(path) as z:
            info: dict[str, Any] = json.loads(z.read("BACKUP.json"))
            if info.get("schema") != FORMAT:
                raise BackupError("INVALID_BACKUP", f"{path.name} has the format {info.get('schema')}, which this version cannot read.")
            if set(z.namelist()) != {*info["files"], "BACKUP.json"}:
                raise BackupError("INVALID_BACKUP", f"{path.name} does not hold the files it lists.")
            for name, digest in info["files"].items():
                if not _allowed(name) or hashlib.sha256(z.read(name)).hexdigest() != digest:
                    raise BackupError("INVALID_BACKUP", f"{name} in {path.name} is damaged or does not belong in a backup.")
            for name, points_to in info["links"].items():
                inside = os.path.normpath(os.path.join(os.path.dirname(name), points_to))
                if not _allowed(name) or os.path.isabs(points_to) or not _allowed(inside + "/x"):
                    raise BackupError("INVALID_BACKUP", f"{name} in {path.name} points outside the folder.")
    except (OSError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise BackupError("INVALID_BACKUP", f"{path.name} is not a complete backup: {exc}") from None
    return info


def _allowed(name: str) -> bool:
    parts = name.split("/")
    return ".." not in parts and "" not in parts and (name in (*DATABASES, "config.json") or any(name.startswith(f + "/") for f in FOLDERS))


def listing(home: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(folder(home).glob("*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(path) as z:
                info = json.loads(z.read("BACKUP.json"))
            out.append({"name": path.name, "size_bytes": path.stat().st_size, "created_at": info["created_at"], "reason": info["reason"], "version": info["version"]})
        except (OSError, zipfile.BadZipFile, KeyError, ValueError):
            out.append({"name": path.name, "size_bytes": path.stat().st_size, "created_at": int(path.stat().st_mtime * 1000), "reason": "unreadable", "version": ""})
    return out


def find(home: Path, name: str) -> Path:
    path = folder(home) / name
    if "/" in name or not name.endswith(".zip") or not path.is_file():
        raise BackupError("UNKNOWN_BACKUP", f"There is no backup called {name}.")
    return path


def restore(home: Path, path: Path) -> dict[str, Any]:
    """Put a backup back. The runtime must be stopped. Physical motion stays off afterwards."""
    from .cli import service

    if service.is_running(home):
        raise BackupError("RUNTIME_RUNNING", "Stop the runtime first: yantra stop")
    info = check(path)
    before = create(home, "before restore")
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        new = Path(tmp)
        with zipfile.ZipFile(path) as z:
            for name in info["files"]:
                target = new / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(name))
        for name, points_to in info["links"].items():
            (new / name).parent.mkdir(parents=True, exist_ok=True)
            (new / name).symlink_to(points_to)
        if (new / "config.json").exists():  # an old backup must not switch physical motion back on
            config = json.loads((new / "config.json").read_text())
            config.pop("safety.allow_physical_motion", None)
            (new / "config.json").write_text(json.dumps(config, indent=2) + "\n")
        for name in (*DATABASES, "config.json"):
            if (new / name).exists():
                for extra in ("-wal", "-shm"):
                    (home / (name + extra)).unlink(missing_ok=True)
                os.replace(new / name, home / name)
                (home / name).chmod(0o600)
        for sub in FOLDERS:
            if (home / sub).exists():
                shutil.rmtree(home / sub)
            if (new / sub).exists():
                (home / sub).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(new / sub, home / sub)
    os.sync()
    return {"restored": path.name, "from_version": info["version"], "replaced_state_saved_as": before.name}


def digest_of(path: Path) -> str:
    h = hashlib.sha256()
    with io.BufferedReader(io.FileIO(path)) as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()
