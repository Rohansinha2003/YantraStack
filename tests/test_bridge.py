"""Exercise the unmodified LED sketch on a desktop compiler and a pseudo-terminal."""
import os
import pathlib
import pty
import subprocess
import tempfile
import threading
import tty
import unittest

from adapters.identify import identify, read_temperature, reply

HERE = pathlib.Path(__file__).resolve().parent


class SerialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.bin = os.path.join(cls.tmp.name, "mock-uno")
        subprocess.run(["c++", "-std=c++11", "-pedantic", "-Wall", "-Wextra", "-Werror",
                        "-I", str(HERE / "fake"), str(HERE / "fake/uno.cpp"),
                        "-o", cls.bin], check=True)

    def setUp(self):
        self.master, self.slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        tty.setraw(self.slave)

    def test_bridge_and_sketch(self):
        with subprocess.Popen([self.bin], stdin=self.master, stdout=self.master) as fw:
            try:
                identify(os.ttyname(self.slave), boot_wait=0.01)
                self.assertIsNone(fw.poll())
            finally:
                fw.terminate()
                fw.wait(timeout=2)

    def test_temperature_then_identify(self):
        with subprocess.Popen([self.bin], stdin=self.master, stdout=self.master) as fw:
            try:
                port = os.ttyname(self.slave)
                self.assertEqual(read_temperature(port, boot_wait=0.01), "YS1 TEMP 355")
                self.assertEqual(identify(port, boot_wait=0.01), "YS1 DONE")
                self.assertIsNone(fw.poll())
            finally:
                fw.terminate()
                fw.wait(timeout=2)

    def test_temperature_rejects_bad_replies(self):
        for answer, message in [(b'YS1 ERROR', 'Upload'), (b'YS1 TEMP -5', 'Invalid'),
                                (b'YS1 TEMP', 'Invalid')]:
            def fake_device():
                reply(self.master, limit=1)
                os.write(self.master, b'YS1 READY LED\n')
                reply(self.master, limit=1)
                os.write(self.master, answer + b'\n')
            t = threading.Thread(target=fake_device, daemon=True)
            t.start()
            with self.subTest(answer=answer), self.assertRaisesRegex(ValueError, message):
                read_temperature(os.ttyname(self.slave), boot_wait=0.01)
            t.join(timeout=2)

    def test_bad_frames_and_recovery(self):
        result = subprocess.run([self.bin],
                                input=b'YS1 MOVE\nYS1 IDENTIFY\0x\n' + b'X'*90 +
                                      b'YS1 IDENTIFY\nYS1 HELLO\nYS1 IDENTIFY\n',
                                capture_output=True, check=True, timeout=2)
        self.assertEqual(result.stdout.splitlines(),
                         [b"YS1 ERROR"]*3 + [b"YS1 READY LED", b"YS1 DONE"])

    def test_wrong_firmware(self):
        seen = []
        def fake_device():
            seen.append(reply(self.master, limit=1))
            os.write(self.master, b'Other device\n')
        t = threading.Thread(target=fake_device, daemon=True)
        t.start()
        with self.assertRaises(ValueError):
            identify(os.ttyname(self.slave), boot_wait=0.01)
        t.join(timeout=2)
        self.assertEqual(seen, [b"YS1 HELLO"])

    def test_timeout(self):
        with self.assertRaises(TimeoutError):
            reply(self.slave, limit=0.02)

    def test_reject_non_usb_argument(self):
        p = subprocess.run(["python3", "adapters/identify.py", "/dev/null", "identify"], capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b'USB serial port', p.stderr)
