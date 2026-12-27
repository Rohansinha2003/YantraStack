"""A stand-in for the controller of a Universal Robots arm, for tests without a robot.

It speaks what the maker documents: RTDE version 2, programs in URScript on their own port, and the dashboard server.
It runs the programs it is sent, statement by statement, on an arm that differs from the nominal measurements by a few
millimetres as every real one does. It shows that the driver follows the documentation. It does not show that a robot
behaves like this.
"""

from __future__ import annotations

import math
import re
import socket
import struct
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.append(str(Path(__file__).parents[2] / "drivers/robotic-arms/universal-robots"))
import geometry

TICK = 0.004
FORMS = {"BOOL": "?", "UINT8": "B", "UINT32": "I", "UINT64": "Q", "INT32": "i", "DOUBLE": "d", "VECTOR3D": "3d", "VECTOR6D": "6d"}
OUTPUTS = {"timestamp": "DOUBLE", "actual_q": "VECTOR6D", "actual_qd": "VECTOR6D", "actual_TCP_pose": "VECTOR6D", "actual_TCP_speed": "VECTOR6D", "actual_TCP_force": "VECTOR6D", "tcp_offset": "VECTOR6D",
           "payload": "DOUBLE", "joint_temperatures": "VECTOR6D", "robot_mode": "INT32", "safety_status": "INT32", "speed_scaling": "DOUBLE", "runtime_state": "UINT32", "robot_status_bits": "UINT32",
           **{f"output_int_register_{i}": "INT32" for i in range(24, 48)}}
INPUTS = {f"input_int_register_{i}": "INT32" for i in range(24, 48)}
STOPPED, PLAYING, PAUSED = 1, 2, 4


class Ended(Exception):
    """The program was stopped from outside."""


class Pose:
    """p[x, y, z, rx, ry, rz] in URScript."""

    def __getitem__(self, numbers):
        assert len(numbers) == 6
        return list(numbers)


def translate(text: str) -> str:
    """URScript to Python: the same statements, with blocks that end with ``end``."""
    out, depth = [], 0
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s == "end":
            depth -= 1
            continue
        out.append("    " * (depth - s.startswith(("else:", "elif "))) + re.sub(r"\bp\[", "pose[", s))
        depth += s.endswith(":") and not s.startswith(("else:", "elif "))
    if depth:
        raise SyntaxError("a block has no end")
    return "\n".join(out)


