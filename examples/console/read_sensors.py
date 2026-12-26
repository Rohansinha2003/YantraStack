"""Reads every sensor of a machine once a second, ten times."""
# For: Sensor

from yantrastack import App

app = App()
robot = app.robot()
app.log(f"{robot.id} is a {robot.info['model']}")

for _ in range(10):
    for name, s in robot.read("sensors")["sensors"].items():
        app.log(f"{name}: {s['value']} {s['unit']} ({s.get('quality', 'no quality given')})")
    if not app.sleep(1):  # False as soon as somebody presses Stop
        break
