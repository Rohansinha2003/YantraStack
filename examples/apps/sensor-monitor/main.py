"""Records a device's sensors. Works with any device that reports sensors."""

import csv
import time

from yantrastack import App

app = App()
robot = app.robot()
seconds, hz, hottest = app.args.get("seconds", 0), app.args.get("hz", 1), app.args.get("max_temperature", 70)
path = app.data_dir / f"{robot.id}.csv"
new = not path.exists()
started, warned = time.monotonic(), False

with path.open("a", newline="") as f:
    out = csv.writer(f)
    if new:
        out.writerow(["time", "sensor", "value", "unit", "quality"])
    while not seconds or time.monotonic() - started < seconds:
        sensors = robot.read("sensors")["sensors"]
        for name, s in sensors.items():
            out.writerow([f"{time.time():.3f}", name, s["value"], s["unit"], s.get("quality", "")])
        f.flush()
        app.log(", ".join(f"{name} {s['value']} {s['unit']}" for name, s in sensors.items()))
        t = sensors.get("temperature")
        hot = bool(t) and t["unit"] == "degC" and t["value"] > hottest
        if hot and not warned:
            app.log(f"WARNING: the temperature is above {hottest} degC")
        warned = hot
        if not app.sleep(1 / hz):
            break
app.log(f"Saved to {path.name}")
