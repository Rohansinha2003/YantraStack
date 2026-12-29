"""Driver for one camera that the operating system knows: built into a computer, or plugged in by USB.

It takes ordinary colour pictures. There is no depth, and nobody has measured where the camera
stands, so nothing can be measured in its pictures.

The camera is switched on when somebody asks for a picture, and off again when nobody has asked for
a while. A camera that was unplugged is noticed at the next picture, on Linux at once.
"""

from __future__ import annotations

import base64
import os
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import discovery
from ..driver import Driver, DriverError, Json, value

WARM_UP_S = 0.6  # the exposure of the first pictures is still wrong
IDLE_S = 8.0
PATIENCE_S = 6.0  # until the first picture, or the next one, has to be there
NAME = "main"


class Stream:
    """Reads pictures as fast as the camera makes them and keeps only the newest, so that nobody gets an old one."""

    def __init__(self, source: Any, ended: Callable[[str], None]) -> None:
        self.source, self.ended = source, ended
        self.changed, self.stop = threading.Condition(), False
        self.picture: Any = None
        self.taken, self.count, self.started = 0.0, 0, time.monotonic()
        self.wanted = self.started
        self.problem = ""
        self.thread = threading.Thread(target=self._read, name="camera", daemon=True)
        self.thread.start()

    @property
    def running(self) -> bool:
        return self.thread.is_alive() and not self.stop

    @property
    def rate(self) -> float | None:
        """Pictures in a second, once that can be told."""
        passed = time.monotonic() - self.started
        return round(self.count / passed, 1) if self.count > 5 and passed > 1 else None

    def _read(self) -> None:
        try:
            while not self.stop and time.monotonic() - self.wanted < IDLE_S:
                good, picture = self.source.read()
                if not good or picture is None:
                    self.problem = "" if self.stop else "The camera stopped delivering pictures."
                    break
                with self.changed:
                    self.picture, self.taken, self.count = picture, time.time(), self.count + 1
                    self.changed.notify_all()
        finally:
            self.source.release()
            with self.changed:
                self.stop = True
                self.changed.notify_all()
            if self.problem:
                self.ended(self.problem)

    def next(self) -> tuple[Any, float] | None:
        """The first picture that arrives after this question. None when the camera was being switched off just then."""
        self.wanted = time.monotonic()
        until = max(self.wanted, self.started + WARM_UP_S) + PATIENCE_S
        with self.changed:
            before = self.count
            while self.count == before or time.monotonic() < self.started + WARM_UP_S:
                if self.stop:
                    if self.problem:
                        raise DriverError("SENSOR_FAILURE", self.problem)
                    return None
                if time.monotonic() > until:
                    raise DriverError("SENSOR_FAILURE", f"The camera has not delivered a picture for {PATIENCE_S:.0f} s.")
                self.changed.wait(0.1)
            return self.picture, self.taken

    def close(self) -> None:
        self.stop = True
        if self.thread is not threading.current_thread():
            self.thread.join(2)


