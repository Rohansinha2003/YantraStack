"""Host side of Yantra Micro Protocol 1. See docs/protocols/yantra-micro.md."""

from __future__ import annotations

import queue
import re
import threading
import time
from collections.abc import Callable
from typing import Any


class LinkError(Exception):
    """The board is gone or no longer answers."""


class Refused(Exception):
    """The board understood the request and declined it."""


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def frame(body: str) -> bytes:
    data = body.encode("ascii")
    return data + b"*%04X\n" % crc16(data)


def unframe(line: bytes) -> str | None:
    """The body of a valid line, or None when it is damaged."""
    body, star, given = line.strip().rpartition(b"*")
    if not star or not re.fullmatch(rb"[0-9A-F]{4}", given) or int(given, 16) != crc16(body):
        return None
    try:
        return body.decode("ascii")
    except UnicodeDecodeError:
        return None


class Link:
    """One open serial port. Requests are answered in order by a single reader thread."""

    def __init__(self, path: str, baud: int = 115200, on_message: Callable[[str, str], None] | None = None) -> None:
        import serial

        self.path = path
        self.on_message = on_message or (lambda kind, text: None)
        self.damaged = 0
        self.last_heard = time.monotonic()
        self._sequence = 0
        self._replies: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._error: str | None = None
        try:
            self._port: Any = serial.Serial(path, baud, timeout=0.1, write_timeout=1, exclusive=True)
        except (OSError, serial.SerialException) as exc:
            raise LinkError(f"Cannot open {path}: {exc}") from None
        self._running = True
        self._thread = threading.Thread(target=self._read, name="ymp-reader", daemon=True)
        self._thread.start()

    def _read(self) -> None:
        pending = b""
        while self._running:
            try:
                chunk = self._port.read(max(1, self._port.in_waiting))
            except Exception as exc:  # pyserial raises several types when a port disappears
                if self._running:
                    self._error = f"The board on {self.path} was unplugged ({exc})."
                    self._replies.put("")
                    self.on_message("LOST", self._error)
                return
            pending += chunk
            *lines, pending = pending.split(b"\n")
            if len(pending) > 256:  # noise without line endings must not grow forever
                pending, self.damaged = b"", self.damaged + 1
            for line in lines:
                body = unframe(line)
                if body is None:
                    self.damaged += 1
                elif body.startswith("<"):
                    self.last_heard = time.monotonic()
                    self._replies.put(body)
                elif body.startswith("!"):
                    self.last_heard = time.monotonic()
                    kind, _, text = body[1:].partition(" ")
                    self.on_message(kind, text)

    def request(self, command: str, timeout: float = 0.5, tries: int = 1) -> list[str]:
        """Send a command and return the words after OK. Only repeat commands that are safe to repeat."""
        with self._lock:
            for attempt in range(tries):
                if self._error:
                    raise LinkError(self._error)
                while not self._replies.empty():
                    self._replies.get_nowait()
                self._sequence = self._sequence % 65535 + 1
                try:
                    self._port.write(frame(f">{self._sequence} {command}"))
                except Exception as exc:
                    raise LinkError(f"Cannot write to {self.path}: {exc}") from None
                deadline = time.monotonic() + timeout
                while (left := deadline - time.monotonic()) > 0:
                    try:
                        reply = self._replies.get(timeout=left)
                    except queue.Empty:
                        break
                    if self._error:
                        raise LinkError(self._error)
                    head, *words = reply.split(" ")
                    if head != f"<{self._sequence}":
                        continue  # an answer to an earlier attempt
                    if words[:1] == ["OK"]:
                        return words[1:]
                    raise Refused(words[1] if len(words) > 1 else "REFUSED")
                if attempt + 1 == tries:
                    raise LinkError(f"The board on {self.path} did not answer {command.split()[0]}.")
        raise AssertionError("unreachable")

    def hello(self, boot_wait: float = 4.0) -> dict[str, str]:
        """Identify the board. Opening the port resets most Arduinos, so keep trying while it boots."""
        deadline = time.monotonic() + boot_wait
        while True:
            try:
                words = self.request("HELLO", timeout=0.4)
                break
            except LinkError:
                if self._error or time.monotonic() > deadline:
                    raise LinkError(self._error or f"No Yantra Micro firmware answered on {self.path}. Upload it with: yantra firmware upload") from None
        info = dict(w.split("=", 1) for w in words if "=" in w)
        if info.get("ymp") != "1":
            raise LinkError(f"The board on {self.path} speaks protocol {info.get('ymp')}, but this driver needs 1.")
        return info

    def close(self) -> None:
        self._running = False
        self._thread.join(timeout=1)
        self._port.close()
