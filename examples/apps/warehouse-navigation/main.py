"""Visits stations in order. The robot plans its own path to each one."""

from yantrastack import App

app = App()
robot = app.robot()
route = [s.strip() for s in app.args.get("route", "station_a,station_b,dock").split(",") if s.strip()]
robot.lease(600)  # nobody else drives this robot between two legs
current = []
app.on_stop(lambda: current and current[0].cancel())

for station in route:
    task = robot.tasks.navigate_to(destination=station, timeout_s=180)
    plan = task.plan()
    if not plan.valid:
        app.log(f"{station}: refused, {plan.reason}")
        raise SystemExit(2)
    app.log(f"{station}: {plan.data['distance']['value']:.1f} m, about {plan.duration_s:.0f} s")
    current[:] = [task]
    result = task.run(simulation=robot.simulated)
    if not result.ok:
        app.log(f"{station}: {result}")
        raise SystemExit(1)
    app.log(f"{station}: arrived in {result.duration_s:.0f} s, {result.data['error']['value'] * 100:.1f} cm from the target")
robot.release()
app.log("Route finished")
