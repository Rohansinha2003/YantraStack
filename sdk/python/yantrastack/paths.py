"""Finds the parts of an installation: a source checkout, or a release folder with bin/ and drivers/."""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

from .errors import YantraError


def root() -> Path:
    if configured := os.environ.get("YANTRA_ROOT"):
        return Path(configured)
    here = Path(__file__).resolve()
    checkout = here.parents[3]
    if (checkout / "core").is_dir() and (checkout / "drivers").is_dir():
        return checkout
    return Path(sys.prefix).parent  # a release keeps its Python environment in <release>/python


def for_apps() -> list[str]:
    """What a sandboxed application may read: Python itself, the SDK, and the vision library."""
    python = [sys.base_prefix]
    if sys.base_prefix in ("/usr", "/usr/local"):  # the Python of the system: only itself, not every program next to it
        python, link = [], Path(sys.executable)
        while link.is_symlink():
            link = link.parent / link.readlink()
            if not link.is_relative_to(sys.prefix):
                python.append(str(link))
    packages = [importlib.util.find_spec(name) for name in ("yantrastack", "yantra_ai")]
    return [sys.prefix, *python, *(str(Path(place)) for spec in packages if spec for place in spec.submodule_search_locations or [])]


def python() -> str:
    """The Python that drivers and applications run with. For a release it is named so that it stays right after an update."""
    release = root().resolve()
    return sys.executable if is_checkout() or release.parent.name != "releases" else str(release.parent.parent / "current/python/bin/python")


def is_checkout() -> bool:
    return (root() / "core" / "runtime").is_dir()


def find_binary(name: str) -> Path:
    r = root()
    places = [os.environ.get(name.upper().replace("-", "_")), r / "bin" / name, r / "build/release" / name, r / "build/release/firmware/host" / name,
              r / "build/debug" / name, r / "build/debug/firmware/host" / name, shutil.which(name)]
    for place in places:
        if place and os.access(place, os.X_OK) and Path(place).is_file():
            return Path(place)
    raise YantraError("NOT_BUILT", f"{name} was not found. Build it with: make build")
