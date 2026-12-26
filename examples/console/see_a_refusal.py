"""Asks an arm for things it must refuse, and shows how a program hears about it."""
# For: RoboticArm

from yantrastack import App, YantraError, metres, millimetres

app = App()
robot = app.robot()

for wish, target in (("two metres away", metres([2, 0, 0.2], "world")), ("inside the table", metres([0, 0, -0.1], "world"))):
    plan = robot.tasks.move_to(target=target).plan()
    app.log(f"A point {wish}: {'possible' if plan.valid else plan.reason}")

# Units are never converted silently, and nothing is translated into something similar.
for name, args in (("arm.move_to", {"target": millimetres([100, 0, 200], "world")}), ("base.navigate_to", {"destination": "dock"})):
    try:
        robot.tasks.create(name, **args).plan()
    except YantraError as error:
        app.log(f"{name}: {error.message} [{error.code}]")
