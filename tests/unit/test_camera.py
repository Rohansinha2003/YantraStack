"""The driver for ordinary cameras and the search for them, with folders made by hand and a camera made of numbers."""

import base64
import json
import subprocess
import time

import cv2
import numpy as np
import pytest
from yantrastack import discovery
from yantrastack.driver import DriverError
from yantrastack.drivers import camera


class Fake:
    """Gives pictures whose brightness counts them. ``broken`` pulls the plug."""

    def __init__(self, size=(1280, 720), rate=100):
        self.size, self.rate, self.n, self.broken, self.released = size, rate, 0, False, False

    def read(self):
        time.sleep(1 / self.rate)
        self.n += 1
        return (False, None) if self.broken else (True, np.full((self.size[1], self.size[0], 3), self.n % 250, np.uint8))

    def release(self):
        self.released = True


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.setattr(camera, "WARM_UP_S", 0.05)
    monkeypatch.setattr(discovery, "cameras", lambda: [{"path": "Front", "number": 0, "product": "Front", "manufacturer": None}, {"path": "Side", "number": 1, "product": "Side", "manufacturer": "ACME"}])
    d = camera.CameraDriver()
    d.opened, d.lost = [], []
    d.open = lambda: d.opened.append(Fake()) or d.opened[-1]
    d._notify = lambda method, params: d.lost.append(params)
    yield d
    d.shutdown()


def shot(d, **params):
    answer = d.query("camera", params)
    return answer, cv2.imdecode(np.frombuffer(base64.b64decode(answer["image"]), np.uint8), cv2.IMREAD_COLOR)


def test_pictures_are_new_and_never_stretched(driver):
    driver.initialize("eye", {"port": "Side"})
    assert driver.connect() == {"model": "Side", "manufacturer": "ACME"}
    answer, picture = shot(driver)
    assert (answer["width"], answer["height"]) == (1280, 720) == picture.shape[1::-1] and answer["encoding"] == "jpeg" and answer["simulated"] is False
    assert "depth" not in answer and "position" not in answer, "nobody knows where this camera stands"
    small, picture = shot(driver, width=640, height=480, depth=True)
    assert (small["width"], small["height"]) == (640, 360) == picture.shape[1::-1]
    time.sleep(0.3)
    before = driver.opened[0].n
    _, picture = shot(driver)
    assert picture.mean() > before - 1, "a picture from before the question"
    assert len(driver.opened) == 1
    state = driver.read_state()["channels"]["camera"]
    assert state["on"] and state["width"] == {"value": 1280, "unit": "px"}


def test_it_is_off_while_nobody_looks(driver, monkeypatch):
    monkeypatch.setattr(camera, "IDLE_S", 0.2)
    driver.initialize("eye", {})
    driver.connect()
    time.sleep(0.5)
    assert driver.opened[0].released and not driver.read_state()["channels"]["camera"]["on"] and driver.get_status()["connection"] == "ok" and not driver.lost
    shot(driver)
    assert len(driver.opened) == 2, "it is switched on again for the next picture"


def test_an_unplugged_camera_is_reported(driver):
    driver.initialize("eye", {})
    driver.connect()
    driver.opened[0].broken = True
    with pytest.raises(DriverError) as e:
        for _ in range(3):
            driver.query("camera", {})
            driver.opened[-1].broken = True
    assert e.value.code == "SENSOR_FAILURE"
    time.sleep(0.05)
    assert driver.lost[0] == {"state": "lost", "reason": "The camera stopped delivering pictures."}


def test_a_camera_that_hangs_does_not_hang_the_caller(driver, monkeypatch):
    monkeypatch.setattr(camera, "PATIENCE_S", 0.3)
    driver.initialize("eye", {})
    driver.connect()
    driver.opened[0].rate = 0.5
    time.sleep(0.05)
    begin = time.monotonic()
    with pytest.raises(DriverError, match="has not delivered a picture"):
        driver.query("camera", {})
    assert time.monotonic() - begin < 1


def test_wrong_questions_are_refused(driver):
    driver.initialize("eye", {"port": "Back"})
    with pytest.raises(DriverError, match="There are: Front, Side"):
        driver.connect()
    assert not driver.opened, "a camera that was not meant stays off"
    for params, code in (({"name": "top"}, "UNKNOWN_CAMERA"), ({"width": 5}, "OUT_OF_RANGE"), ({"height": 9000}, "OUT_OF_RANGE")):
        with pytest.raises(DriverError) as e:
            driver.query("camera", params)
        assert e.value.code == code
    driver.port = "1"
    assert driver.find()["product"] == "Side"


def test_linux_lists_cameras_and_nothing_else(tmp_path):
    usb = tmp_path / "sys/devices/usb1/1-2"
    files = {"idVendor": "046d\n", "idProduct": "082d\n", "manufacturer": "ACME\n", "product": "Webcam\n"}
    (usb / "1-2:1.0/video4linux").mkdir(parents=True)
    for name, content in files.items():
        (usb / name).write_text(content)
    codec = tmp_path / "sys/devices/platform/codec"
    codec.mkdir(parents=True)
    nodes = tmp_path / "sys/class/video4linux"
    for name, index, title, parent in (("video10", "0", "bcm2835-codec-decode", codec), ("video2", "0", "HD Pro Webcam", usb / "1-2:1.0"), ("video3", "1", "HD Pro Webcam", usb / "1-2:1.0")):
        (nodes / name).mkdir(parents=True)
        (nodes / name / "index").write_text(index + "\n")
        (nodes / name / "name").write_text(title + "\n")
        (nodes / name / "device").symlink_to(parent)
    assert discovery.cameras(tmp_path) == [{"kind": "camera", "path": "/dev/video2", "number": 2, "vid": "046d", "pid": "082d", "manufacturer": "ACME", "product": "HD Pro Webcam", "location": "1-2"}]
    assert discovery.cameras(tmp_path / "nothing") == []


def test_macos_counts_cameras_as_opencv_does(monkeypatch):
    said = {"SPCameraDataType": [{"_name": "Desk", "spcamera_unique-id": "0x2"}, {"_name": "Twin", "spcamera_unique-id": "0x3"}, {"_name": "Built in", "spcamera_unique-id": "0x1"}, {"_name": "Twin", "spcamera_unique-id": "0x4"}]}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(said)))
    assert [(c["number"], c["path"], c["product"]) for c in discovery._mac_cameras()] == [(0, "Built in", "Built in"), (1, "Desk", "Desk"), (2, "0x3", "Twin"), (3, "0x4", "Twin")]
