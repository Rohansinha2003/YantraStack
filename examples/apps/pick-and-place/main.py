"""Moves one object. Nothing here knows which robot it runs on."""

from yantrastack import App

app = App()
robot = app.robot()
task = robot.tasks.pick_and_place(object_id=app.args.get("object", "orange_block"), destination=app.args.get("destination", "shelf_2"))
app.on_stop(lambda: task.cancel())

plan = task.plan()
if not plan.valid:
    app.log(f"{robot.id} cannot do this: {plan.reason}")
    raise SystemExit(2)
app.log(f"{robot.id} ({robot.info['model']}) needs about {plan.duration_s:.1f} s")
stages = []


def progress(fraction, stage):
    if stage not in stages:
        stages.append(stage)
        app.log(f"{fraction * 100:3.0f} % {stage}")


result = task.run(simulation=robot.simulated, on_progress=progress)
app.log(str(result))
if result.ok:
    app.log(f"Placed {result.data['object']} {result.data['error']['value'] * 1000:.1f} mm from the target")
raise SystemExit(0 if result.ok else 1)
