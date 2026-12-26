"""Runs planned steps on a private copy of the simulation, starting from the present moment.

The copy is a separate process. The device itself is only read, never moved. Physical machines have
no copy, and then the proposal says that it was not rehearsed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from yantrastack.conformance import Process, Refused
from yantrastack.errors import YantraError
from yantrastack.robot import Robot

Json = dict[str, Any]


def rehearse(robot: Robot, steps: list[tuple[str, Json]], timeout_s: float = 90) -> Json:
    """Returns {"possible", "ok", "steps": [{"ok", "duration_s", "result" or "error", "plan"}]}."""
    if not robot.simulated:
        return {"possible": False, "ok": None, "reason": "There is no simulated copy of this machine.", "steps": []}
    try:
        saved = robot.query("snapshot")
        driver = robot.runtime.call("drivers.get", name=robot.driver)
    except YantraError as exc:
        return {"possible": False, "ok": None, "reason": f"This device cannot be copied: {exc.message}", "steps": []}
    folder = Path(driver["path"])
    process = Process(folder, json.loads((folder / "driver.json").read_text()))
    results: list[Json] = []
    try:
        process.call("initialize", protocol=1, device_id=f"{robot.id}-rehearsal", config={**robot.config, "speed": 0, "snapshot": saved})
        process.call("connect", timeout=60)
        for i, (capability, args) in enumerate(steps):
            plan = process.call("validate_command", capability=capability, args=args)
            if not plan["valid"]:
                results.append({"ok": False, "duration_s": 0.0, "error": plan["issues"][0], "plan": plan})
                break
            begin = process.call("get_status")["simulation"]["time_s"]
            process.call("execute", task=f"step-{i}", capability=capability, args=args, basis=plan["basis"])
            done = process.outcome(f"step-{i}", timeout_s)
            if done is None:
                results.append({"ok": False, "duration_s": timeout_s, "error": {"code": "TIMEOUT", "message": f"The rehearsal did not finish within {timeout_s:g} s."}, "plan": plan})
                break
            took = round(process.call("get_status")["simulation"]["time_s"] - begin, 2)
            ok = done["outcome"] == "completed"
            results.append({"ok": ok, "duration_s": took, "plan": plan, **({"result": done.get("result")} if ok else {"error": done.get("error") or {"code": done["outcome"].upper(), "message": f"The step was {done['outcome']}."}})})
            if not ok:
                break
    except (Refused, AssertionError) as exc:
        results.append({"ok": False, "duration_s": 0.0, "error": {"code": getattr(exc, "code", "") or "REHEARSAL_FAILED", "message": str(exc)}, "plan": None})
    finally:
        process.close()
    return {"possible": True, "ok": len(results) == len(steps) and all(r["ok"] for r in results), "steps": results}
