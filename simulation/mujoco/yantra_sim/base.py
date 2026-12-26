"""What every simulated device has in common: the engine, cameras, recordings and simulation controls."""

from __future__ import annotations

import base64
import math
from typing import Any

import mujoco
import numpy as np
from yantrastack.driver import (
    ConnectionLost,
    Driver,
    DriverError,
    Execution,
    Json,
    TaskFailed,
    capability,
    value,
)

from .engine import Engine, rounded

STATE = int(mujoco.mjtState.mjSTATE_INTEGRATION)
WORLD = {"type": "vector3", "unit": "m", "frame": "world"}


def yaw_of(quaternion: np.ndarray) -> float:
    w, x, y, z = quaternion
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def orientation(quaternion: np.ndarray, frame: str = "world") -> Json:
    return value(rounded(quaternion), "1", frame, layout="w x y z")


class SimDriver(Driver):
    """Subclasses build a model, describe it, and add their own operations."""

    engine: Engine | None = None
    fault: str | None = None
    title = "Simulated device"
    level = "physics"
    note = ""

    @property
    def e(self) -> Engine:
        if self.engine is None or self.fault == "disconnect":
            raise ConnectionLost("The simulated controller stopped answering.")
        return self.engine

    def base_descriptor(self, frames: list[str], limits: Json) -> Json:
        return {
            "manufacturer": "YantraStack", "model": self.title, "hardware_revision": "simulated", "firmware_version": "none", "serial": None,
            "protocol": f"MuJoCo {mujoco.__version__} rigid-body physics", "simulated": True, "frames": frames, "units": {"length": "m", "angle": "rad"},
            "calibration": {"status": "not-applicable", "revision": ""}, "limits": limits,
            "simulation": {"level": self.level, "validated_against_hardware": False, "note": self.note}}

    def build(self) -> mujoco.MjModel:
        raise NotImplementedError

    def rest(self) -> None:
        """Put the robot in its starting position. Called with the engine locked."""

    def begin(self) -> None:
        """Start the physics, from a saved moment if there is one."""
        assert self.engine
        if "snapshot" in self.config:
            self.restore(self.config["snapshot"])
        self.engine.start()

    def disconnect(self) -> None:
        if self.engine:
            self.engine.close()

    # --- Copies, for rehearsing a task in another process ---

    def memory(self) -> Json:
        """What the driver itself has to remember besides the physics."""
        return {}

    def recall(self, saved: Json) -> None:
        """Takes back what ``memory`` returned."""

    def snapshot(self) -> Json:
        e = self.e
        with e.lock:
            state = np.empty(mujoco.mj_stateSize(e.model, STATE))
            mujoco.mj_getState(e.model, e.data, state, STATE)
            mujoco.mj_forward(e.model, e.data)  # as in ``restore``, so that both go on from the same numbers
            return {"physics": base64.b64encode(state.tobytes()).decode(), "memory": self.memory()}

    def restore(self, saved: Json) -> None:
        assert self.engine
        m, d, state = self.engine.model, self.engine.data, np.frombuffer(base64.b64decode(saved["physics"]))
        if len(state) != mujoco.mj_stateSize(m, STATE):
            raise DriverError("INVALID_CONFIG", "This snapshot belongs to another model.")
        mujoco.mj_setState(m, d, state, STATE)
        mujoco.mj_forward(m, d)
        self.recall(saved["memory"])

    def get_status(self) -> Json:
        if self.fault == "disconnect":
            return {"health": "fault", "connection": "lost", "message": "The simulated controller stopped answering."}
        e = self.e
        return {"health": "warning" if self.fault or e.behind > 20 else "ok", "connection": "ok", "message": f"Injected fault: {self.fault}" if self.fault else "",
                "simulation": {"time_s": round(float(e.data.time), 3), "speed": e.speed, "resting": e.idle, "late_ticks": e.behind}}

    def objects(self) -> Json:
        out = {}
        for name in self.e.objects():
            p, q = self.e.pose(name)
            out[name] = {"position": value(rounded(p), "m", "world"), "orientation": orientation(q)}
        return out

    def scene(self) -> Json:
        return self.e.scene()

    def query(self, name: str, params: Json) -> Any:
        e = self.e
        if name == "scene":
            return self.scene()
        if name == "snapshot":
            return self.snapshot()
        if name == "camera":
            if self.fault == "camera":
                raise DriverError("SENSOR_FAILURE", "The camera does not deliver pictures.")
            return e.picture(str(params.get("name", "overview")), int(params.get("width", 640)), int(params.get("height", 480)), bool(params.get("depth", False)))
        if name == "recordings":
            return [{k: v for k, v in r.items() if k != "poses"} for r in e.recordings.values()]
        if name == "recording":
            if params.get("task") not in e.recordings:
                raise DriverError("UNKNOWN_RECORDING", "There is no recording of that task. The last eight are kept.")
            return e.recordings[params["task"]]
        return super().query(name, params)

    def half_height(self, name: str) -> float:
        g = self.e.model.geom(name)
        return float(g.size[1] if g.type[0] == mujoco.mjtGeom.mjGEOM_CYLINDER else g.size[2])

    def clear_fault(self) -> None:
        """Undo injected faults by copying the untouched values back."""
        fresh, m = self.build(), self.e.model
        with self.e.lock:
            for field in ("geom_friction", "actuator_forcerange", "actuator_gainprm", "actuator_biasprm", "dof_damping"):
                getattr(m, field)[:] = getattr(fresh, field)
        self.fault = None

    def after_reset(self) -> None:
        """Forget anything remembered about the old scene."""

    @capability("sim.reset", motion=False, exclusive=["motion"], description="Put every object and the robot back where they started.")
    def reset(self, run: Execution) -> Json:
        e = self.e
        with e.lock:
            mujoco.mj_resetData(e.model, e.data)
            self.clear_fault()
            self.after_reset()
            self.rest()
        e.wake()
        return {"reset": True}

    @capability("sim.set_speed", motion=False, params={"speed": {"type": "number", "unit": "1", "min": 0.1, "max": 20, "required": True}}, description="Run the simulation slower or faster than real time.")
    def set_speed(self, run: Execution, speed: float) -> Json:
        self.e.speed = speed
        return {"speed": speed}

    @capability("sim.place_object", motion=False, exclusive=["motion"], params={"object_id": {"type": "string", "required": True}, "position": {**WORLD, "required": True, "min": [-6, -6, 0], "max": [6, 6, 2]},
                                                                                "yaw": {"type": "number", "unit": "rad"}}, description="Move an object by hand, as if a person had done it.")
    def place_object(self, run: Execution, object_id: str, position: Json, yaw: Json | None = None) -> Json:
        if object_id not in self.e.objects():
            raise TaskFailed("UNKNOWN_OBJECT", f"There is no object called {object_id}.")
        a = (yaw or {"value": 0})["value"] / 2
        x, y, z = position["value"]
        self.e.place(object_id, (x, y, max(z, self.half_height(object_id) + 0.001)), (math.cos(a), 0, 0, math.sin(a)))
        self.e.sleep(run, 0.4)
        return {"object": object_id, "position": value(rounded(self.e.pose(object_id)[0]), "m", "world")}
