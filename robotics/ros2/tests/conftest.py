"""Starts a private YantraStack runtime and ROS 2 launch files, and looks at them from a third side.

Run with: scripts/ros2.sh test
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

os.environ["ROS_DOMAIN_ID"] = str(43 + os.getpid() % 50)  # two test runs at the same time do not hear each other

import rclpy
import yantrastack as y
from rclpy.action import ActionClient
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from tf2_ros import Buffer, TransformListener

ROOT = Path(__file__).resolve().parents[3]
PYTHON = ROOT / ".venv/bin/python"  # the drivers run with the Python of YantraStack, not with that of ROS


def until(condition: Callable[[], object], timeout: float = 20, what: str = "a condition") -> object:
    deadline = time.monotonic() + timeout
    while not (value := condition()):
        if time.monotonic() > deadline:
            raise AssertionError(f"Timed out waiting for {what}.")
        time.sleep(0.02)
    return value


class World:
    """A runtime with devices, a ROS node of the test, and launched programs."""

    def __init__(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="yr-", dir=os.environ.get("YANTRA_TEST_TMP")))
        (self.home / "config.json").write_text(json.dumps({"runtime.python": str(PYTHON), "runtime.discovery": False}))
        binary = next(ROOT / "build" / kind / "yantrad" for kind in ("release", "debug") if (ROOT / "build" / kind / "yantrad").exists())
        self.daemon = subprocess.Popen([binary, "--home", self.home, "--drivers", ROOT / "drivers", "--drivers", ROOT / "tests/drivers"], stderr=(self.home / "stderr").open("a"))
        os.environ |= {"YANTRA_HOME": str(self.home), "ROS_HOME": str(self.home / "ros")}  # for the launched nodes too
        until((self.home / "run/admin.token").exists)
        self.runtime = until(self.reach)
        self.node = Node("test")
        self.executor = MultiThreadedExecutor(4)
        self.executor.add_node(self.node)
        self.tf = Buffer()
        self.listener = TransformListener(self.tf, self.node)
        threading.Thread(target=self.executor.spin, daemon=True).start()
        self.programs: list[subprocess.Popen] = []
        self.log = self.home / "launch.txt"

    def reach(self) -> y.Runtime | None:
        try:
            return y.Runtime()
        except y.ConnectionFailed:
            return None

    def device(self, name: str, driver: str, **config: object) -> y.Robot:
        if name not in [d["id"] for d in self.runtime.call("devices.list")]:
            self.runtime.call("devices.add", device=name, driver=driver, config=config)
        return y.Robot.connect(name, self.runtime)

    def launch(self, package: str, file: str, **arguments: object) -> subprocess.Popen:
        words = [f"{k}:={str(v).lower() if isinstance(v, bool) else v}" for k, v in arguments.items()]
        return self.start("ros2", "launch", package, file, *words)

    def start(self, *command: str) -> subprocess.Popen:
        p = subprocess.Popen(command, stdout=self.log.open("a"), stderr=subprocess.STDOUT, start_new_session=True)
        self.programs.append(p)
        return p

    def end(self, program: subprocess.Popen) -> None:
        """Ctrl-C, as a person at the terminal would do it."""
        self.programs.remove(program)
        if program.poll() is None:
            os.killpg(program.pid, signal.SIGINT)
        try:
            program.wait(20)
        except subprocess.TimeoutExpired:
            os.killpg(program.pid, signal.SIGKILL)
            program.wait()
            raise AssertionError(f"{program.args} did not end within 20 s of Ctrl-C.") from None

    def heard(self, kind: object, topic: str, qos: object = 10, count: int = 1, timeout: float = 20) -> object:
        """The next message on a topic, or a list of the next ones."""
        found: list = []
        listener = self.node.create_subscription(kind, topic, found.append, qos)
        try:
            until(lambda: len(found) >= count, timeout, f"{count} message(s) on {topic}")
        finally:
            self.node.destroy_subscription(listener)
        return found[-1] if count == 1 else found

    def action(self, kind: object, name: str) -> ActionClient:
        client = ActionClient(self.node, kind, name)
        assert client.wait_for_server(30), f"nobody offers the action {name}"
        return client

    def send(self, client: ActionClient, goal: object, feedback: list | None = None) -> object:
        """Send a goal and return its handle once it is accepted."""
        return self.done(client.send_goal_async(goal, None if feedback is None else lambda m: feedback.append(m.feedback)))

    @staticmethod
    def done(future: object, timeout: float = 90) -> object:
        until(future.done, timeout, "an answer")
        return future.result()

    def do(self, client: ActionClient, goal: object, feedback: list | None = None) -> object:
        return self.done(self.send(client, goal, feedback).get_result_async())

    def place(self, target: str, source: str, timeout: float = 20) -> object:
        """The newest transform between two frames."""
        until(lambda: self.tf.can_transform(target, source, rclpy.time.Time()), timeout, f"the transform from {source} to {target}")
        return self.tf.lookup_transform(target, source, rclpy.time.Time()).transform

    def close(self) -> None:
        for p in list(self.programs):
            self.end(p)
        self.executor.shutdown(1)
        self.node.destroy_node()
        self.runtime.close()
        self.daemon.terminate()
        assert self.daemon.wait(15) == 0, (self.home / "stderr").read_text()[-3000:]
        shutil.rmtree(self.home, ignore_errors=True)


@pytest.fixture(scope="module")
def world():
    rclpy.init()
    w = World()
    try:
        yield w
    except BaseException:
        print(w.log.read_text()[-6000:])
        raise
    finally:
        try:
            w.close()
        finally:
            rclpy.shutdown()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Show what the launched programs said when a test fails."""
    report = (yield).get_result()
    if report.failed and "world" in item.funcargs and item.funcargs["world"].log.exists():
        report.sections.append(("launched programs", item.funcargs["world"].log.read_text()[-5000:]))
        if keep := os.environ.get("YANTRA_KEEP_LOG"):
            shutil.copy(item.funcargs["world"].log, keep)
