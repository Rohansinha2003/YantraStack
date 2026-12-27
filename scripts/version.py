#!/usr/bin/env python3
"""The version of YantraStack is written in several places, because each tool reads its own. This keeps them the same.

    scripts/version.py          say whether every place names the same version
    scripts/version.py 0.4.0    write a new version everywhere

"min_runtime" in the drivers is not the version: it says which runtime a driver needs at least, and stays.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUMBER = r"\d+\.\d+\.\d+(?:-[0-9a-z.]+)?"
PLACES: list[tuple[str, str]] = [  # file (or pattern), and what stands in front of the version
    ("pyproject.toml", r'^version = "'),
    ("CMakeLists.txt", r"project\(YantraStack VERSION "),
    ("core/runtime/base.hpp", r'kVersion = "'),
    ("firmware/shared/ymp.h", r'#define YMP_FIRMWARE "'),
    ("sdk/python/yantrastack/__init__.py", r'__version__ = "'),
    ("sdk/cpp/CMakeLists.txt", r"project\(YantraSDK VERSION "),
    ("sdk/cpp/package.xml", r"<version>"),
    ("robotics/ros2/src/*/package.xml", r"<version>"),
    ("sdk/typescript/package.json", r'^  "version": "'),
    ("apps/studio/package.json", r'^  "version": "'),
    ("package-lock.json", r'^    "(?:sdk/typescript|apps/studio)": \{\n      "name": "[^"]+",\n      "version": "'),
    ("README.md", r"This is version "),
]


def found() -> list[tuple[Path, str]]:
    """Every place and the version it names."""
    out = []
    for pattern, before in PLACES:
        files = sorted(ROOT.glob(pattern))
        if not files:
            raise SystemExit(f"{pattern} does not exist.")
        for path in files:
            versions = re.findall(f"(?:{before})({NUMBER})", path.read_text(), re.M)
            if not versions:
                raise SystemExit(f"{path.relative_to(ROOT)} names no version after {before!r}.")
            out += [(path, v) for v in versions]
    return out


def write(new: str) -> int:
    if not re.fullmatch(NUMBER, new):
        raise SystemExit(f"{new} is not a version such as 0.4.0.")
    changed = 0
    for pattern, before in PLACES:
        for path in sorted(ROOT.glob(pattern)):
            text, n = re.subn(f"({before}){NUMBER}", rf"\g<1>{new}", path.read_text(), flags=re.M)
            path.write_text(text)
            changed += n
    return changed


if __name__ == "__main__":
    found()  # refuses before anything is written
    if len(sys.argv) > 1:
        print(f"Wrote {sys.argv[1]} in {write(sys.argv[1])} places. Next: CHANGELOG.md, and scripts/generate.sh")
    versions = {v for _, v in found()}
    for path, version in found() if len(versions) > 1 else []:
        print(f"{version}  {path.relative_to(ROOT)}")
    if len(versions) > 1:
        raise SystemExit("These places do not agree.")
    print(f"Version {versions.pop()}")
