"""Sensors that Linux shows as files, read from folders made by hand. The units are those of the kernel's documentation."""

import pytest
from yantrastack.driver import DriverError
from yantrastack.drivers import computer
from yantrastack.drivers.computer import ComputerDriver, Linux, parse_inputs


@pytest.fixture
def tree(tmp_path):
    def add(files):
        for name, content in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(content))
        return Linux(tmp_path)
    return add


def readings(system):
    system.find()
    return {s.name: (round(v, 4), s.unit) for s in system.sources if (v := s.read()) is not None}


def test_a_desktop_computer(tree):
    system = tree({
        "proc/sys/kernel/osrelease": "6.8.0-60-generic\n", "sys/class/dmi/id/sys_vendor": "ACME\n", "sys/class/dmi/id/product_name": "Tower 9\n", "sys/class/dmi/id/product_version": "2\n",
        "sys/class/thermal/thermal_zone0/type": "acpitz\n", "sys/class/thermal/thermal_zone0/temp": "27800\n", "sys/class/thermal/thermal_zone1/type": "x86_pkg_temp\n", "sys/class/thermal/thermal_zone1/temp": "61000\n",
        "sys/class/hwmon/hwmon0/name": "nvme\n", "sys/class/hwmon/hwmon0/temp1_input": "41850\n", "sys/class/hwmon/hwmon0/temp1_label": "Composite\n",
        "sys/class/hwmon/hwmon1/name": "coretemp\n", "sys/class/hwmon/hwmon1/temp2_input": "58000\n", "sys/class/hwmon/hwmon1/temp3_input": "59000\n",
        "sys/class/hwmon/hwmon2/name": "acpitz\n", "sys/class/hwmon/hwmon2/temp1_input": "27800\n",  # the thermal zone once more
        "sys/class/hwmon/hwmon3/name": "nct6798\n", "sys/class/hwmon/hwmon3/in0_input": "840\n", "sys/class/hwmon/hwmon3/fan1_input": "1210\n",
        "proc/meminfo": "MemTotal:       16000000 kB\nMemFree:         1000000 kB\nMemAvailable:   12000000 kB\n"})
    assert system.identity() == {"manufacturer": "ACME", "model": "Tower 9", "hardware_revision": "2", "firmware_version": "Linux 6.8.0-60-generic"}
    assert readings(system) == {"acpitz_temperature": (27.8, "degC"), "processor_temperature": (61.0, "degC"), "nvme_composite_temperature": (41.85, "degC"),
                                "coretemp_2_temperature": (58.0, "degC"), "coretemp_3_temperature": (59.0, "degC"), "nct6798_fan": (1210.0, "1/min")}, "the voltage of a mainboard has no known scale"
    assert system.memory() == 25.0
    assert system.battery() is None and system.light() is None and not system.low_supply() and system.imu() == {}


def test_sensors_on_the_pins_of_a_board(tree):
    iio = "sys/bus/iio/devices/iio:device"
    system = tree({
        "proc/device-tree/model": "NVIDIA Jetson Orin Nano Developer Kit\0",
        f"{iio}0/name": "ads1115\n", f"{iio}0/in_voltage0_raw": "17600\n", f"{iio}0/in_voltage0_scale": "0.187500\n", f"{iio}0/in_voltage1_raw": "-20\n", f"{iio}0/in_voltage1_scale": "0.125\n", f"{iio}0/in_voltage0-voltage1_raw": "5\n",
        f"{iio}1/name": "lsm6dso\n", **{f"{iio}1/in_{k}_{a}_raw": v for k, row in (("accel", (0, 0, 16393)), ("anglvel", (100, 0, -100))) for a, v in zip("xyz", row, strict=True)},
        f"{iio}1/in_accel_scale": "0.000598205\n", f"{iio}1/in_anglvel_scale": "0.000152716\n", f"{iio}1/in_temp_raw": "512\n", f"{iio}1/in_temp_offset": "6400\n", f"{iio}1/in_temp_scale": "3.90625\n",
        f"{iio}2/name": "bme280\n", f"{iio}2/in_pressure_input": "101.325\n", f"{iio}2/in_humidityrelative_input": "45210\n", f"{iio}2/in_temp_input": "21540\n", f"{iio}2/in_temp_raw": "99\n",
        "sys/class/hwmon/hwmon0/name": "ina219\n", "sys/class/hwmon/hwmon0/in1_input": "12060\n", "sys/class/hwmon/hwmon0/curr1_input": "850\n", "sys/class/hwmon/hwmon0/power1_input": "10240000\n"})
    assert system.identity()["manufacturer"] == "NVIDIA"
    assert readings(system) == {"ads1115_voltage0": (3.3, "V"), "ads1115_voltage1": (-0.0025, "V"), "lsm6dso_temperature": (27.0, "degC"), "bme280_pressure": (101325.0, "Pa"), "bme280_humidity": (45.21, "%"),
                                "bme280_temperature": (21.54, "degC"), "ina219_voltage": (12.06, "V"), "ina219_current": (0.85, "A"), "ina219_power": (10.24, "W")}
    motion = system.imu()
    assert motion["acceleration"]["value"][2] == pytest.approx(9.80638, abs=1e-4) and motion["acceleration"]["unit"] == "m/s^2"
    assert motion["angular_velocity"]["value"] == pytest.approx([0.01527, 0, -0.01527], abs=1e-5)


