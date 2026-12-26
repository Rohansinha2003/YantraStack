"""What two robots see and can do, without a runtime. Shared by the tests of the language part."""

import numpy as np
from yantra_ai.intent import ACTIONS, Context
from yantra_ai.scene import Item, Place, Scene
from yantra_ai.vision import Detection, Frame

FRAME = Frame(np.zeros((8, 8, 3), np.uint8), None, 1.0, (4, 4), np.zeros(3), np.eye(3), 0.0, True)
BLUE, ORANGE, RED, GREEN = 1, 2, 3, 4


def thing(number, colour, shape, x, y, size=(0.04, 0.04, 0.04), place="table", z=0.02):
    return Item(number, Detection(colour, shape, np.array([x, y, z]), size, 0.0, 0.95, (10, 10, 20, 20)), place)


def arm():
    items = [thing(BLUE, "blue", "block", -0.19, 0.13), thing(ORANGE, "orange", "block", -0.15, -0.14, (0.036, 0.036, 0.036)), thing(RED, "red", "box", -0.02, -0.15, (0.06, 0.04, 0.05)), thing(GREEN, "green", "cylinder", 0.08, -0.06)]
    places = {"shelf_1": Place("shelf_1", "First shelf", (0, 0.17, 0.04), (0.24, 0.05), 3), "shelf_2": Place("shelf_2", "Second shelf", (0, 0.23, 0.08), (0.24, 0.05), 3), "tray": Place("tray", "Tray at the far end", (0.25, -0.14, 0.004), (0.2, 0.14), 3)}
    return Context({"id": "arm", "model": "Arm", "simulated": True}, {n: a for n, a in ACTIONS.items() if n not in ("navigate", "identify")}, Scene(items, places, FRAME), {})


def rover():
    places = {"dock": Place("dock", "Charging dock", (0, 0, 0)), "station_a": Place("station_a", "Station A", (1, 0, 0)), "station_b": Place("station_b", "Station B", (2, 0, 0)), "shelf_aisle": Place("shelf_aisle", "Shelf aisle", (3, 0, 0))}
    return Context({"id": "rover", "model": "Rover", "simulated": True}, {"navigate": ACTIONS["navigate"]}, Scene([], places, None), {"battery": {"value": 0.92, "unit": "1", "quality": "simulated"}})
