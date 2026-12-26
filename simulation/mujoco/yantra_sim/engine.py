"""Runs a MuJoCo model in real time on its own thread, and reads it out for drivers and viewers."""

from __future__ import annotations

import base64
import struct
import sys
import threading
import time
import zlib
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import mujoco
import numpy as np
from yantrastack.driver import DriverError, Execution, value

Json = dict[str, Any]
GEOM_NAMES = {int(getattr(mujoco.mjtGeom, f"mjGEOM_{n.upper()}")): n for n in ("plane", "sphere", "capsule", "ellipsoid", "cylinder", "box", "mesh")}
FRAME_HZ = 30
PICTURE_LIMIT_S = 30  # the first one compiles shaders; on a slow processor that takes seconds


def _warned(message: str) -> None:
    """Keep MuJoCo from writing MUJOCO_LOG.TXT into the current folder."""
    if "ARB_clip_control" not in message:  # said on every Mac; it only limits very distant depth values
        print(f"MuJoCo: {message}", file=sys.stderr, flush=True)


mujoco.set_mju_user_warning(_warned)


def rounded(a: Any, digits: int = 5) -> list[Any]:
    return np.round(np.asarray(a, dtype=float), digits).tolist()


class Engine:
    """The physics thread. Hold ``lock`` while touching ``data``."""

    def __init__(self, model: mujoco.MjModel, speed: float = 1.0, ticks: int = 5) -> None:
        self.model, self.data = model, mujoco.MjData(model)
        self.speed, self.ticks = speed, ticks
        self.lock = threading.RLock()
        self.controller: Callable[[float], None] | None = None  # called before every physics step
        self.always_on = False
        self.paused = False
        self.behind = 0  # times the computer could not keep up with real time
        self._wake = threading.Event()
        self._closing = False
        self._quiet = 0.0
        self._alarms: list[tuple[float, threading.Event]] = []
        self._recording: tuple[str, list[np.ndarray], list[float]] | None = None
        self.recordings: OrderedDict[str, Json] = OrderedDict()
        self._renderer: mujoco.Renderer | None = None
        self._no_graphics = ""
        self._camera = ThreadPoolExecutor(1, "camera")  # graphics contexts belong to the thread that made them
        mujoco.mj_forward(model, self.data)
        self._thread = threading.Thread(target=self._loop, name="physics", daemon=True)

    # --- Running ---

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._closing = True
        self.wake()
        if self._thread.is_alive():
            self._thread.join(3)
        self._camera.submit(self._close_renderer)
        self._camera.shutdown(wait=True)

    def _close_renderer(self) -> None:
        if self._renderer:
            self._renderer.close()
            self._renderer = None

    def wake(self) -> None:
        self._quiet = 0.0
        self._wake.set()

    @property
    def idle(self) -> bool:
        """Nothing moves and nothing is asked to: physics rests until woken, which saves battery."""
        return self.controller is None and not self._alarms and not self.always_on and self._quiet > 0.5

    def _loop(self) -> None:
        dt = self.model.opt.timestep
        due = time.perf_counter()
        while not self._closing:
            if self.paused or self.idle:
                self._wake.wait(0.25)
                self._wake.clear()
                due = time.perf_counter()
                continue
            with self.lock:
                for _ in range(self.ticks):
                    if self.controller:
                        self.controller(dt)
                    mujoco.mj_step(self.model, self.data)
                self._after(dt * self.ticks)
            if self.speed <= 0:  # as fast as possible, but always leave a gap for other threads to take the lock
                time.sleep(0.0001)
                continue
            due += dt * self.ticks / self.speed
            wait = due - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            elif wait < -0.25:
                self.behind += 1
                due = time.perf_counter()

    def _after(self, elapsed: float) -> None:
        now = float(self.data.time)
        self._quiet = self._quiet + elapsed if self.model.nv == 0 or np.abs(self.data.qvel).max() < 2e-3 else 0.0
        for alarm in [a for a in self._alarms if a[0] <= now]:
            self._alarms.remove(alarm)
            alarm[1].set()
        if self._recording and now * FRAME_HZ >= len(self._recording[2]) + self._recording_start * FRAME_HZ:
            self._recording[1].append(np.hstack([self.data.xpos, self.data.xquat]).astype(np.float32))
            self._recording[2].append(now)
            if len(self._recording[2]) >= FRAME_HZ * 300:
                self.stop_recording()

    def sleep(self, run: Execution, seconds: float) -> None:
        """Let ``seconds`` of simulated time pass, unless the task is cancelled."""
        done = threading.Event()
        with self.lock:
            self._alarms.append((float(self.data.time) + seconds, done))
        self.wake()
        while not done.wait(0.05):
            run.check()

    # --- Recording ---

    def start_recording(self, name: str) -> None:
        with self.lock:
            self._recording_start = float(self.data.time)
            self._recording = (name, [], [])

    def stop_recording(self) -> None:
        with self.lock:
            if not self._recording:
                return
            name, frames, times = self._recording
            self._recording = None
        if frames:
            self.recordings[name] = {"task": name, "hz": FRAME_HZ, "frames": len(frames), "duration_s": round(times[-1] - times[0], 3), "bodies": self.moving_names(),
                                     "poses": rounded(np.stack(frames)[:, self.moving()], 4)}
            while len(self.recordings) > 8:
                self.recordings.popitem(last=False)

    # --- Reading ---

    def objects(self) -> list[str]:
        """Loose bodies: those with a free joint. That of a robot which drives around is called "robot"."""
        m = self.model
        return [m.body(int(m.jnt_bodyid[j])).name for j in range(m.njnt) if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE and m.joint(j).name != "robot"]

    def moving(self) -> list[int]:
        return [b for b in range(1, self.model.nbody) if self.model.body_weldid[b] != 0 and self.model.body_geomnum[b] > 0]

    def moving_names(self) -> list[str]:
        return [self.model.body(b).name for b in self.moving()]

    def pose(self, body: str) -> tuple[np.ndarray, np.ndarray]:
        b = self.data.body(body)
        return b.xpos.copy(), b.xquat.copy()

    def poses(self) -> Json:
        ids = self.moving()
        return {"frame": "world", "layout": "x y z in metres, then the quaternion w x y z", "bodies": rounded(np.hstack([self.data.xpos[ids], self.data.xquat[ids]]))}

    def scene(self) -> Json:
        """Every shape a viewer needs to draw the model."""
        m = self.model
        with self.lock:
            bodies = []
            for b in range(m.nbody):
                if not m.body_geomnum[b]:
                    continue
                geoms = []
                for g in range(m.body_geomadr[b], m.body_geomadr[b] + m.body_geomnum[b]):
                    kind = GEOM_NAMES.get(int(m.geom_type[g]))
                    if kind is None or m.geom_rgba[g][3] == 0:
                        continue
                    item: Json = {"type": kind, "size": rounded(m.geom_size[g]), "position": rounded(m.geom_pos[g]), "quaternion": rounded(m.geom_quat[g]), "rgba": rounded(m.geom_rgba[g], 3)}
                    if kind == "mesh":
                        mesh = m.geom_dataid[g]
                        va, vn, fa, fn = m.mesh_vertadr[mesh], m.mesh_vertnum[mesh], m.mesh_faceadr[mesh], m.mesh_facenum[mesh]
                        item["vertices"], item["faces"] = rounded(m.mesh_vert[va:va + vn].ravel()), m.mesh_face[fa:fa + fn].ravel().tolist()
                    geoms.append(item)
                bodies.append({"name": m.body(b).name, "static": bool(m.body_weldid[b] == 0), "position": rounded(self.data.xpos[b]), "quaternion": rounded(self.data.xquat[b]), "geoms": geoms})
            cameras = [m.camera(c).name for c in range(m.ncam)]
        return {"unit": "m", "frame": "world", "bodies": bodies, "moving": self.moving_names(), "cameras": cameras}

    # --- Changing the scene ---

    def place(self, name: str, position: Any, quaternion: Any = (1, 0, 0, 0)) -> None:
        with self.lock:
            j = self.data.joint(name)
            j.qpos[:3], j.qpos[3:7], j.qvel[:] = position, quaternion, 0
            mujoco.mj_forward(self.model, self.data)
        self.wake()

    # --- Camera ---

    def picture(self, name: str, width: int = 640, height: int = 480, depth: bool = False) -> Json:
        """A rendered camera picture with everything needed to measure in it."""
        try:
            return self._camera.submit(self._picture, name, width, height, depth).result(PICTURE_LIMIT_S)
        except TimeoutError:
            raise DriverError("NO_GRAPHICS", f"The camera picture was not ready after {PICTURE_LIMIT_S} s.") from None

    def _drawing(self, width: int, height: int) -> mujoco.Renderer:
        if self._renderer and (self._renderer.width, self._renderer.height) == (width, height):
            return self._renderer
        self._close_renderer()
        if not self._no_graphics:  # a second attempt can hang in the graphics library
            try:
                self._renderer = mujoco.Renderer(self.model, height, width)
                return self._renderer
            except (mujoco.FatalError, ImportError, AttributeError, RuntimeError) as exc:
                self._no_graphics = f"This computer cannot draw camera pictures: {str(exc)[:200]}." + (" Install libegl1 or libosmesa6." if sys.platform == "linux" else "")
        raise DriverError("NO_GRAPHICS", self._no_graphics)

    def _picture(self, name: str, width: int, height: int, depth: bool) -> Json:
        try:
            camera = self.model.camera(name)
        except KeyError:
            known = [self.model.camera(c).name for c in range(self.model.ncam)]
            raise DriverError("UNKNOWN_CAMERA", f"There is no camera called {name}. There are: {', '.join(known) or 'none'}.") from None
        if not (64 <= width <= 1280 and 64 <= height <= 960):
            raise DriverError("OUT_OF_RANGE", "Pictures can be 64 to 1280 pixels wide and 64 to 960 high.")
        r = self._drawing(width, height)
        with self.lock:
            r.update_scene(self.data, name)
            rgb = r.render().copy()
            at = float(self.data.time)
            position, matrix = self.data.cam_xpos[camera.id].copy(), self.data.cam_xmat[camera.id].copy()
            z = None
            if depth:
                r.enable_depth_rendering()
                r.update_scene(self.data, name)
                z = r.render().copy()
                r.disable_depth_rendering()
        f = height / 2 / np.tan(np.radians(float(camera.fovy[0])) / 2)
        out: Json = {"camera": name, "encoding": "png", "width": width, "height": height, "image": base64.b64encode(png(rgb)).decode(), "time_s": round(at, 4), "simulated": True,
                     "focal_px": round(float(f), 4), "centre_px": [width / 2, height / 2], "position": value(rounded(position), "m", "world"),
                     "rotation": rounded(matrix, 6), "convention": "x right, y up, looking along -z"}
        if z is not None:  # 0.1 mm steps in 16 bits reach 6.5 m
            out["depth"] = base64.b64encode(png(np.clip(z * 10000, 0, 65535).astype(np.uint16))).decode()
            out["depth_unit"] = "0.0001 m"
        return out


def png(image: np.ndarray) -> bytes:
    """Encode an RGB (8 bit) or grey (16 bit) picture. Avoids a dependency on an image library."""
    height, width = image.shape[:2]
    deep = image.dtype == np.uint16
    raw = image.astype(">u2").tobytes() if deep else image.tobytes()
    stride = width * (2 if deep else 3)
    rows = b"".join(b"\0" + raw[i * stride:(i + 1) * stride] for i in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    header = struct.pack(">IIBBBBB", width, height, 16 if deep else 8, 0 if deep else 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b"")
