"""Takes pictures with a robot's camera and checks that they are usable."""

import base64

import cv2
import numpy as np
from yantrastack import App

app = App()
robot = app.robot()
wanted = {"name": app.args["camera"]} if app.args.get("camera") else {}  # without a name the robot uses its main camera
for i in range(app.args.get("count", 3)):
    frame = robot.query("camera", **wanted)
    camera = frame["camera"]
    data = base64.b64decode(frame["image"])
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    path = app.data_dir / f"{robot.id}-{camera}-{i + 1}.{frame['encoding']}"
    path.write_bytes(data)
    problems = [p for p, bad in (("too dark", grey.mean() < 30), ("too bright", grey.mean() > 235), ("blurred or empty", cv2.Laplacian(grey, cv2.CV_64F).var() < 5)) if bad]
    app.log(f"{path.name}: {image.shape[1]}x{image.shape[0]}, brightness {grey.mean():.0f} of 255, {', '.join(problems) or 'usable'}")
    if not app.sleep(0.5):
        break