def test_a_raspberry_pi_and_its_batteries(tree):
    supply = "sys/class/power_supply/"
    system = tree({"proc/device-tree/model": "Raspberry Pi 4 Model B Rev 1.5\0", "sys/class/hwmon/hwmon1/name": "rpi_volt\n", "sys/class/hwmon/hwmon1/in0_lcrit_alarm": "1\n",
                   f"{supply}hid-mouse/type": "Battery\n", f"{supply}hid-mouse/scope": "Device\n", f"{supply}hid-mouse/capacity": "5\n",
                   f"{supply}max17048/type": "Battery\n", f"{supply}max17048/capacity": "83\n", f"{supply}max17048/voltage_now": "4021250\n", f"{supply}max17048/status": "Discharging\n"})
    assert system.identity() | {"firmware_version": ""} == {"manufacturer": "Raspberry Pi", "model": "Raspberry Pi 4 Model B", "hardware_revision": "1.5", "firmware_version": ""}
    assert system.low_supply()
    assert system.battery() == {"charge": {"value": 83.0, "unit": "%"}, "voltage": {"value": 4.02, "unit": "V"}, "charging": False}


def test_load_counts_waiting_as_free_time_and_guests_once(tree, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(computer.time, "monotonic", lambda: now[0])
    system = tree({"proc/stat": "cpu  100 0 50 800 50 0 0 0 40 0\ncpu0 1 1 1 1 1 1 1 1\n"})
    assert system.load.percent() is None, "one moment says nothing about load"
    tree({"proc/stat": "cpu  130 0 60 840 70 0 0 0 60 0\n"})  # 40 of 100 ticks in use
    now[0] = 101.0
    assert system.load.percent() == 40.0
    now[0] = 101.2
    tree({"proc/stat": "cpu  900 0 60 840 70 0 0 0 60 0\n"})
    assert system.load.percent() == 40.0, "a fifth of a second is too short to measure"


@pytest.mark.parametrize("told", ["door", "door=", "=GPIO1", "Door=GPIO1", "door=GPIO1:left", "a=GPIO1,a=GPIO2", "a=GPIO1;rm"])
def test_bad_input_lists_are_refused(told):
    with pytest.raises(DriverError, match="digital input"):
        parse_inputs(told)


def test_input_lists():
    assert parse_inputs(" door = GPIO17:up, button=GPIO27 ,") == {"door": ("GPIO17", "up"), "button": ("GPIO27", "")}
    assert parse_inputs("") == {}


def test_a_failing_sensor_is_reported_once_and_noticed_when_it_returns(tree, tmp_path, monkeypatch):
    system = tree({"sys/bus/iio/devices/iio:device0/name": "bme280", "sys/bus/iio/devices/iio:device0/in_temp_input": "21000", "sys/bus/iio/devices/iio:device0/in_humidityrelative_input": ""})
    d, said = ComputerDriver(), []
    monkeypatch.setattr(d, "open_system", lambda: system)
    d._notify = lambda method, params: said.append((params["name"], params["data"]["sensor"]))
    d.initialize("pi", {})
    assert d.connect()["interfaces"] == ["Device", "Sensor"]
    assert d.sensors()["bme280_temperature"] == {"value": 21.0, "unit": "degC"} and not said, "the humidity never answered, so it is not missed"
    file = tmp_path / "sys/bus/iio/devices/iio:device0/in_temp_input"
    file.unlink()
    for _ in range(3):
        assert "bme280_temperature" not in d.sensors()
    assert said == [("sensor_lost", "bme280_temperature")]
    assert d.get_status() == {"health": "warning", "connection": "ok", "message": "Bme280_temperature stopped answering"}
    file.write_text("22000")
    d.sensors()
    assert said[1:] == [("sensor_back", "bme280_temperature")] and d.get_status()["health"] == "ok"


def test_the_light_goes_back_to_what_it_showed_before(tree, tmp_path):
    system = tree({"sys/class/leds/ACT/trigger": "none kbd-scrolllock [mmc0] heartbeat\n", "sys/class/leds/ACT/brightness": "1\n", "sys/class/leds/ACT/max_brightness": "255\n"})
    d = ComputerDriver()
    d.system = system
    assert [c["name"] for c in d.discover_capabilities()] == ["led.identify"]
    seen, switch = [], ComputerDriver.switch
    d.switch = lambda path, to: (seen.append((path.name, to)), switch(path, to))
    from yantrastack.driver import Execution
    run = Execution("t", "led.identify", {})
    run.sleep = lambda seconds: None
    assert d.identify(run) == {"pulses": 3}
    assert seen == [("trigger", "none"), *[("brightness", "255"), ("brightness", "0")] * 3, ("trigger", "mmc0")]
    assert (tmp_path / "sys/class/leds/ACT/trigger").read_text() == "mmc0"
