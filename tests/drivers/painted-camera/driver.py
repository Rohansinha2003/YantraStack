"""The shipped camera driver, except that it paints its pictures: a grey room with a red square that wanders."""

import time
from pathlib import Path

import numpy as np
from yantrastack.driver import serve
from yantrastack.drivers.camera import CameraDriver


class Painted:
    def __init__(self, size, plug):
        self.plug, self.n = plug, 0
        x, y = np.meshgrid(np.arange(size[0]), np.arange(size[1]))
        self.room = np.repeat(((x + y) % 200 + 30).astype(np.uint8)[..., None], 3, axis=2)

    def read(self):
        time.sleep(1 / 30)
        if self.plug and not self.plug.exists():
            return False, None
        self.n += 1
        picture, at = self.room.copy(), self.n * 4 % (self.room.shape[1] - 60)
        picture[40:90, at:at + 50] = (0, 0, 220)
        return True, picture

    def release(self):
        pass


class PaintedCamera(CameraDriver):
    simulated = True

    def find(self):
        return {"path": "painted", "product": "Painted camera", "manufacturer": "Tests", "number": 0}

    def open(self):
        return Painted(self.size, Path(p) if (p := self.config.get("plug")) else None)


if __name__ == "__main__":
    serve(PaintedCamera())
