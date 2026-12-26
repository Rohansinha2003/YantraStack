"""Models on this computer: what they are, where they came from, and how fast they run here.

A model is a folder ``<name>/<version>`` with ``model.json`` and one ONNX file. Those that come
with YantraStack are in ``ai/model-registry``; added ones are kept in ``<home>/models``. The file is
only read when the model is first used, and only if its hash is the one that model.json states.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import statistics
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from yantrastack import packaging, schema
from yantrastack.client import home_dir
from yantrastack.errors import YantraError
from yantrastack.paths import root

Json = dict[str, Any]
SIGNER = packaging.SIGNER
# What onnxruntime calls the ways to compute, best first. Which ones exist depends on the computer.
GPUS = ("CUDAExecutionProvider", "ROCMExecutionProvider", "CoreMLExecutionProvider", "DmlExecutionProvider")


class ModelError(YantraError):
    """A model is missing, damaged, or cannot run here."""


@dataclass(frozen=True)
class Entry:
    about: Json  # model.json
    folder: Path
    source: str  # bundled or added
    signed_by: str | None = None

    @property
    def name(self) -> str:
        return str(self.about["name"])

    @property
    def version(self) -> str:
        return str(self.about["version"])

    def to_json(self) -> Json:
        return {**self.about, "source": self.source, "signed_by": self.signed_by, "bytes": (self.folder / self.about["file"]).stat().st_size}


class Registry:
    def __init__(self, home: Path | None = None) -> None:
        self.added = (home or home_dir()) / "models"
        self.folders = [(root() / "ai" / "model-registry", "bundled"), (self.added, "added")]
        self._open: dict[tuple[str, str], Model] = {}
        self._lock = threading.Lock()

    def list(self) -> list[Entry]:
        out = []
        for folder, source in self.folders:
            for path in sorted(folder.glob("*/*/model.json")):
                about = json.loads(path.read_text())
                if schema.problems("model", about) or not (path.parent / about["file"]).is_file():
                    continue
                signer = path.parent / SIGNER
                out.append(Entry(about, path.parent, source, signer.read_text() if signer.is_file() else None))
        return sorted(out, key=lambda e: (e.name, packaging.version_tuple(e.version)))

    def get(self, name: str, version: str = "") -> Entry:
        """The newest version, unless one is named."""
        known = [e for e in self.list() if e.name == name and version in ("", e.version)]
        if not known:
            raise ModelError("UNKNOWN_MODEL", f"There is no model {name}{' ' + version if version else ''} on this computer. There are: {', '.join(sorted({e.name for e in self.list()})) or 'none'}.")
        return known[-1]

    def load(self, name: str, version: str = "", device: str = "cpu") -> Model:
        entry = self.get(name, version)
        key = (entry.about["sha256"], device)
        with self._lock:
            if key not in self._open:
                self._open[key] = Model(entry, device)
            return self._open[key]

    def add(self, package: Path, *, allow_unsigned: bool = False) -> Entry:
        """Keep a signed .ymodel package."""
        checked = packaging.check(package, self.added.parent, allow_unsigned=allow_unsigned)
        try:
            about = json.loads(checked.files["model.json"])
        except (KeyError, ValueError):
            raise ModelError("INVALID_MODEL", "The package has no readable model.json.") from None
        if bad := schema.problems("model", about):
            raise ModelError("INVALID_MODEL", f"model.json: {bad[0]}.", {"problems": bad})
        if about["file"] not in checked.files or (about["name"], about["version"]) != (checked.name, checked.version):
            raise ModelError("INVALID_MODEL", "model.json does not describe the contents of this package.")
        if hashlib.sha256(checked.files[about["file"]]).hexdigest() != about["sha256"]:
            raise ModelError("INVALID_MODEL", "The model file does not have the hash that model.json states.")
        if any(e.name == about["name"] and e.version == about["version"] and e.about["sha256"] != about["sha256"] for e in self.list()):
            raise ModelError("VERSION_EXISTS", f"{about['name']} {about['version']} is already stored with other contents.")
        target = self.added / about["name"] / about["version"]
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".new-") as temporary:
            folder = Path(temporary) / "model"
            folder.mkdir()
            for name in {"model.json", about["file"], "MODEL_CARD.md"} & checked.files.keys():
                (folder / name).write_bytes(checked.files[name])
            if checked.signed_by:
                (folder / SIGNER).write_text(checked.signed_by)
            shutil.rmtree(target, ignore_errors=True)
            folder.rename(target)
        return self.get(about["name"], about["version"])

    def remove(self, name: str, version: str) -> None:
        entry = self.get(name, version)
        if entry.source != "added":
            raise ModelError("NOT_SUPPORTED", f"{name} {version} is part of YantraStack and stays.")
        shutil.rmtree(entry.folder)


def pack(folder: Path, output: Path | None = None, key: Any = None) -> Path:
    """Make a .ymodel package from a folder with model.json."""
    try:
        about = json.loads((folder / "model.json").read_text())
    except (OSError, ValueError) as exc:
        raise ModelError("INVALID_MODEL", f"{folder}/model.json cannot be read: {exc}") from None
    if bad := schema.problems("model", about):
        raise ModelError("INVALID_MODEL", f"model.json: {bad[0]}.", {"problems": bad})
    contents = {n: (folder / n).read_bytes() for n in ("model.json", about["file"], "MODEL_CARD.md") if (folder / n).is_file()}
    return packaging.pack(about["name"], about["version"], contents, output or Path(f"{about['name']}-{about['version']}.ymodel"), key)


def devices() -> Json:
    """What models can run on here."""
    import onnxruntime

    offered = onnxruntime.get_available_providers()
    gpu = next((g for g in GPUS if g in offered), None)
    return {"cpu": True, "gpu": gpu is not None, "gpu_provider": gpu, "onnxruntime": onnxruntime.__version__}


class Model:
    """A model in memory. The first ``run`` loads it."""

    def __init__(self, entry: Entry, device: str = "cpu") -> None:
        if device not in ("cpu", "gpu"):
            raise ModelError("NOT_SUPPORTED", "A model runs on cpu or gpu.")
        self.entry, self.about, self.device = entry, entry.about, device
        self.labels: list[str] = entry.about.get("labels", [])
        self._session: Any = None
        self._lock = threading.Lock()

    @property
    def session(self) -> Any:
        with self._lock:
            if self._session is None:
                import onnxruntime

                data = (self.entry.folder / self.about["file"]).read_bytes()
                if hashlib.sha256(data).hexdigest() != self.about["sha256"]:
                    raise ModelError("DAMAGED_MODEL", f"The file of {self.entry.name} {self.entry.version} was changed after it was registered.")
                gpu = devices()["gpu_provider"]
                if self.device == "gpu" and gpu is None:
                    raise ModelError("NO_GPU", "onnxruntime finds no graphics processor that it can use here.")
                options = onnxruntime.SessionOptions()
                options.intra_op_num_threads = 2  # leave the rest of a small computer to the robots
                options.log_severity_level = 3
                try:  # from memory, so that a model cannot refer to other files
                    self._session = onnxruntime.InferenceSession(data, options, providers=[gpu, "CPUExecutionProvider"] if self.device == "gpu" else ["CPUExecutionProvider"])
                except Exception as exc:
                    raise ModelError("INVALID_MODEL", f"{self.entry.name} cannot be loaded: {str(exc)[:200]}") from None
            return self._session

    def run(self, batch: np.ndarray) -> np.ndarray:
        want = self.about["input"]["shape"]
        if list(batch.shape[1:]) != want or batch.dtype != np.float32:
            raise ModelError("INVALID_INPUT", f"{self.entry.name} takes float32 values of the shape (n, {', '.join(map(str, want))}), not {batch.dtype} {batch.shape}.")
        return np.asarray(self.session.run(None, {self.session.get_inputs()[0].name: batch})[0])

    def benchmark(self, runs: int = 200) -> Json:
        """Measures the time for one picture on this computer, now."""
        one = np.zeros((1, *self.about["input"]["shape"]), np.float32)
        begin = time.perf_counter()
        self.run(one)
        first = time.perf_counter() - begin
        times = []
        for _ in range(runs):
            begin = time.perf_counter()
            self.run(one)
            times.append((time.perf_counter() - begin) * 1000)
        times.sort()
        return {"device": self.device, "runs": runs, "first_ms": round(first * 1000, 3), "median_ms": round(statistics.median(times), 4), "p95_ms": round(times[int(0.95 * runs)], 4), "provider": self.session.get_providers()[0]}
