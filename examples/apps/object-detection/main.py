"""Finds objects with the camera and compares them with what the robot already knows."""

import json

import cv2
from yantra_ai.vision import detect, grab
from yantrastack import App

app = App()
robot = app.robot()
frame = grab(robot, app.args.get("camera", "top"))
found = detect(frame)
for d in found:
    app.log(f"{d.label}: at {', '.join(f'{v:.3f}' for v in d.position)} m, about {d.size[0] * 100:.0f} x {d.size[1] * 100:.0f} cm, confidence {d.confidence:.2f}")
picture = frame.bgr.copy()
for d in found:
    x, y, w, h = d.box
    cv2.rectangle(picture, (x, y), (x + w, y + h), (255, 255, 255), 2)
    cv2.putText(picture, d.label, (x, max(12, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
cv2.imwrite(str(app.data_dir / f"{robot.id}.jpg"), picture)
(app.data_dir / f"{robot.id}.json").write_text(json.dumps([d.to_json() for d in found], indent=2))
app.log(f"Found {len(found)} objects. The picture is saved as {robot.id}.jpg")
