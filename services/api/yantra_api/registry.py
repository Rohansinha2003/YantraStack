"""The local application registry: packages in <home>/registry, and the ones that come with YantraStack."""

from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from yantrastack import packaging
from yantrastack.client import Runtime
from yantrastack.errors import YantraError
from yantrastack.paths import root

Json = dict[str, Any]


def _about(manifest: Json, source: str, signed_by: str | None) -> Json:
    return {"name": manifest["name"], "version": manifest["version"], "title": manifest.get("title", manifest["name"]), "description": manifest.get("description", ""), "publisher": manifest["publisher"],
            "permissions": manifest.get("permissions", []), "requires": manifest.get("requires", {}), "source": source, "signed_by": signed_by}


def _bundled() -> list[tuple[Json, Path]]:
    """Folders in a source checkout, signed packages in a release."""
    out = []
    folders = root() / "examples" / "apps"
    for path in sorted(folders.iterdir()) if folders.is_dir() else []:
        if (path / "yantra.yaml").exists():
            out.append((_about(packaging.read_manifest(path), "bundled", "this computer"), path))
    for path in sorted((root() / "share" / "apps").glob("*.yapp")):
        out.append((_package(path, "bundled"), path))
    return out


def _package(path: Path, source: str) -> Json:
    checked = packaging.check(path, allow_unsigned=True)
    return _about(checked.manifest, source, checked.signed_by)


def packages(home: Path) -> list[tuple[Json, Path]]:
    out = _bundled()
    for path in sorted((home / "registry").glob("*.yapp")):
        try:
            out.append((_package(path, "registry"), path))
        except YantraError:
            continue  # damaged, or signed by a key that is no longer trusted
    return sorted(out, key=lambda e: (e[0]["name"], [-v for v in packaging.version_tuple(e[0]["version"])]))


def find(home: Path, name: str, version: str | None) -> tuple[Json, Path]:
    for about, path in packages(home):
        if about["name"] == name and version in (None, about["version"]):
            return about, path
    raise YantraError("UNKNOWN_PACKAGE", f"There is no package called {name}{f' {version}' if version else ''} in the registry.")


def add(home: Path, upload: Path) -> Json:
    """Keep an uploaded package. Its signature must come from a trusted key."""
    checked = packaging.check(upload, home)
    folder = home / "registry"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / f"{checked.name}-{checked.version}.yapp"
    if target.exists() and packaging.check(target, home, allow_unsigned=True).files != checked.files:
        raise YantraError("VERSION_EXISTS", f"{checked.name} {checked.version} is already in the registry with other contents. A changed package needs a new version.")
    shutil.copyfile(upload, target)
    return _package(target, "registry")


def install(home: Path, runtime: Runtime, name: str, version: str | None) -> Json:
    _, path = find(home, name, version)
    if path.is_dir():
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            return packaging.install(packaging.build(path, Path(tmp) / "package.yapp", packaging.load_key("developer", home)), runtime, home)
    return packaging.install(path, runtime, home)


def readme(path: Path) -> str:
    if path.is_dir():
        return (path / "README.md").read_text() if (path / "README.md").exists() else ""
    with zipfile.ZipFile(path) as z:
        return z.read("README.md").decode() if "README.md" in z.namelist() else ""


def write_console_app(home: Path, user: str, code: str, permissions: list[str]) -> tuple[Json, Path]:
    """Code from Studio's editor becomes an application like any other, with the same sandbox and limits."""
    name = f"console-{user}"[:62].rstrip("-._").replace(".", "-").replace("_", "-")
    folder = home / "console" / name
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    manifest: Json = {"schema": "yantra.app/v1", "name": name, "version": "1.0.0", "title": "Developer console", "description": f"Code run by {user} in the developer console.", "publisher": user, "runtime": "python",
                      "entrypoint": "main.py", "permissions": permissions, "resources": {"memory_mb": 512, "cpu_seconds": 600}}
    (folder / "yantra.yaml").write_text(json.dumps(manifest, indent=2))  # JSON is valid YAML
    (folder / "main.py").write_text(code)
    return packaging.read_manifest(folder), folder
