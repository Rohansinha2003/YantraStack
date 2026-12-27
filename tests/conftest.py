"""Starts a private runtime for each test. Everything lives in a temporary folder."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yantrastack as y

with contextlib.suppress(ImportError):
    import yantra_sim  # noqa: F401 - chooses how to draw before a test imports MuJoCo

ROOT = Path(__file__).resolve().parents[1]


def binary(name: str) -> Path:
    found = [p for kind in ("debug", "release") for p in (ROOT / "build" / kind / name,) if p.exists()]
    if not found:
        pytest.fail(f"{name} is not built. Run: make build")
    return found[0]


class Daemon:
    """One yantrad process with its own home folder."""

    def __init__(self, home: Path, config: dict | None = None) -> None:
        self.home, self.process = home, None
        settings = {"runtime.python": sys.executable, "runtime.discovery": False, "runtime.heartbeat_ms": 200, "runtime.heartbeat_timeout_ms": 1500, "runtime.cancel_grace_ms": 400}
        (home / "config.json").write_text(json.dumps(settings | (config or {})))
        self.clients: list[y.Runtime] = []

    def start(self) -> Daemon:
        log = (self.home / "stderr").open("a")
        self.process = subprocess.Popen([binary("yantrad"), "--home", self.home, "--drivers", ROOT / "drivers", "--drivers", ROOT / "tests" / "drivers"], stderr=log)
        self.until(lambda: self.answers() or self.process.poll() is not None)
        assert self.process.poll() is None, (self.home / "stderr").read_text()
        return self

    def answers(self) -> bool:
        # After a power cut the old socket file is still there, so its existence proves nothing.
        with socket.socket(socket.AF_UNIX) as s:
            return s.connect_ex(str(self.home / "run/yantrad.sock")) == 0

    def connect(self, **kwargs) -> y.Runtime:
        token = kwargs.pop("token", None) or (self.home / "run/admin.token").read_text()
        client = y.Runtime(self.home / "run/yantrad.sock", token, **kwargs)
        self.clients.append(client)
        return client

    def kill(self) -> None:
        """Power loss: no chance to clean up."""
        self.process.send_signal(signal.SIGKILL)
        self.process.wait()

    def stop(self) -> None:
        for c in self.clients:
            c.close()
        self.clients.clear()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            code = self.process.wait(15)
            errors = (self.home / "stderr").read_text()
            assert code == 0, f"yantrad exited with {code}\n{errors[:3000]}"
        if self.answers():  # a test restarted the runtime, so another process has taken over
            with y.Runtime(self.home / "run/yantrad.sock", (self.home / "run/admin.token").read_text()) as successor:
                successor.call("system.stop")
            self.until(lambda: not self.answers())

    @staticmethod
    def until(condition: Callable[[], object], timeout: float = 10) -> object:
        deadline = time.monotonic() + timeout
        while not (value := condition()):
            if time.monotonic() > deadline:
                raise AssertionError("Timed out waiting for a condition.")
            time.sleep(0.02)
        return value


@pytest.fixture
def home() -> Iterator[Path]:
    # Unix socket paths are limited to about 100 characters, so the usual tmp_path is too long.
    path = Path(tempfile.mkdtemp(prefix="yt-", dir=os.environ.get("YANTRA_TEST_TMP", "/tmp")))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def daemon(home: Path, request: pytest.FixtureRequest) -> Iterator[Daemon]:
    d = Daemon(home, getattr(request, "param", None)).start()
    try:
        yield d
    finally:
        d.stop()


@pytest.fixture
def runtime(daemon: Daemon) -> y.Runtime:
    return daemon.connect()


@pytest.fixture
def rig(runtime: y.Runtime) -> y.Robot:
    """A fake physical robot, connected but not yet allowed to move."""
    runtime.call("devices.add", device="rig-1", driver="test-rig")
    return y.Robot.connect("rig-1", runtime)


COMMISSIONING = {"approved_by": "Test Engineer", "emergency_stop_tested": True, "limits_reviewed": True, "risk_assessment_done": True}


@pytest.fixture
def armed(runtime: y.Runtime, rig: y.Robot) -> y.Robot:
    runtime.call("config.set", key="safety.allow_physical_motion", value=True)
    runtime.call("devices.commission", device=rig.id, record=COMMISSIONING)
    runtime.call("devices.arm", device=rig.id, ttl_s=60)
    return rig


@contextlib.contextmanager
def raises(code: str) -> Iterator[pytest.ExceptionInfo[y.YantraError]]:
    with pytest.raises(y.YantraError) as caught:
        yield caught
    assert caught.value.code == code, caught.value
