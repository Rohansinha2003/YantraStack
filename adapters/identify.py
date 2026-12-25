"""USB serial bridge for a bare Uno R3 with the YantraIdentify sketch.

Only called by the uno-led adapter. No shell, network, pin selection or motion.
"""
import os
import re
import select
import sys
import termios
import time
import tty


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


def identify(path, boot_wait=2.5):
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
            for command, expected in [(b"YS1 HELLO\n", b"YS1 READY LED"),
                                      (b"YS1 IDENTIFY\n", b"YS1 DONE")]:
                if os.write(fd, command) != len(command):
                    raise OSError("Incomplete serial write.")
                if reply(fd) != expected:
                    raise ValueError("Unexpected response. Check port and sketch.")
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, prev)
    finally:
        os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not re.fullmatch(
            r"/dev/(?:tty(?:ACM|USB)[0-9]+|cu\.usb(?:modem|serial)[\w.-]*)", sys.argv[1]):
        sys.exit("Choose an explicit Uno USB serial port. See README.md.")
    try:
        identify(sys.argv[1])
    except (OSError, termios.error, ValueError) as exc:
        sys.exit(str(exc))
    print("YS1 DONE")
