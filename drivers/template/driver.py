"""A complete, working driver for a device that only exists in memory. Replace it step by step."""

from yantrastack.driver import Driver, Execution, TaskFailed, capability, refuse, serve, value


class Counter(Driver):
    def descriptor(self):
        """Describe the device. Report only what you know, and never call hardware simulated."""
        return {
            "manufacturer": "Example", "model": "Counter", "hardware_revision": "none", "firmware_version": "none", "protocol": "in memory",
            "simulated": True, "frames": [], "units": {"count": "1"}, "limits": {"count": 1000},
            "calibration": {"status": "not-applicable", "revision": ""}}

    def connect(self):
        """Open the device here. Raise DriverError if it does not answer."""
        self.count = self.config.get("start", 0)

    def get_status(self):
        """Called about once a second. Say connection: lost when the device stops answering."""
        return {"health": "ok", "connection": "ok"}

    def read_state(self, channels=None):
        """Every measurement carries its unit. Reading must not change anything."""
        return {"channels": {"sensors": {"count": value(self.count, "1")}}}

    def validate_command(self, capability, args):
        """Check what the declared limits cannot express. The runtime has already checked types, units and ranges."""
        if self.count + args["amount"] > 1000:
            return refuse("OUT_OF_RANGE", f"The counter cannot go above 1000. It is at {self.count}.")
        return {"valid": True, "issues": [], "basis": ""}

    @capability("counter.add", motion=False, exclusive=["counter"], params={"amount": {"type": "integer", "unit": "1", "required": True, "min": 1, "max": 100}})
    def add(self, run: Execution, amount: int):
        """Count up, one step at a time."""
        for i in range(amount):
            run.sleep(0.01)  # stops here when the task is cancelled
            if self.count >= 1000:
                raise TaskFailed("OUT_OF_RANGE", "The counter reached 1000.")
            self.count += 1
            run.progress((i + 1) / amount, "Counting")
        return {"count": self.count}


if __name__ == "__main__":
    serve(Counter())
