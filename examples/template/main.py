from yantrastack import App

app = App()
robot = app.robot()
app.log(f"Hello from {robot.id}, {robot.info['model']}")
for _ in range(app.args.get("count", 5)):
    app.log("reading", **robot.read("sensors"))
    if not app.sleep(1):  # returns False when the application is asked to stop
        break
