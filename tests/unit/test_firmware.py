"""Firmware packages, and writing one to a board. The programmer is a stand-in, the board is the virtual one."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yantrastack as y
from conftest import binary, raises
from yantrastack import __version__, firmware, packaging
from yantrastack.drivers.micro import convert
from yantrastack.ymp import Link, Refused

HEX = b":10000000000102030405060708090A0B0C0D0E0F78\n:00000001FF\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("YANTRA_HOME", str(tmp_path / "home"))
    packaging.create_key("developer", tmp_path / "home")
    return tmp_path / "home"


@pytest.fixture
def image(home, tmp_path):
    (tmp_path / "firmware.hex").write_bytes(HEX)
    return firmware.package(tmp_path / "firmware.hex", "uno", tmp_path / "uno.yfw")


@pytest.fixture
def board():
    """The firmware itself, running on this computer behind a virtual serial port."""
    process = subprocess.Popen([binary("firmware/host/yantra-micro-host"), "unit-1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    yield process.stdout.readline().strip()
    process.kill()
    process.wait()


@pytest.fixture
def programmer(tmp_path):
    """Accepts avrdude's arguments, and keeps what would have been written."""
    script = tmp_path / "avrdude.py"
    script.write_text(f"""import sys
action = sys.argv[sys.argv.index("-U") + 1].split(":")
if "fail" in sys.argv: sys.exit("not in sync")
if action[1] == "r": open(action[2], "w").write("old program")
else: open({str(tmp_path / 'written')!r}, "wb").write(open(action[2], "rb").read())
""")
    return [sys.executable, str(script)]


def test_a_board_can_be_given_a_name(board):
    link = Link(board)
    try:
        assert link.hello()["uid"] == "unit-1"
        for wrong in ("abc", "x" * 17, "Bench", "a_b_c"):
            with pytest.raises(Refused, match="ID_NOT_STORED"):
                link.request(f"SETID {wrong}")
        link.request("SETID bench-2")
        assert link.hello()["uid"] == "bench-2"
    finally:
        link.close()


def test_a_package_is_checked_before_use(home, image, tmp_path):
    info = firmware.check(image)
    assert (info["board"], info["processor"], info["version"]) == ("uno", "atmega328p", __version__)

    def altered(**changes):
        out = tmp_path / "altered.yfw"
        with zipfile.ZipFile(image) as a, zipfile.ZipFile(out, "w") as b:
            for n in a.namelist():
                b.writestr(n, changes.get(n.split(".")[0], a.read(n)))
        return out
    with raises("INVALID_FIRMWARE"):
        firmware.check(altered(firmware=HEX.replace(b"01", b"02")))
    manifest = json.loads(zipfile.ZipFile(image).read("MANIFEST.json")) | {"board": "mega"}
    with raises("BAD_SIGNATURE"):
        firmware.check(altered(MANIFEST=json.dumps(manifest)))
    (tmp_path / "text.yfw").write_text("hello")
    with raises("INVALID_FIRMWARE"):
        firmware.check(tmp_path / "text.yfw")


def test_the_store_keeps_trusted_packages_only(home, image, tmp_path, monkeypatch):
    about = firmware.add(home, image)
    assert about["signed_by"] == "developer" and about["source"] == "registry"
    assert firmware.add(home, image) == about, "adding it again is harmless"
    (tmp_path / "firmware.hex").write_bytes(HEX + b"\n")
    with raises("VERSION_EXISTS"):
        firmware.add(home, firmware.package(tmp_path / "firmware.hex", "uno", tmp_path / "other.yfw"))
    monkeypatch.setenv("YANTRA_HOME", str(tmp_path / "elsewhere"))
    packaging.create_key("stranger", tmp_path / "elsewhere")
    foreign = firmware.package(tmp_path / "firmware.hex", "nano", tmp_path / "foreign.yfw", "stranger")
    monkeypatch.setenv("YANTRA_HOME", str(home))
    with raises("UNTRUSTED_PUBLISHER"):
        firmware.add(home, foreign)
    assert [a["board"] for a, _ in firmware.packages(home) if a["source"] == "registry"] == ["uno"]


def test_uploading_saves_the_old_program_and_confirms_the_new_one(home, image, board, programmer, tmp_path):
    with raises("WRONG_BOARD"):
        firmware.upload(image, board, tool=programmer)
    assert not (tmp_path / "written").exists()
    done = firmware.upload(image, board, force=True, tool=programmer)
    assert done["version"] == __version__ and (tmp_path / "written").read_bytes() == HEX
    assert Path(done["backup"]).read_text() == "old program"
    with raises("COMMAND_FAILED"):
        firmware.upload(image, board, force=True, tool=[*programmer, "fail"])


def test_an_upload_that_does_not_answer_is_reported(home, tmp_path, board, programmer, monkeypatch):
    monkeypatch.setattr(firmware, "__version__", "9.9.9")
    (tmp_path / "firmware.hex").write_bytes(HEX)
    newer = firmware.package(tmp_path / "firmware.hex", "uno", tmp_path / "new.yfw")
    with pytest.raises(y.YantraError) as e:
        firmware.upload(newer, board, force=True, tool=programmer)
    assert e.value.code == "UPLOAD_UNCONFIRMED" and Path(e.value.details["backup"]).read_text() == "old program"
    with raises("NOT_SUPPORTED"):
        firmware.upload(firmware.package(tmp_path / "firmware.hex", "esp32", tmp_path / "esp.yfw"), board, tool=programmer)


def test_readings_say_how_far_to_trust_them():
    assert convert("atmega328p", "temp", 355, "adc") == {"value": 25, "unit": "degC", "raw": 355, "quality": "uncalibrated", "uncertainty": 30}
    assert convert("stm32f401", "temp", 24500, "mdegC") == {"value": 24.5, "unit": "degC", "quality": "factory-calibrated"}
    assert convert("esp32", "temp", 53300, "mdegC")["quality"] == "uncalibrated"
    assert convert("somebody-elses", "temp", 53300, "mdegC")["quality"] == "uncalibrated"
    assert convert("atmega328p", "vcc", 225, "adc")["value"] == 5.01
    assert convert("x", "light", 12, "lux") == {"value": 12, "unit": "lux", "quality": "unknown"}
