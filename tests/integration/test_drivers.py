"""Every driver that comes with YantraStack keeps the promises of the conformance suite, and the computer drivers work in a runtime."""

import json
import sys

import pytest
import yantrastack as y
from conftest import ROOT, Daemon, raises
from yantra_ai.vision import detect, grab
from yantrastack import conformance

CAMERA = ROOT / "drivers/cameras/camera"  # never started here: that would switch on the camera of whoever runs the tests
DRIVERS = [*sorted(p.parent for p in (ROOT / "drivers").rglob("driver.json") if p.parent != CAMERA), ROOT / "tests/drivers/minimal", ROOT / "tests/drivers/painted-camera"]
MODELS = [("sim-arm", "scara"), ("sim-arm", "gantry"), ("sim-mobile", "quadruped")]  # besides the usual one


@pytest.mark.parametrize(("folder", "model"), [*((d, None) for d in DRIVERS), *((ROOT / "drivers/virtual" / d, model) for d, model in MODELS)], ids=lambda p: getattr(p, "name", p) or "usual")
def test_shipped_drivers_conform(folder, model):
    manifest = json.loads((folder / "driver.json").read_text())
    if any(p.get("required") for p in manifest.get("config", {}).values()):
        pytest.skip("needs a board on a port")
    report = conformance.run(folder, ({"speed": 0} if "speed" in manifest.get("config", {}) else {}) | ({"model": model} if model else {}))
    assert report.passed, [(c.name, c.message) for c in report.checks if c.result == "fail"]
    assert any(c.name == "reads its state" and c.message != "no channels" for c in report.checks)


@pytest.fixture
def pi(runtime):
    runtime.call("devices.add", device="pi-1", driver="virtual-pi", config={"room": {"value": 30, "unit": "degC"}})
    return y.Robot.connect("pi-1", runtime)


def test_a_virtual_raspberry_pi(pi):
    assert pi.simulated and pi.info["model"] == "Raspberry Pi 5 Model B" and pi.interfaces == ["SimulatedDevice", "Device", "Sensor", "IMU"]
    sensors = Daemon.until(lambda: (s := pi.read("sensors")["sensors"]).get("processor") and s)
    assert sensors["bme280_temperature"]["value"] == pytest.approx(30, abs=1) and sensors["bme280_pressure"]["unit"] == "Pa"
    assert 40 < sensors["processor_temperature"]["value"] < 75 and sensors["door"] == {"value": 1, "unit": "1"}
    assert pi.read("imu")["imu"]["acceleration"]["value"][2] == pytest.approx(9.81, abs=0.2)
    assert pi.tasks.identify().run().data == {"pulses": 3}
    assert pi.tasks.set_input(input="door", high=False).run().ok and pi.read("sensors")["sensors"]["door"]["value"] == 0
    assert pi.tasks.set_input(input="window", high=False).run().error["code"] == "UNKNOWN_INPUT"


def test_a_sensor_that_fails_is_a_warning_and_the_rest_goes_on(runtime, pi):
    pi.tasks.inject_fault(fault="sensor").run()
    status = Daemon.until(lambda: "sensors" in pi.read("sensors") and (s := pi.status())["health"] == "warning" and s)
    assert "bme280_temperature stopped answering" in status["status"]["message"].lower()
    now = pi.read("sensors")["sensors"]
    assert "bme280_temperature" not in now and "processor_temperature" in now
    lost = {e["data"]["data"]["sensor"] for e in runtime.call("events.recent", limit=50) if e["topic"] == "device.event" and e["data"]["name"] == "sensor_lost"}
    assert lost == {"bme280_temperature", "bme280_humidity", "bme280_pressure"}


def test_heat_low_supply_and_a_lost_board(runtime, pi):
    pi.tasks.inject_fault(fault="undervoltage").run()
    assert "power supply" in Daemon.until(lambda: (s := pi.status())["health"] == "warning" and s)["status"]["message"]
    pi.tasks.inject_fault(fault="overheat").run()
    assert "slows down" in Daemon.until(lambda: "slows" in (s := pi.status())["status"]["message"] and s, 20)["status"]["message"]
    pi.tasks.inject_fault(fault="disconnect").run()
    Daemon.until(lambda: runtime.call("devices.get", device="pi-1")["link"] != "online")


def test_wrong_lines_are_refused_with_a_reason(runtime):
    runtime.call("devices.add", device="pi-2", driver="virtual-pi", config={"inputs": "door=GPIO99"}, auto_connect=False)
    with raises("UNKNOWN_LINE"):
        runtime.call("devices.connect", device="pi-2")


def test_this_computer_is_real_hardware_that_only_reads(runtime):
    runtime.call("devices.add", device="here", driver="computer")
    here = y.Robot.connect("here", runtime)
    assert not here.simulated and set(here.interfaces) <= {"Device", "Sensor", "Battery", "IMU"} and "SimulatedDevice" not in here.interfaces
    sensors = Daemon.until(lambda: (s := here.read("sensors")["sensors"]).get("processor") and s)
    assert all(0 <= sensors[k]["value"] <= 100 for k in ("processor", "memory", "disk"))
    assert not any(here.describe(c)["physical_motion"] for c in here.capabilities()), "no approval is needed to look at a computer"
    assert ("Battery" in here.interfaces) == ("battery" in here.read())


def test_an_ordinary_camera_from_plugging_in_to_pulling_the_plug(home):
    """The list of what is plugged in comes from a stand-in, so that this computer's own camera stays off."""
    plug, python = home / "plug", home / "python"
    plug.touch()
    (home / "ports.json").write_text(json.dumps({"ports": [{"kind": "camera", "path": "painted", "product": "Painted camera"}, {"kind": "serial", "path": "/dev/none", "vid": "ffff", "pid": "ffff", "product": None}]}) + "\n")
    python.write_text(f'#!/bin/sh\ncase "$*" in *yantrastack.discovery*) cat "{home}/ports.json"; exec cat >/dev/null;; esac\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    d = Daemon(home, {"runtime.python": str(python), "runtime.discovery": True}).start()
    try:
        runtime = d.connect()
        camera, board = Daemon.until(lambda: runtime.call("devices.discover"))
        assert {"driver": "camera", "name": "Painted camera"} in camera["matches"] and camera["device"] is None and board["matches"] == []
        runtime.call("devices.add", device="eye", driver="painted-camera", config={"port": "painted", "plug": str(plug)})
        assert runtime.call("devices.discover")[0]["device"] == "eye"
        eye = y.Robot.connect("eye", runtime)
        assert eye.info["model"] == "Painted camera" and eye.info["cameras"] == ["main"] and eye.capabilities() == []
        frame = grab(eye)
        assert frame.camera == "main" and frame.depth is None and frame.bgr.shape == (360, 640, 3) and frame.bgr[30, :, 2].max() > 200
        with raises("NO_DEPTH"):
            detect(frame)
        plug.unlink()
        Daemon.until(lambda: runtime.call("devices.get", device="eye")["link"] != "online")
        plug.touch()
        Daemon.until(lambda: runtime.call("devices.get", device="eye")["link"] == "online", 30)
        assert grab(eye).bgr.any()
    finally:
        d.stop()
