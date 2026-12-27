"""Signed application packages (.yapp).

A package is a ZIP file holding the application, ``MANIFEST.json`` with the SHA-256 of every
file, and ``SIGNATURE.json`` with an Ed25519 signature of that manifest. Installing checks the
signature against the keys this computer trusts, then every hash, before anything is unpacked.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import schema
from .client import Runtime, home_dir
from .errors import YantraError

MAX_FILES, MAX_BYTES = 2000, 200 << 20
SIGNER = ".signed_by"  # written when a signed package is installed
SKIP = {SIGNER, "__pycache__", ".git", ".DS_Store", ".venv", "node_modules", ".mypy_cache", ".ruff_cache"}


class PackageError(YantraError):
    """A package is damaged, untrusted or not valid."""


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


# --- Keys ---

def keys_dir(home: Path | None = None) -> Path:
    return (home or home_dir()) / "keys"


def key_id(public: Ed25519PublicKey) -> str:
    raw = public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def create_key(name: str, home: Path | None = None) -> str:
    """Create a signing key for ``name`` and trust it on this computer. Returns its ID."""
    folder = keys_dir(home)
    (folder / "trusted").mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / f"{name}.pem"
    if path.exists():
        raise PackageError("KEY_EXISTS", f"There is already a signing key called {name}.")
    key = Ed25519PrivateKey.generate()
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (folder / "trusted" / f"{name}.pub").write_bytes(public_pem(key.public_key()))
    return key_id(key.public_key())


def public_pem(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def load_key(name: str, home: Path | None = None) -> Ed25519PrivateKey:
    path = keys_dir(home) / f"{name}.pem"
    if not path.exists():
        raise PackageError("KEY_MISSING", f"There is no signing key called {name}. Create one with: yantra package key {name}")
    key = serialization.load_pem_private_key(path.read_bytes(), None)
    assert isinstance(key, Ed25519PrivateKey)
    return key


def _public_key(pem: bytes) -> Ed25519PublicKey | None:
    try:
        key = serialization.load_pem_public_key(pem)
    except (ValueError, UnsupportedAlgorithm):
        return None
    return key if isinstance(key, Ed25519PublicKey) else None


def trusted_keys(home: Path | None = None) -> dict[str, tuple[str, Ed25519PublicKey]]:
    """Key ID to (name, key) for every key this computer trusts. A file that is no key counts as not trusted."""
    found = ((path.stem, _public_key(path.read_bytes())) for path in sorted((keys_dir(home) / "trusted").glob("*.pub")))
    return {key_id(key): (name, key) for name, key in found if key}


def trust(name: str, pem: bytes, home: Path | None = None) -> str:
    """Accept packages that are signed with this public key. Returns its ID."""
    key = _public_key(pem)
    if key is None:
        raise PackageError("INVALID_KEY", "This is not an Ed25519 public key.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", name):
        raise PackageError("INVALID_REQUEST", "The name of a key has letters, digits, dots, hyphens and underscores.")
    known = trusted_keys(home)
    if key_id(key) in known:
        raise PackageError("KEY_EXISTS", f"This key is trusted already, under the name {known[key_id(key)][0]}.")
    target = keys_dir(home) / "trusted" / f"{name}.pub"
    if target.exists():
        raise PackageError("KEY_EXISTS", f"Another key is called {name}. If this one replaces it, first run: yantra package distrust {name}")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    target.write_bytes(public_pem(key))
    return key_id(key)


def distrust(name: str, home: Path | None = None) -> None:
    """Refuse packages that are signed with this key from now on."""
    if name not in {known for known, _ in trusted_keys(home).values()}:
        raise PackageError("UNKNOWN_KEY", f"No trusted key is called {name}. See: yantra package trusted")
    (keys_dir(home) / "trusted" / f"{name}.pub").unlink()


def sign(data: bytes, key: Ed25519PrivateKey) -> dict[str, str]:
    return {"algorithm": "ed25519", "key_id": key_id(key.public_key()), "signature": base64.b64encode(key.sign(data)).decode()}


def verify_signature(data: bytes, signature: dict[str, Any], home: Path | None = None) -> str:
    """Return the name of the trusted key that signed ``data``."""
    known = trusted_keys(home).get(str(signature.get("key_id")))
    if signature.get("algorithm") != "ed25519" or known is None:
        raise PackageError("UNTRUSTED_PUBLISHER", f"The signing key {signature.get('key_id')} is not trusted on this computer. "
                                                  "Trust it with: yantra package trust NAME KEY.pub")
    try:
        known[1].verify(base64.b64decode(str(signature.get("signature")), validate=True), data)
    except (InvalidSignature, ValueError):
        raise PackageError("BAD_SIGNATURE", "The signature does not match. The package was changed after it was signed.") from None
    return known[0]


# --- Manifest ---

def read_manifest(folder: Path) -> dict[str, Any]:
    path = folder / "yantra.yaml"
    if not path.is_file():
        raise PackageError("INVALID_APP", f"There is no yantra.yaml in {folder}.")
    return parse_manifest(path.read_text(), lambda name: (folder / name).is_file())


def parse_manifest(text: str, exists: Callable[[str], bool]) -> dict[str, Any]:
    try:
        manifest = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise PackageError("INVALID_APP", f"yantra.yaml cannot be read: {exc}") from None
    if bad := schema.problems("app", manifest):
        raise PackageError("INVALID_APP", f"yantra.yaml: {bad[0]}.", {"problems": bad})
    if not exists(manifest["entrypoint"]):
        raise PackageError("INVALID_APP", f"The entry point {manifest['entrypoint']} does not exist.")
    return dict(manifest)


def check_dependencies(manifest: dict[str, Any]) -> None:
    """Refuse an application whose Python packages are missing. Nothing is downloaded."""
    missing = []
    for text in manifest.get("dependencies", []):
        m = re.fullmatch(r"([\w.-]+)\s*(?:>=\s*([\d.]+))?", text)
        if not m:
            raise PackageError("INVALID_APP", f"The dependency {text!r} must look like name or name>=1.2.")
        try:
            have = importlib.metadata.version(m[1])
        except importlib.metadata.PackageNotFoundError:
            missing.append(text)
            continue
        if m[2] and version_tuple(have) < version_tuple(m[2]):
            missing.append(f"{text} (version {have} is installed)")
    if missing:
        raise PackageError("MISSING_DEPENDENCY", f"{manifest['name']} needs {', '.join(missing)}.", {"missing": missing})


def check_runtime(manifest: dict[str, Any], version: str) -> None:
    need = manifest.get("min_runtime", "0.0.0")
    if version_tuple(version) < version_tuple(need):
        raise PackageError("RUNTIME_TOO_OLD", f"{manifest['name']} needs YantraStack {need} or newer. This is {version}.")


# --- Building and checking packages ---

def build(folder: Path, output: Path | None = None, key: Ed25519PrivateKey | None = None) -> Path:
    manifest = read_manifest(folder)
    files = sorted(p for p in folder.rglob("*") if p.is_file() and not SKIP & set(p.relative_to(folder).parts))
    if links := [p for p in files if p.is_symlink()]:
        raise PackageError("INVALID_APP", f"Packages cannot contain links: {links[0].relative_to(folder)}.")
    contents = {p.relative_to(folder).as_posix(): p.read_bytes() for p in files}
    return pack(manifest["name"], manifest["version"], contents, output or Path(f"{manifest['name']}-{manifest['version']}.yapp"), key)


def pack(name: str, version: str, contents: dict[str, bytes], output: Path, key: Ed25519PrivateKey | None = None) -> Path:
    """Write a package. Applications and models use the same form."""
    listing = {"schema": "yantra.package/v1", "name": name, "version": version, "files": {n: hashlib.sha256(data).hexdigest() for n, data in contents.items()}}
    listing_bytes = json.dumps(listing, sort_keys=True, indent=1).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        extra = {"MANIFEST.json": listing_bytes}
        if key:
            extra["SIGNATURE.json"] = json.dumps(sign(listing_bytes, key)).encode()
        for path, data in {**contents, **extra}.items():
            z.writestr(zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0)), data)  # a fixed date keeps builds identical
    return output


@dataclass(frozen=True)
class Checked:
    name: str
    version: str
    files: dict[str, bytes]
    signed_by: str | None

    @property
    def manifest(self) -> dict[str, Any]:
        return parse_manifest(self.files.get("yantra.yaml", b"").decode(), self.files.__contains__)


def check(package: Path, home: Path | None = None, *, allow_unsigned: bool = False) -> Checked:
    """Verify signature and hashes. Nothing is written."""
    try:
        with zipfile.ZipFile(package) as z:
            infos = z.infolist()
            if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
                raise PackageError("PACKAGE_TOO_LARGE", "The package is larger than allowed.")
            names = [i.filename for i in infos]
            if len(set(names)) != len(names):
                raise PackageError("DAMAGED_PACKAGE", "The package lists a file twice.")
            contents = {i.filename: z.read(i) for i in infos}
    except (zipfile.BadZipFile, OSError, EOFError) as exc:
        raise PackageError("DAMAGED_PACKAGE", f"{package} cannot be read: {exc}") from None
    listing_bytes = contents.pop("MANIFEST.json", None)
    signature = contents.pop("SIGNATURE.json", None)
    if listing_bytes is None:
        raise PackageError("DAMAGED_PACKAGE", "The package has no MANIFEST.json.")
    signed_by = None
    if signature is not None:
        signed_by = verify_signature(listing_bytes, json.loads(signature), home)
    elif not allow_unsigned:
        raise PackageError("UNSIGNED_PACKAGE", "The package is not signed. Only install unsigned packages that you built yourself, with --allow-unsigned.")
    listing = json.loads(listing_bytes)
    for name in contents:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or name.endswith("/") or path.name == SIGNER:
            raise PackageError("DAMAGED_PACKAGE", f"The package contains an unsafe path: {name}.")
    if contents.keys() != listing["files"].keys():
        raise PackageError("DAMAGED_PACKAGE", "The package contents do not match its manifest.")
    for name, data in contents.items():
        if hashlib.sha256(data).hexdigest() != listing["files"][name]:
            raise PackageError("DAMAGED_PACKAGE", f"{name} was changed after the package was built.")
    return Checked(listing["name"], listing["version"], contents, signed_by)


# --- Installing ---

def versions(name: str, home: Path | None = None) -> list[str]:
    folder = (home or home_dir()) / "apps" / name
    return sorted((p.name for p in folder.glob("*") if (p / "yantra.yaml").is_file()), key=version_tuple) if folder.is_dir() else []


def install(package: Path, runtime: Runtime, home: Path | None = None, *, allow_unsigned: bool = False) -> dict[str, Any]:
    home = home or home_dir()
    checked = check(package, home, allow_unsigned=allow_unsigned)
    target = home / "apps" / checked.name / checked.version
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".new-") as temporary:
        folder = Path(temporary) / "app"
        for name, data in checked.files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = read_manifest(folder)
        if (manifest["name"], manifest["version"]) != (checked.name, checked.version):
            raise PackageError("DAMAGED_PACKAGE", "yantra.yaml and the package manifest disagree.")
        check_dependencies(manifest)
        check_runtime(manifest, runtime.call("system.status")["version"])
        if manifest["runtime"] == "native":
            (folder / manifest["entrypoint"]).chmod(0o755)
        if checked.signed_by:  # shown again when somebody goes back to this version
            (folder / SIGNER).write_text(checked.signed_by)
        if target.exists():
            shutil.rmtree(target)
        folder.rename(target)
    return activate(checked.name, checked.version, runtime, home)


def activate(name: str, version: str, runtime: Runtime, home: Path | None = None) -> dict[str, Any]:
    """Make an unpacked version the one that runs. Also used to go back to an older one."""
    folder = (home or home_dir()) / "apps" / name / version
    manifest = read_manifest(folder)
    check_dependencies(manifest)
    if (folder / SIGNER).is_file():
        manifest["signed_by"] = (folder / SIGNER).read_text()
    return runtime.call("apps.install", name=name, version=version, path=str(folder), manifest=manifest)


def rollback(name: str, runtime: Runtime, home: Path | None = None) -> dict[str, Any]:
    current = runtime.call("apps.get", app=name)["version"]
    older = [v for v in versions(name, home) if version_tuple(v) < version_tuple(current)]
    if not older:
        raise PackageError("NO_OLDER_VERSION", f"There is no older version of {name} to go back to.")
    return activate(name, older[-1], runtime, home)


def uninstall(name: str, runtime: Runtime, home: Path | None = None, *, delete_data: bool = False) -> None:
    home = home or home_dir()
    runtime.call("apps.uninstall", app=name)
    shutil.rmtree(home / "apps" / name, ignore_errors=True)
    if delete_data:
        shutil.rmtree(home / "app-data" / name, ignore_errors=True)