class CameraDriver(Driver):
    simulated = False
    stream: Stream | None = None
    connected = False

    def initialize(self, device_id: str, config: Json) -> Json:
        self.port = str(config.get("port", "")).strip()
        self.size = (int(config.get("width", 1280)), int(config.get("height", 720)))
        self.lock = threading.Lock()
        self.found: Json = {}
        self.actual: tuple[int, int] | None = None
        return super().initialize(device_id, config)

    def descriptor(self) -> Json:
        return {"manufacturer": "unknown", "model": "Camera", "hardware_revision": "unknown", "firmware_version": "unknown", "serial": None, "protocol": "operating system", "simulated": self.simulated,
                "cameras": [NAME], "frames": [], "units": {}, "limits": {}, "calibration": {"status": "uncalibrated", "revision": ""}}

    # --- Finding and opening it ---

    def find(self) -> Json:
        """The entry of the list of cameras that the configuration means: by its path, name or number, or simply the first."""
        known = discovery.cameras()
        if not self.port:
            if not known:
                raise DriverError("DEVICE_UNAVAILABLE", "This computer has no camera. Plug one in, or say which one with the setting port.")
            return known[0]
        for c in known:
            if self.port in (c["path"], c["product"], str(c["number"])) or (self.port.startswith("/") and os.path.realpath(self.port) == os.path.realpath(c["path"])):
                return c
        if sys.platform == "linux" and self.port.startswith("/dev/") and Path(self.port).exists():  # not on USB
            return {"path": self.port, "product": None, "manufacturer": None, "number": None}
        raise DriverError("DEVICE_UNAVAILABLE", f"There is no camera called {self.port}. There {'is' if len(known) == 1 else 'are'}: {', '.join(str(c['product'] or c['path']) for c in known) or 'none'}.")

    def open(self) -> Any:
        """Switch the camera on. Returns something with ``read`` and ``release``, as OpenCV has it."""
        try:
            import cv2
        except ImportError:
            raise DriverError("NOT_INSTALLED", "Pictures need OpenCV. Install it with: pip install 'yantrastack[ai]'") from None
        path = str(self.found["path"])
        if sys.platform == "linux":
            if not os.access(path, os.R_OK | os.W_OK):
                raise DriverError("PERMISSION_DENIED" if Path(path).exists() else "DEVICE_UNAVAILABLE", f"{path} may not be opened. Add the user of the runtime to the group video." if Path(path).exists() else f"{path} is not there any more.")
            source = cv2.VideoCapture(path, cv2.CAP_V4L2)
        else:
            source = cv2.VideoCapture(int(self.found["number"]), cv2.CAP_AVFOUNDATION)
        if not source.isOpened():
            source.release()
            raise DriverError("SENSOR_FAILURE", "The camera could not be switched on. " + (
                "Allow it under System Settings, Privacy & Security, Camera, for the program that started YantraStack, and connect again." if sys.platform == "darwin" else "Another program may be using it, or it is not a camera."))
        source.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
        source.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
        return source

    def connect(self) -> Json:
        self.found = self.find()
        self.take()  # a camera that gives no picture is not connected
        self.connected = True
        return {"model": self.found["product"] or "Camera", "manufacturer": self.found["manufacturer"] or "unknown"}

    def disconnect(self) -> None:
        self.connected = False
        with self.lock:
            if self.stream:
                self.stream.close()
                self.stream = None

    # --- What it answers ---

    def ended(self, problem: str) -> None:
        if self.connected:
            self.report_lost(problem)

    def take(self) -> tuple[Any, float]:
        for _ in range(2):
            with self.lock:
                if not self.stream or not self.stream.running:
                    self.stream = Stream(self.open(), self.ended)
                stream = self.stream
            if shot := stream.next():
                self.actual = (shot[0].shape[1], shot[0].shape[0])
                return shot
        raise DriverError("SENSOR_FAILURE", "The camera was switched off.")

    def get_status(self) -> Json:
        if str(self.found.get("path", "")).startswith("/") and not Path(self.found["path"]).exists():
            return {"health": "fault", "connection": "lost", "message": "The camera was unplugged."}
        return {"health": "ok", "connection": "ok"}

    def read_state(self, channels: list[str] | None = None) -> Json:
        s = self.stream
        on = s is not None and s.running
        out: Json = {"on": on}
        if self.actual:
            out |= {"width": value(self.actual[0], "px"), "height": value(self.actual[1], "px")}
        if s and on and s.rate is not None:
            out["rate"] = value(s.rate, "1/s")
        return {"channels": {"camera": out} if not channels or "camera" in channels else {}}

    def query(self, name: str, params: Json) -> Any:
        if name != "camera":
            return super().query(name, params)
        if (wanted := params.get("name") or NAME) != NAME:
            raise DriverError("UNKNOWN_CAMERA", f"There is no camera called {wanted}. There is: {NAME}.")
        import cv2

        width, height = int(params.get("width", 1280)), int(params.get("height", 960))
        if not (64 <= width <= 1920 and 64 <= height <= 1200):
            raise DriverError("OUT_OF_RANGE", "Pictures can be 64 to 1920 pixels wide and 64 to 1200 high.")
        picture, taken = self.take()
        share = min(1.0, width / picture.shape[1], height / picture.shape[0])  # smaller if wanted, never larger, never stretched
        if share < 1:
            picture = cv2.resize(picture, (round(picture.shape[1] * share), round(picture.shape[0] * share)), interpolation=cv2.INTER_AREA)
        good, data = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not good:
            raise DriverError("SENSOR_FAILURE", "The picture could not be encoded.")
        return {"camera": NAME, "encoding": "jpeg", "width": picture.shape[1], "height": picture.shape[0], "image": base64.b64encode(data.tobytes()).decode(), "time_s": round(taken, 3), "simulated": self.simulated}