class Controller:
    def __init__(self, model: str = "UR5e", version: tuple[int, int, int, int] = (5, 24, 0, 1210000)) -> None:
        self.version, self.serial = version, "20215500777"
        self.arm = geometry.Arm(model)
        for name, by in (("a2", 0.0012), ("a3", -0.0009), ("d1", 0.0008), ("d4", 0.0011), ("d5", -0.0006), ("d6", 0.0004)):
            setattr(self.arm, name, getattr(self.arm, name) + by)
        self.arm.a, self.arm.d = (0.0, self.arm.a2, self.arm.a3, 0.0, 0.0, 0.0), (self.arm.d1, 0.0, 0.0, self.arm.d4, self.arm.d5, self.arm.d6)
        self.offset = [0.0, 0.0, 0.12, 0.0, 0.0, 0.0]  # a tool of 12 cm
        self.q, self.qd = np.array([0.3, -1.4, -1.7, -1.6, 1.57, 0.2]), np.zeros(6)
        self.mode, self.safety, self.remote, self.by_hand, self.slider = 7, 1, True, False, 1.0
        self.registers = dict.fromkeys(range(24, 48), 0)
        self.runtime_state = STOPPED
        self.floor = -10.0  # a safety plane that the user has set at the robot
        self.motion: tuple | None = None  # start, direction, length, acceleration, speed
        self.at, self.pace, self.braking = 0.0, 0.0, 0.0
        self.held = False  # stopped by the safety system in the middle of a program, which could go on
        self.watchdog: tuple[str, float, str] | None = None
        self.fed: dict[str, float] = {}
        self.claimed: dict[str, object] = {}
        self.programs: list[str] = []
        self.stops: list[str] = []  # why programs ended before their end
        self.errors: list[str] = []
        self.top_speed = 0.0  # of the tool, in m/s
        self.frozen = False
        self.current: object | None = None
        self.lock, self.closing, self.sockets = threading.RLock(), threading.Event(), []
        self.ports = tuple(self.listen(f) for f in (self.serve_rtde, self.serve_programs, self.serve_dashboard))
        threading.Thread(target=self.run, daemon=True).start()

    # --- The arm ---

    def tool(self, q) -> geometry.Place:
        return self.arm.frames(q, geometry.from_vector(self.offset))[-1]

    def run(self) -> None:
        clock, before = time.monotonic(), np.array(self.tool(self.q)[1])
        while not self.closing.is_set():
            clock += TICK
            time.sleep(max(0.0, clock - time.monotonic()))
            with self.lock:
                self.step()
                now = np.array(self.tool(self.q)[1])
                self.top_speed, before = max(self.top_speed, float(np.linalg.norm(now - before)) / TICK), now

    def step(self) -> None:
        if self.watchdog and self.current:
            name, hertz, action = self.watchdog
            if time.monotonic() - max(self.fed.get(name, 0.0), self.watched) > 1 / hertz:
                assert action == "stop"
                self.stop("watchdog")
        if self.motion:
            start, direction, length, acceleration, speed = self.motion
            if self.braking:
                self.pace = max(0.0, self.pace - self.braking * TICK)
            else:
                top = 0.0 if self.runtime_state == PAUSED or self.safety not in (1, 2) else speed * self.slider
                self.pace = min(self.pace + acceleration * TICK, top, math.sqrt(2 * acceleration * max(0.0, length - self.at)))
            self.at = min(length, self.at + self.pace * TICK)
            self.q, self.qd = start + direction * self.at, direction * self.pace
            if self.held and not self.pace:
                self.qd = np.zeros(6)
            elif (self.braking and not self.pace) or length - self.at < 1e-7 or (self.pace < 1e-4 and length - self.at < 1e-5):
                if not self.braking:
                    self.q = start + direction * length
                self.motion, self.qd, self.pace = None, np.zeros(6), 0.0
        else:
            self.qd = np.zeros(6)

    def stop(self, why: str, braking: float = 4.0) -> None:
        with self.lock:
            if self.current:
                self.stops.append(why)
            self.current, self.watchdog, self.runtime_state, self.held = None, None, STOPPED, False
            self.braking = braking

    # --- What people do at the control panel ---

    def protective_stop(self) -> None:
        with self.lock:
            self.safety, self.braking, self.held = 3, 12.0, True

    def emergency_stop(self) -> None:
        self.stop("emergency", 12.0)
        self.safety, self.mode = 7, 3

    def release(self) -> None:
        """A program that nobody has ended goes on after a protective stop."""
        with self.lock:
            self.safety = 1
            if self.held:
                self.held, self.braking = False, 0.0

    def rest(self, seconds: float = 0.0) -> None:
        deadline = time.monotonic() + seconds
        while self.qd.any() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not self.qd.any(), "the arm still moves"

    # --- URScript ---

    def start(self, text: str) -> None:
        self.stop("another program", 4.0)
        me = object()
        try:
            code = compile(translate(text), "program", "exec")
        except SyntaxError as exc:
            self.errors.append(f"{exc}: {text}")
            return
        self.programs.append(text)
        with self.lock:
            self.current, self.runtime_state, self.watched = me, PLAYING, time.monotonic()

        def mine() -> None:
            if self.current is not me:
                raise Ended

        def wait_for_end() -> None:
            while self.motion:
                mine()
                time.sleep(0.002)
            mine()

        def movej(q, a=1.4, v=1.05, t=0, r=0):
            deadline = time.monotonic() + 3
            while self.motion and time.monotonic() < deadline:  # what another program has left moving comes to rest first
                time.sleep(0.002)
            with self.lock:
                mine()
                way = np.array(q) - self.q
                if (length := float(np.abs(way).max())) < 1e-9:
                    return
                self.motion, self.at, self.pace, self.braking = (self.q.copy(), way / length, length, a, v), 0.0, 0.0, 0.0
            wait_for_end()

        def stopj(a):
            with self.lock:
                mine()
                self.braking = a
            wait_for_end()

        def write(address, number):
            mine()
            assert 24 <= address <= 47 and isinstance(number, int)
            self.registers[address] = number

        def watch(name, hertz, action="pause"):
            assert name in INPUTS
            self.watched, self.watchdog = time.monotonic(), (name, hertz, action)
        names = {"pose": Pose(), "movej": movej, "stopj": stopj, "write_output_integer_register": write, "rtde_set_watchdog": watch, "norm": lambda x: float(np.linalg.norm(x)),
                 "get_inverse_kin": self.inverse, "get_inverse_kin_has_solution": lambda p, near: self.inverse(p, near) is not None,
                 "is_within_safety_limits": lambda q: all(abs(v) <= 2 * math.pi for v in q) and min(f[1][2] for f in self.arm.frames(q, geometry.from_vector(self.offset))[2:]) > self.floor}

        def body() -> None:
            space = dict(names, __builtins__={})
            try:
                exec(code, space)  # the definition of the program, which the controller then runs once
                next(v for k, v in space.items() if k not in names and callable(v))()
            except Ended:
                return
            except Exception as exc:
                self.errors.append(f"{type(exc).__name__}: {exc}")
            with self.lock:
                if self.current is me:
                    self.current, self.watchdog, self.runtime_state = None, None, STOPPED
        threading.Thread(target=body, daemon=True).start()

    def inverse(self, pose, near):
        """With its own measurements, from the nearest solution on."""
        goal, tool = geometry.from_vector(pose), geometry.from_vector(self.offset)

        def error(q):
            r, p = self.arm.frames(q, tool)[-1]
            turned = geometry.join((goal[0], (0, 0, 0)), geometry.inverse((r, (0, 0, 0))))
            return np.array([*(np.array(goal[1]) - p), *geometry.to_vector(turned)[3:]])
        q = np.array(near, float)
        for _ in range(30):
            e = error(q)
            if np.abs(e).max() < 1e-9:
                return [float(v) for v in q]
            j = np.array([(e - error(q + d)) / 1e-6 for d in np.eye(6) * 1e-6]).T
            q = q + np.clip(np.linalg.lstsq(j, e, rcond=None)[0], -0.2, 0.2)
        return None

    # --- Network ---

    def listen(self, serve) -> int:
        s = socket.create_server(("127.0.0.1", 0))
        self.sockets.append(s)

        def accept() -> None:
            while True:
                try:
                    c, _ = s.accept()
                except OSError:
                    return
                self.sockets.append(c)
                threading.Thread(target=self.guard, args=(serve, c), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        return s.getsockname()[1]

    def guard(self, serve, c: socket.socket) -> None:
        try:
            serve(c)
        except OSError:
            pass
        finally:
            c.close()

    def report(self) -> dict:
        with self.lock:
            now = {"timestamp": time.monotonic(), "actual_q": self.q.tolist(), "actual_qd": self.qd.tolist(), "actual_TCP_pose": geometry.to_vector(self.tool(self.q)), "actual_TCP_speed": [0.0] * 6,
                   "actual_TCP_force": [1.0, 2.0, 2.0, 0.0, 0.0, 0.0], "tcp_offset": self.offset, "payload": 0.8, "joint_temperatures": [31.0, 32.0, 33.0, 34.0, 35.0, 36.0], "robot_mode": self.mode, "safety_status": self.safety,
                   "speed_scaling": self.slider, "runtime_state": self.runtime_state, "robot_status_bits": 1 | 2 * (self.runtime_state == PLAYING) | 4 * self.by_hand}
            return now | {f"output_int_register_{i}": v for i, v in self.registers.items()}

    def serve_rtde(self, c: socket.socket) -> None:
        sending, wanted, hertz, reads = threading.Lock(), [], 125.0, []

        def send(kind: bytes, content: bytes) -> None:
            with sending:
                c.sendall(struct.pack(">Hc", len(content) + 3, kind) + content)

        def stream() -> None:
            clock = time.monotonic()
            while not self.closing.is_set():
                clock += 1 / hertz
                time.sleep(max(0.0, clock - time.monotonic()))
                if not self.frozen:
                    now = self.report()
                    try:
                        send(b"U", b"\x01" + b"".join(struct.pack(">" + FORMS[OUTPUTS[n]], *(v if isinstance(v := now[n], list) else [v])) for n in wanted))
                    except OSError:
                        return
        try:
            with c.makefile("rb") as f:
                while head := f.read(3):
                    size, kind = struct.unpack(">Hc", head)
                    content = f.read(size - 3)
                    if kind == b"V":
                        send(b"V", b"\x01" if content == b"\x00\x02" else b"\x00")
                    elif kind == b"v":
                        send(b"v", struct.pack(">4I", *self.version))
                    elif kind == b"O":
                        hertz, wanted = struct.unpack(">d", content[:8])[0], content[8:].decode().split(",")
                        kinds = [OUTPUTS.get(n, "NOT_FOUND") for n in wanted]
                        send(b"M", bytes([5]) + b"hello" + bytes([4]) + b"RTDE" + bytes([3]))  # a text may come at any time
                        send(b"O", (b"\x00" if "NOT_FOUND" in kinds else b"\x01") + ",".join(kinds).encode())
                    elif kind == b"I":
                        reads = content.decode().split(",")
                        kinds = ["IN_USE" if self.claimed.get(n, c) is not c else INPUTS.get(n, "NOT_FOUND") for n in reads]
                        good = not {"IN_USE", "NOT_FOUND"} & set(kinds)
                        if good:
                            self.claimed.update(dict.fromkeys(reads, c))
                        send(b"I", (b"\x07" if good else b"\x00") + ",".join(kinds).encode())
                    elif kind == b"S":
                        send(b"S", b"\x01")
                        threading.Thread(target=stream, daemon=True).start()
                    elif kind == b"P":
                        send(b"P", b"\x01")
                    elif kind == b"U" and content[0] == 7 and not self.frozen:
                        struct.unpack(">" + "".join(FORMS[INPUTS[n]] for n in reads), content[1:])
                        self.fed.update(dict.fromkeys(reads, time.monotonic()))
        finally:
            for n in [n for n, owner in self.claimed.items() if owner is c]:
                del self.claimed[n]

    def serve_programs(self, c: socket.socket) -> None:
        if not self.remote:
            return  # it hangs up in local control
        c.sendall(b"\x00\x00\x00\x37" + b"\x14" * 51)  # its state, which nobody here reads
        c.settimeout(0.1)
        text = b""
        while not self.closing.is_set():
            try:
                more = c.recv(4096)
                if not more:
                    return
                text += more
            except TimeoutError:
                c.sendall(b"\x00\x00\x00\x37" + b"\x14" * 51)
            if text.endswith(b"\nend\n"):
                if self.remote:
                    self.start(text.decode("ascii"))
                text = b""

    def serve_dashboard(self, c: socket.socket) -> None:
        with c.makefile("rw", newline="\n") as f:
            f.write("Connected: Universal Robots Dashboard Server\n")
            f.flush()
            for line in f:
                command = line.strip().lower()
                if command == "stop" and not self.remote:
                    answer = "Command is not allowed due to safety reasons, please switch robot to Remote Control mode and reconnect to port 29999"
                elif command == "stop":
                    self.stop("dashboard")
                    answer = "Stopped"
                else:
                    answer = {"polyscopeversion": "URSoftware {}.{}.{}.{} (Mar 22 2025)".format(*self.version), "get serial number": self.serial, "is in remote control": str(self.remote).lower()}.get(command, f"could not understand: '{command}'")
                f.write(answer + "\n")
                f.flush()

    def cut(self) -> None:
        """The network cable comes out: nothing arrives any more, in either direction."""
        self.frozen = True

    def close(self) -> None:
        self.closing.set()
        for s in self.sockets:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()
