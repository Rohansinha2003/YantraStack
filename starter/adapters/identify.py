"""USB serial bridge for a bare Uno R3 with the YantraIdentify sketch.

Only called by the uno-led and uno-temp adapters. No shell, network, pin selection or motion.
"""
import os
import re
import select
import sys
import termios
import time
import tty
from contextlib import contextmanager


def reply(fd, limit=2.0):
    end = time.monotonic() + limit
    data = bytearray()
    while len(data) < 64:
        remaining = end - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise TimeoutError("Timed out waiting for LED firmware.")
        b = os.read(fd, 1)
        if not b:
            raise OSError("USB serial disconnected.")
        if b == b"\n":
            return data.removesuffix(b"\r")
        data += b
    raise ValueError("Invalid reply length.")


def ask(fd, command):
    if os.write(fd, command) != len(command):
        raise OSError("Incomplete serial write.")
    return reply(fd)


@contextmanager
def session(path, boot_wait):
    """Open the port, confirm the sketch answers, and restore the port afterwards."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        prev = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            config = termios.tcgetattr(fd)
            config[2] |= termios.CLOCAL | termios.CREAD
            config[4:6] = [termios.B9600, termios.B9600]
            termios.tcsetattr(fd, termios.TCSANOW, config)
            time.sleep(boot_wait)  # An Uno can reset when the port opens.
            termios.tcflush(fd, termios.TCIFLUSH)
            if ask(fd, b"YS1 HELLO\n") != b"YS1 READY LED":
                raise ValueError("Unexpected response. Check port and sketch.")
            yield fd
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, prev)
    finally:
        os.close(fd)


def identify(path, boot_wait=2.5):
    with session(path, boot_wait) as fd:
        if ask(fd, b"YS1 IDENTIFY\n") != b"YS1 DONE":
            raise ValueError("Unexpected response. Check port and sketch.")
    return "YS1 DONE"


def read_temperature(path, boot_wait=2.5):
    """Return the raw 10-bit reading as 'YS1 TEMP n'. The runtime converts it."""
    with session(path, boot_wait) as fd:
        answer = ask(fd, b"YS1 TEMP\n")
    if answer == b"YS1 ERROR":
        raise ValueError("This sketch has no temperature command. Upload the current one.")
    if not re.fullmatch(rb"YS1 TEMP [0-9]{1,4}", answer):
        raise ValueError("Invalid sensor reply.")
    return answer.decode("ascii")


COMMANDS = {"identify": identify, "temperature": read_temperature}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in COMMANDS or not re.fullmatch(
            r"/dev/(?:tty(?:ACM|USB)[0-9]+|cu\.usb(?:modem|serial)[\w.-]*)", sys.argv[1]):
        sys.exit("Choose an explicit Uno USB serial port. See README.md.")
    try:
        result = COMMANDS[sys.argv[2]](sys.argv[1])
    except (OSError, termios.error, ValueError) as exc:
        sys.exit(str(exc))
    print(result)
