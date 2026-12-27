"""The three network services of a Universal Robots controller that this driver uses.

RTDE (port 30004) reports the state of the robot and takes the values that feed its watchdog:
https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html
Programs in URScript go to port 30002, and only in remote control. The dashboard server (port 29999) answers
questions about the controller. Written for the standard library, so that the driver runs wherever YantraStack does.
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

from yantrastack.driver import DriverError

TYPES = {"BOOL": "?", "UINT8": "B", "UINT32": "I", "UINT64": "Q", "INT32": "i", "DOUBLE": "d", "VECTOR3D": "3d", "VECTOR6D": "6d", "VECTOR6INT32": "6i", "VECTOR6UINT32": "6I"}
VERSION, CONTROLLER, TEXT, DATA, OUTPUTS, INPUTS, START, PAUSE = b"V", b"v", b"M", b"U", b"O", b"I", b"S", b"P"
LARGEST = 4096  # bytes; ours are far smaller


class Rtde:
    """One connection: what the robot reports arrives in ``state``, ``feed`` sends what its watchdog waits for."""

    def __init__(self, address: tuple[str, int], outputs: Sequence[str], feeding: str, hz: float, lost: Callable[[str], None]) -> None:
        self.outputs, self.lost = list(outputs), lost
        self.state: dict[str, Any] = {}
        self.heard = 0.0
        self.count = 0
        self.sending, self.closed = threading.Lock(), False
        self.socket = connect(address, "RTDE", "Allow it for this computer in the robot's settings under Security, Services.")
        try:
            self.socket.settimeout(3)
            if self.ask(VERSION, struct.pack(">H", 2)) != b"\x01":
                raise DriverError("UNSUPPORTED_CONTROLLER", "The controller does not speak version 2 of RTDE.")
            self.version = struct.unpack(">4I", self.ask(CONTROLLER))  # major, minor, bugfix, build
            kinds = self.recipe(OUTPUTS, struct.pack(">d", hz), self.outputs)
            self.layout = [(name, struct.Struct(">" + TYPES[kind])) for name, kind in zip(self.outputs, kinds, strict=True)]
            self.recipe(INPUTS, b"", [feeding])
            if self.ask(START) != b"\x01":
                raise DriverError("NOT_READY", "The controller does not start to report its state.")
        except BaseException:
            self.close()
            raise
        threading.Thread(target=self.listen, name="rtde", daemon=True).start()

    # --- Packages: two bytes for the size of the whole, one for the kind, and the content ---

    def send(self, kind: bytes, content: bytes = b"") -> None:
        with self.sending:
            self.socket.sendall(struct.pack(">Hc", len(content) + 3, kind) + content)

    def exactly(self, count: int) -> bytes:
        out = b""
        while len(out) < count:
            more = self.socket.recv(count - len(out))
            if not more:
                raise ConnectionError("The controller has closed the connection.")
            out += more
        return out

    def receive(self) -> tuple[bytes, bytes]:
        size, kind = struct.unpack(">Hc", self.exactly(3))
        if not 3 <= size <= LARGEST:
            raise ConnectionError("The controller sent something that is not RTDE.")
        return kind, self.exactly(size - 3)

    def ask(self, kind: bytes, content: bytes = b"") -> bytes:
        self.send(kind, content)
        for _ in range(20):  # it may send texts in between
            found, answer = self.receive()
            if found == kind:
                return answer
        raise DriverError("NO_ANSWER", "The controller does not answer to RTDE as documented.")

    def recipe(self, kind: bytes, before: bytes, names: Sequence[str]) -> list[str]:
        answer = self.ask(kind, before + ",".join(names).encode())
        kinds = answer[1:].decode("ascii", "replace").split(",")
        taken, missing = ([n for n, k in zip(names, kinds, strict=False) if k == word] for word in ("IN_USE", "NOT_FOUND"))
        if taken:
            raise DriverError("ROBOT_IN_USE", f"Another program already writes {', '.join(taken)} of this robot. Only one can drive it.")
        if missing or len(kinds) != len(names) or any(k not in TYPES for k in kinds):
            raise DriverError("UNSUPPORTED_CONTROLLER", f"The software of the controller does not know {', '.join(missing) or 'what it is asked for'}.")
        self.recipes = {**getattr(self, "recipes", {}), kind: answer[0]}
        return kinds

    # --- While it runs ---

    def listen(self) -> None:
        reason = "The controller has closed the connection."
        try:
            self.socket.settimeout(2)
            while True:
                kind, content = self.receive()
                if kind == DATA and content[0] == self.recipes[OUTPUTS]:
                    at, state = 1, {}
                    for name, form in self.layout:
                        values = form.unpack_from(content, at)
                        state[name] = values[0] if len(values) == 1 else values
                        at += form.size
                    self.state, self.heard = state, time.monotonic()
                    self.count += 1
        except TimeoutError:
            reason = "The controller has not reported its state for 2 s."
        except (OSError, struct.error, IndexError) as exc:
            reason = str(exc) or reason
        if not self.closed:
            self.heard = 0.0
            self.lost(reason)
        self.close()

    def feed(self) -> None:
        self.send(DATA, struct.pack(">Bi", self.recipes[INPUTS], self.count & 0x7FFFFFFF))

    def close(self) -> None:
        self.closed = True
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.socket.close()


def connect(address: tuple[str, int], what: str, hint: str = "") -> socket.socket:
    try:
        s = socket.create_connection(address, timeout=3)
    except OSError as exc:
        raise DriverError("NOT_REACHABLE", f"{what} at {address[0]}, port {address[1]}, does not answer: {exc.strerror or exc}. {hint}".strip()) from None
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s


def run_program(address: tuple[str, int], text: str) -> socket.socket:
    """Hand a program to the controller. It replaces the program that runs. The caller closes the connection once the program
    has started: closed any earlier, the controller could lose it."""
    s = connect(address, "The program port", "Allow the secondary client interface in the robot's settings under Security, Services.")
    try:
        if not s.recv(1):  # it starts with its state; in local control it hangs up instead
            raise OSError("the controller hung up")
        s.sendall(text.encode("ascii"))
    except OSError as exc:
        s.close()
        raise DriverError("NOT_STARTED", f"The controller did not take the program: {exc}.") from None
    return s


def dashboard(address: tuple[str, int], *commands: str) -> list[str]:
    """A new connection for every visit, because the controller wants one after each change to remote control and back."""
    with connect(address, "The dashboard server", "Allow it in the robot's settings under Security, Services. PolyScope X has none.") as s, s.makefile("rw", encoding="utf-8", errors="replace", newline="\n") as f:
        f.readline()  # its greeting
        out = []
        for c in commands:
            f.write(c + "\n")
            f.flush()
            out.append(f.readline().strip())
        return out
