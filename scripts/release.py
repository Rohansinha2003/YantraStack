"""Collects the parts of a release. Used by scripts/package.sh, which has built them before."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sdk/python"))

from yantrastack import __version__, packaging, updates  # noqa: E402

SKIP = {"__pycache__", ".DS_Store", ".pytest_cache", "node_modules"}
FOLDERS = {  # where it is here -> where it is in a release
    "drivers": "drivers", "apps/studio/out": "share/studio", "ai/model-registry": "ai/model-registry", "examples": "examples", "docs": "docs",
    "os/systemd": "share/system/systemd", "os/installation/files": "share/system/files",
}
FILES = {"os/recovery/guard": "share/system/guard", "os/recovery/recovery": "share/system/recovery", "os/installation/apply.sh": "share/system/apply.sh",
         "os/installation/install.sh": "install.sh", "LICENSE": "LICENSE", **{p.name: p.name for p in ROOT.glob("*.md")}}


def tags(target: str) -> list[str]:
    """Every platform tag of a wheel that runs on the target."""
    if target.startswith("macos"):
        return [f"macosx_{major}_0_{kind}" for major in range(11, 27) for kind in ("arm64", "universal2")]
    machine = {"linux-arm64": "aarch64", "linux-x86_64": "x86_64"}[target]
    return [*(f"manylinux_2_{minor}_{machine}" for minor in range(39, 4, -1)), f"manylinux2014_{machine}", f"linux_{machine}"]


def wheels(target: str, python: str) -> None:
    """Download exactly the locked packages, checked by their hashes, and build our own."""
    folder = ROOT / "build/wheels" / target
    folder.mkdir(parents=True, exist_ok=True)
    lock = ROOT / "os/images/locks" / f"{target.split('-')[0]}.txt"
    pip = shutil.which("uv")
    base = [pip, "tool", "run", "--quiet", "pip"] if pip else [sys.executable, "-m", "pip"]
    subprocess.run([*base, "download", "--quiet", "--disable-pip-version-check", "--no-deps", "--require-hashes", "--only-binary=:all:", "--python-version", python, "--implementation", "cp",
                    "--abi", f"cp{python.replace('.', '')}", "--abi", "abi3", "--abi", "none", *(f"--platform={t}" for t in tags(target)), "-r", str(lock), "-d", str(folder)], check=True, cwd=folder)
    for old in folder.glob("yantrastack-*.whl"):
        old.unlink()
    build = [pip, "build", "--quiet", "--wheel", "--out-dir"] if pip else [sys.executable, "-m", "pip", "wheel", "--quiet", "--no-deps", "-w"]
    subprocess.run([*build, str(folder), str(ROOT)], check=True, env={**os.environ, "SOURCE_DATE_EPOCH": str(when())})
    wanted = lock.read_text().count("==")
    found = [p for p in folder.glob("*.whl") if not p.name.startswith("yantrastack-")]
    if len(found) > wanted:  # left over from an older lock file
        names = {line.split("==")[0].lower().replace("-", "_") + "-" + line.split("==")[1].split()[0] for line in lock.read_text().splitlines() if "==" in line}
        for p in found:
            if "-".join(p.name.split("-")[:2]).lower() not in names:
                p.unlink()


def when() -> int:
    """The time written into the archive: that of the commit, so that building again gives the same file."""
    if given := os.environ.get("SOURCE_DATE_EPOCH"):
        return int(given)
    return int(subprocess.run(["git", "log", "-1", "--format=%ct"], capture_output=True, text=True, check=True, cwd=ROOT).stdout)


def collect(target: str) -> dict[str, tuple[bytes, int]]:
    """Path in the release -> content and mode."""
    out: dict[str, tuple[bytes, int]] = {}
    for source, place in FOLDERS.items():
        for path in sorted((ROOT / source).rglob("*")):
            if path.is_file() and not SKIP & set(path.relative_to(ROOT).parts):
                out[f"{place}/{path.relative_to(ROOT / source).as_posix()}"] = (path.read_bytes(), 0o755 if os.access(path, os.X_OK) else 0o644)
    for source, place in FILES.items():
        out[place] = ((ROOT / source).read_bytes(), 0o755 if os.access(ROOT / source, os.X_OK) else 0o644)
    for path in sorted((ROOT / "build/programs" / target).iterdir()):
        out[f"bin/{path.name}"] = (path.read_bytes(), 0o755)
    for path in sorted((ROOT / "build/wheels" / target).glob("*.whl")):
        out[f"wheels/{path.name}"] = (path.read_bytes(), 0o644)
    if "share/studio/index.html" not in out or "bin/yantrad" not in out:
        sys.exit("Studio or yantrad is missing. Use scripts/package.sh, which builds them.")
    return out


def archive(target: str, python: str) -> None:
    content = collect(target)
    key = os.environ.get("YANTRA_RELEASE_KEY", "")
    if key:
        if not key.startswith("release"):
            sys.exit("Only a key whose name starts with release may sign an update.")
        content[f"keys/{key}.pub"] = (packaging.public_pem(packaging.load_key(key).public_key()), 0o644)
    commit = subprocess.run(["git", "describe", "--always", "--dirty", "--abbrev=12"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    content["VERSION"], content["TARGET"] = (f"{__version__}\n".encode(), 0o644), (f"{target}\n".encode(), 0o644)
    content["CONTENTS.json"] = (json.dumps({"schema": "yantra.contents/v1", "version": __version__, "target": target, "python": python, "commit": commit,
                                            "files": {name: hashlib.sha256(data).hexdigest() for name, (data, _) in sorted(content.items())}}, indent=1).encode() + b"\n", 0o644)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    path, at = dist / f"yantrastack-{__version__}-{target}.tar.gz", when()
    with path.open("wb") as raw, gzip.GzipFile("", "wb", 6, raw, mtime=at) as z, tarfile.open(fileobj=z, mode="w", format=tarfile.PAX_FORMAT) as t:
        for name, (data, mode) in sorted(content.items()):
            member = tarfile.TarInfo(name)
            member.size, member.mode, member.mtime = len(data), mode, at
            t.addfile(member, io.BytesIO(data))
    made = [path]
    if key:
        made.append(updates.pack(path, __version__, path.with_name(f"yantrastack-{__version__}-{target}.yup"), key, target=target, python=python))
        with zipfile.ZipFile(made[-1]) as z:
            assert z.testzip() is None
    for p in made:
        print(f"dist/{p.name}  {p.stat().st_size / 1e6:.0f} MB")
    checksums()
    if not key:
        print("Not signed, so there is no .yup file. Set YANTRA_RELEASE_KEY to the name of a release key to sign it.")


def checksums() -> None:
    """One list for everything in dist/. With a release key it is signed, so that images can be checked, too:

        openssl pkeyutl -verify -pubin -inkey release-NAME.pub -rawin -in SHA256SUMS -sigfile SHA256SUMS.sig
    """
    dist, key = ROOT / "dist", os.environ.get("YANTRA_RELEASE_KEY", "")
    lines = []
    for path in sorted(p for p in dist.iterdir() if p.is_file() and not p.name.startswith((".", "SHA256SUMS"))):
        with path.open("rb") as f:
            lines.append(f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {path.name}\n")
    (dist / "SHA256SUMS").write_text("".join(lines))
    (dist / "SHA256SUMS.sig").unlink(missing_ok=True)
    if key:
        (dist / "SHA256SUMS.sig").write_bytes(packaging.load_key(key).sign("".join(lines).encode()))


if __name__ == "__main__":
    {"wheels": wheels, "archive": archive, "checksums": checksums}[sys.argv[1]](*sys.argv[2:4])
