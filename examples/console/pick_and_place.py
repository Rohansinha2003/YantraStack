"""Puts the orange block on the second shelf, with any arm."""
# For: RoboticArm

from yantrastack import App

app = App()
robot = app.robot()
task = robot.tasks.pick_and_place(object_id="orange_block", destination="shelf_2")
app.on_stop(task.cancel)

plan = task.plan()  # checks reach, limits and collisions; nothing moves
if not plan.valid:
    raise SystemExit(f"{robot.id} cannot do this: {plan.reason}")
app.log(f"This should take {plan.duration_s:.1f} s")

result = task.run(simulation=robot.simulated)
app.log(str(result))
