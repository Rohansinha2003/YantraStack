"""Finds everything that lies on the table and puts it on a shelf with room."""
# For: RoboticArm

from yantrastack import App, YantraError

app = App()
robot = app.robot()
robot.lease(600)  # nobody else moves this robot in between
current = []
app.on_stop(lambda: current and current[0].cancel())

things = [name for name, o in robot.read("objects")["objects"].items() if o["at"] == "table"]
app.log(f"On the table: {', '.join(things) or 'nothing'}")

for thing in things:
    shelf = next((name for name, place in robot.query("locations").items() if name.startswith("shelf") and place["free"]), None)
    if shelf is None or app.stopping.is_set():
        break
    try:
        current[:] = [robot.tasks.pick_and_place(object_id=thing, destination=shelf)]
        app.log(f"{thing} to {shelf}: {current[0].run(simulation=robot.simulated)}")
    except YantraError as error:  # every refusal has a code and a sentence that explains it
        app.log(f"{thing}: {error.message} [{error.code}]")
robot.release()
