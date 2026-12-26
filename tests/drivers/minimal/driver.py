import base64
import struct
import zlib

from yantrastack.driver import Driver, serve, value
from yantrastack.interfaces import FLAG, INTERFACES

DECLARED = ["SimulatedDevice", "Device", "Sensor", "Battery", "IMU", "GPS", "Encoder", "LiDAR", "Camera"]
VECTORS = {"position": [0, 0, 0], "orientation": [1, 0, 0, 0], "angular_velocity": [0, 0, 0], "acceleration": [0, 0, 9.81], "ranges": [1.0, None, 2.0]}


def picture(width=64, height=48):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + bytes((x * 4 + y * 5 + (x ^ y) * 3) % 256 for x in range(width)) for y in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class Minimal(Driver):
    def descriptor(self):
        return {"manufacturer": "Tests", "model": "Minimal", "hardware_revision": "-", "firmware_version": "-", "protocol": "none", "simulated": True, "frames": [], "units": {}, "limits": {},
                "calibration": {"status": "not-applicable", "revision": ""}}

    def read_state(self, channels=None):
        out = {}
        for name in DECLARED:
            for channel, values in INTERFACES[name].channels.items():
                out[channel] = {("a" if key == "*" else key): False if unit == FLAG else value(VECTORS.get(key, 1), "1" if unit == "any" else unit.split(" or ")[0]) for key, unit in values.items()}
        return {"channels": {k: v for k, v in out.items() if not channels or k in channels}}

    def query(self, name, params):
        if name == "camera" and not params.get("name"):
            return {"camera": "only", "encoding": "png", "width": 64, "height": 48, "image": base64.b64encode(picture()).decode()}
        return super().query(name, params)


if __name__ == "__main__":
    serve(Minimal())
