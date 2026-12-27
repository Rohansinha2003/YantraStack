"""Support for installed applications: arguments, the assigned robot, storage and shutdown."""

from __future__ import annotations

import json
import os
import signal
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .client import Runtime
from .robot import Robot


class App:
    """What an installed application gets from the runtime: ``args``, its robot, the folder ``data_dir``, and the wish to stop."""

    def __init__(self) -> None:
        self.name = os.environ.get("YANTRA_APP", "local")
        self.args: dict[str, Any] = json.loads(os.environ.get("YANTRA_ARGS") or "{}")
        self.data_dir = Path(os.environ.get("YANTRA_DATA_DIR", "."))
        self.stopping = threading.Event()
        self._on_stop: list[Callable[[], None]] = []
        self._runtime: Runtime | None = None
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, self._stop)

    @property
    def runtime(self) -> Runtime:
        """The session of this run. It has the permissions that the manifest asks for."""
        if self._runtime is None:
            self._runtime = Runtime()
        return self._runtime

    def robot(self, device: str | None = None) -> Robot:
        """The robot this application was started with."""
        device = device or os.environ.get("YANTRA_DEVICE") or self.args.get("device")
        if not device:
            raise SystemExit("This application needs a device. Start it with --device.")
        return Robot.connect(device, self.runtime)

    def log(self, message: str, **fields: Any) -> None:
        """Write a line into the log of the application, as JSON if there are fields."""
        print(json.dumps({"message": message, **fields}) if fields else message, flush=True)

    def on_stop(self, fn: Callable[[], None]) -> Callable[[], None]:
        """Call ``fn`` when the application is asked to stop, for example ``app.on_stop(task.cancel)``."""
        self._on_stop.append(fn)
        return fn

    def sleep(self, seconds: float) -> bool:
        """Wait, and return False as soon as the application is asked to stop."""
        return not self.stopping.wait(seconds)

    def _stop(self, *_: object) -> None:
        self.stopping.set()
        for fn in self._on_stop:
            fn()
        if not self._on_stop:
            raise SystemExit(0)
