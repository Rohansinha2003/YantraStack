"""Watches the battery of any robot that reports one."""

import time
from collections import deque

from yantrastack import App

app = App()
robot = app.robot()
seconds, low = app.args.get("seconds", 0), app.args.get("low", 25)
history, started, warned = deque(maxlen=300), time.monotonic(), False

while not seconds or time.monotonic() - started < seconds:
    battery = robot.read("battery")["battery"]
    charge = battery["charge"]["value"]
    history.append((time.monotonic(), charge))
    volts = battery.get("voltage")  # not every battery reports one
    text = f"{charge:.1f} %" + (f" at {volts['value']:.1f} V" if volts else "") + (", charging" if battery["charging"] else "")
    age, used = history[-1][0] - history[0][0], history[0][1] - charge
    if age > 5 and used > 0.05:
        text += f", about {charge / used * age / 60:.0f} min left at this rate"
    app.log(text)
    if charge < low and not battery["charging"] and not warned:
        app.log(f"WARNING: below {low} %. Send the robot to its charger.")
        warned = True
    if not app.sleep(1):
        break
