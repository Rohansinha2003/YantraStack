import os
import time

from yantrastack.driver import ConnectionLost, ControlLost, Driver, TaskFailed, capability, refuse, serve

POSITION = {"target": {"type": "vector3", "unit": "m", "frame": "world", "min": [-1, -1, 0], "max": [1, 1, 1], "required": True}}


STEERING = {"speed": {"type": "number", "unit": "m/s", "min": -0.2, "max": 0.4, "required": True}, "turn_rate": {"type": "number", "unit": "rad/s", "min": -1, "max": 1, "required": True}}


class Rig(Driver):
    scene = 1
    follows = 0.0, 0.0

    def descriptor(self):
        mode = self.config.get("mode")
        d = {"manufacturer": "Test", "model": "Rig", "hardware_revision": "A", "firmware_version": "1", "protocol": "none", "simulated": mode == "liar",
             "frames": ["world"], "units": {}, "limits": {}, "calibration": {"status": "calibrated" if self.config.get("calibrated", True) else "uncalibrated", "revision": self.config.get("revision", "r1")}}
        if mode == "incomplete":
            del d["limits"]
        if mode == "pretender":
            d["interfaces"] = ["Device", "RoboticArm"]
        return d

    def connect(self):
        if self.config.get("mode") == "crash":
            os._exit(9)
        if self.config.get("mode") == "chatter":
            os.write(1, b"this is not JSON\n")

    def discover_capabilities(self):
        caps = super().discover_capabilities()
        if self.config.get("mode") == "undeclared":
            caps.append({"name": "laser.fire", "physical_motion": False})
        return caps

    def validate_command(self, capability, args):
        if self.config.get("mode") == "thinker":  # longer than the heartbeat may be missing
            time.sleep(2.2)
        if capability == "arm.move" and args["target"]["value"][0] > 0.9:
            return refuse("OUT_OF_REACH", "Too far away.")
        return {"valid": True, "issues": [], "basis": f"scene-{self.scene}", "duration_s": 1}

    @capability("arm.move", motion=True, exclusive=["motion"], params=POSITION, pausable=True)
    def move(self, run, target):
        x = target["value"][0]
        if x == 0.5:
            raise TaskFailed("SLIPPED", "The part slipped.")
        if x == 0.6:
            raise ConnectionLost("The cable came out.")
        if x == 0.7:
            raise ValueError("a bug in the driver")
        if x == 0.8:
            os._exit(3)
        if x == 0.9:
            raise ControlLost("RUNAWAY", "The axis went past its target.")
        for i in range(20):
            run.running.wait()
            run.progress(i / 20, "Moving")
            run.sleep(0.05 if x else 0.005)
        Rig.scene += 1
        return {"position": target}

    @capability("arm.hold", motion=True, exclusive=["motion"])
    def hold(self, run):
        """Ignores every request to stop."""
        while True:
            time.sleep(0.05)

    @capability("base.follow_velocity", motion=True, exclusive=["motion"], params={"linger": {"type": "number", "unit": "s", "min": 0.1, "max": 5}}, steering=STEERING)
    def follow(self, run, linger=None):
        heard = time.monotonic()
        while time.monotonic() - heard < (linger["value"] if linger else 1):
            run.sleep(0.02)
            wanted = run.wanted()
            self.follows = (wanted["speed"]["value"], wanted["turn_rate"]["value"]) if wanted else (0.0, 0.0)
            heard = time.monotonic() if wanted else heard
        return {"updates": run.updates}

    def read_state(self, channels=None):
        return {"channels": {"base": {"speed": {"value": self.follows[0], "unit": "m/s"}, "turn_rate": {"value": self.follows[1], "unit": "rad/s"}}}}

    @capability("io.read", motion=False)
    def io(self, run):
        return {"value": 1}


if __name__ == "__main__":
    serve(Rig())
