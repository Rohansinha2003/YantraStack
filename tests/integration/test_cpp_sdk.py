"""The C++ SDK against a real runtime, on its own and as an installed native application."""

import os
import shutil
import subprocess

import pytest
from conftest import ROOT, Daemon, binary
from test_apps import run


@pytest.fixture
def env(daemon, runtime):
    for name, driver, config in (("arm", "sim-arm", {"model": "scara", "speed": 0}), ("slow", "sim-arm", {"model": "six-axis"}), ("uno", "virtual-uno", {})):
        runtime.call("devices.add", device=name, driver=driver, config=config)
    return {**os.environ, "YANTRA_HOME": str(daemon.home)}


def test_the_cpp_sdk(env):
    done = subprocess.run([binary("sdk/cpp/yantra_sdk_test")], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]


def test_the_cpp_examples(env):
    out = subprocess.run([binary("examples/pick_and_place"), "arm", "blue_block", "shelf_1"], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "completed (simulation)" in out.stdout, out.stdout + out.stderr
    out = subprocess.run([binary("examples/pick_and_place"), "arm", "unicorn"], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 1 and "There is no object called unicorn" in out.stdout
    out = subprocess.run([binary("examples/sensors"), "uno", "1"], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "temperature: " in out.stdout and "(uncalibrated)" in out.stdout, out.stdout + out.stderr
    without = subprocess.run([binary("examples/sensors"), "uno", "1"], env={**env, "YANTRA_HOME": "/nowhere"}, capture_output=True, text=True, timeout=60)
    assert without.returncode == 1 and "yantra start" in without.stderr


def test_a_native_application_in_the_sandbox(env, runtime, tmp_path):
    folder = tmp_path / "native"
    folder.mkdir()
    shutil.copy(binary("examples/sensors"), folder / "sensors")
    (folder / "yantra.yaml").write_text("schema: yantra.app/v1\nname: native-sensors\nversion: 1.0.0\ndescription: A test\npublisher: Tests\nruntime: native\nentrypoint: sensors\npermissions: [devices.read]\nresources: {memory_mb: 128}\nargs: {readings: {type: integer, default: 3, help: How many}}\n")
    y = Daemon.until(lambda: runtime.call("devices.connect", device="uno"))
    assert y["link"] == "online"
    outcome, log, _ = run(runtime, folder, device="uno", readings=2)
    lines = [entry if isinstance(entry, str) else entry.get("line", entry.get("message", "")) for entry in (log if isinstance(log, list) else log["lines"])]
    assert outcome == "completed", log
    assert sum("temperature" in line for line in lines) == 2, lines


def test_the_library_can_be_installed_and_used_by_another_project(tmp_path):
    cmake = shutil.which("cmake", path=f"{ROOT}/.venv/bin:{os.environ['PATH']}")
    ninja = f"-DCMAKE_MAKE_PROGRAM={shutil.which('ninja', path=f'{ROOT}/.venv/bin:' + os.environ['PATH'])}"
    (tmp_path / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.24)\nproject(x LANGUAGES CXX)\nfind_package(YantraSDK 0.3 REQUIRED)\nadd_executable(x main.cpp)\ntarget_link_libraries(x yantra::sdk)\n")
    (tmp_path / "main.cpp").write_text('#include <yantra/yantra.hpp>\nint main() { return yantra::metres(1)["unit"] == "m" ? 0 : 1; }\n')

    def do(*args):
        done = subprocess.run([cmake, *map(str, args)], capture_output=True, text=True, timeout=280)
        assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    built = next(p for p in (ROOT / "build/debug", ROOT / "build/release") if (p / "sdk/cpp/cmake_install.cmake").exists())
    do("--install", built / "sdk/cpp", "--prefix", tmp_path / "installed")
    flags = ["-DCMAKE_CXX_FLAGS=-fsanitize=address,undefined"] if built.name == "debug" else []
    do("-S", tmp_path, "-B", tmp_path / "b", "-G", "Ninja", ninja, f"-DCMAKE_PREFIX_PATH={tmp_path / 'installed'}", *flags)
    do("--build", tmp_path / "b")
    assert subprocess.run([tmp_path / "b/x"]).returncode == 0
