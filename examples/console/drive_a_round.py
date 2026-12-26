"""Visits two stations and returns to the dock, around everything in the way."""
# For: MobileBase

from yantrastack import App

app = App()
robot = app.robot()
current = []
app.on_stop(lambda: current and current[0].cancel())

for station in ("station_a", "station_b", "dock"):
    current[:] = [robot.tasks.navigate_to(destination=station, timeout_s=180)]
    result = current[0].run(simulation=robot.simulated)
    if not result.ok:
        raise SystemExit(f"{station}: {result}")
    charge = robot.read("battery")["battery"]["charge"]
    app.log(f"Reached {station} after {result.duration_s:.0f} s, battery at {charge['value']:.0f} %")
