"""A health report for any device. It only reads; nothing moves."""

import json
import statistics
import time

from yantrastack import App

app = App()
robot = app.robot()
findings = []

status = robot.status()
if status["health"] != "ok":
    findings.append(f"Health is {status['health']}: {status['status'].get('message', 'no details')}")

times, readings = [], {}
for _ in range(20):
    started = time.perf_counter()
    for name, s in robot.read("sensors").get("sensors", {}).items():
        if isinstance(s.get("value"), int | float):
            readings.setdefault(name, []).append(s["value"])
    times.append((time.perf_counter() - started) * 1000)
    app.sleep(0.05)
if statistics.median(times) > 100:
    findings.append(f"Reading the sensors takes {statistics.median(times):.0f} ms, which is slow.")
for name, values in readings.items():
    if len(values) > 5 and len(set(values)) == 1 and name not in ("supply",):
        findings.append(f"{name} did not change over {len(values)} readings. The sensor may be stuck, or simply steady.")

recent = robot.runtime.call("tasks.list", device=robot.id, limit=50)
bad = [t for t in recent if t["state"] in ("failed", "faulted")]
if bad:
    findings.append(f"{len(bad)} of the last {len(recent)} tasks did not succeed. The latest reason: {bad[0]['error']['message']}")

calibration = robot.info["calibration"]["status"]
if calibration in ("uncalibrated", "expired"):
    findings.append(f"The device is {calibration}, so its measurements are approximate.")

report = {
    "device": robot.id, "model": robot.info["model"], "firmware": robot.info["firmware_version"], "simulated": robot.simulated,
    "read_time_ms": {"median": round(statistics.median(times), 1), "worst": round(max(times), 1)},
    "sensors": {n: {"mean": round(statistics.fmean(v), 3), "spread": round(max(v) - min(v), 3)} for n, v in readings.items()}, "findings": findings}
(app.data_dir / f"{robot.id}.json").write_text(json.dumps(report, indent=2))
app.log(f"{robot.id}: {report['model']}, {'simulated' if robot.simulated else 'hardware'}")
app.log(f"Reading takes {report['read_time_ms']['median']} ms (worst {report['read_time_ms']['worst']} ms)")
for f in findings or ["No problems found."]:
    app.log(f"- {f}")
