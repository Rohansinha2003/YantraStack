"""A private YantraStack for tests in other languages and in the browser.

    python tests/serve.py [--virtual] [--studio FOLDER] [--port NUMBER] [--crowd]

Prints one line of JSON (address, tokens, passwords) when it is ready, and ends with its standard input.
Everything is in a temporary folder and is deleted at the end. ``--virtual`` registers the usual virtual devices.
``--crowd`` takes the release build and lifts the limits on requests, for the load test.

Lines on its standard input ask for more: ``code``, ``kill-runtime``, ``start-runtime``, and ``add-computer``, which
starts a second one that reports to the first.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import conftest
from conftest import Daemon

PASSWORD = "correct horse battery"
FEW: list[dict[str, Any]] = [{"device": "arm", "driver": "sim-arm", "config": {"model": "scara", "speed": 0}}, {"device": "slow", "driver": "sim-arm", "config": {"model": "six-axis"}}, {"device": "uno-1", "driver": "virtual-uno", "config": {}}]


class Computer:
    """A runtime and its service, in a folder of their own."""

    def __init__(self, devices: list[dict[str, Any]], studio: Path | None = None, port: int = 0) -> None:
        import uvicorn
        from yantra_api.app import Settings, create_app
        from yantrastack import packaging

        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # the one before may have ended a moment ago
            s.bind(("127.0.0.1", port))
            port = s.getsockname()[1]
        self.home = Path(tempfile.mkdtemp(prefix="yt-", dir=os.environ.get("YANTRA_TEST_TMP", "/tmp")))
        os.environ.setdefault("YANTRA_HOME", str(self.home))
        self.daemon = Daemon(self.home, {"runtime.discovery": False}).start()
        packaging.create_key("developer", self.home)
        self.runtime = self.daemon.connect()
        for d in devices:
            self.runtime.call("devices.add", **d, auto_connect=False)
        app = create_app(Settings(self.home, studio=studio))
        self.state = app.state.yantra
        self.url = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False, ws_max_size=1 << 20, timeout_graceful_shutdown=2))
        self.state.hub.closing = lambda: self.server.should_exit
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            if not self.thread.is_alive():
                sys.exit("The service did not start.")
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(6)
        self.daemon.stop()
        shutil.rmtree(self.home, ignore_errors=True)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--virtual", action="store_true")
    p.add_argument("--studio", type=Path)
    p.add_argument("--port", type=int, default=0, help="0 takes a free one")
    p.add_argument("--crowd", action="store_true")
    a = p.parse_args()
    if a.crowd:
        conftest.binary = lambda name: conftest.ROOT / "build/release" / name
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that everything below is cleaned up
    os.environ.pop("YANTRA_HOME", None)
    from yantra_api import fleet
    from yantra_api.access import Limiter, create_login_code
    from yantrastack.cli.service import VIRTUAL_DEVICES

    running: list[Computer] = []
    try:
        here = Computer(VIRTUAL_DEVICES if a.virtual else FEW, a.studio, a.port)
        running.append(here)
        access, tokens = here.state.access, {}
        if a.crowd:
            here.state.limits |= {name: Limiter(1e6, 10**6) for name in ("general", "person")}
        for role in ("admin", "operator", "viewer"):
            access.add_user(role, PASSWORD, role)
            who = access.check(access.login(role, PASSWORD)[0])
            tokens[role] = access.create_token(who, "tests", role, 1)[0]
        print(json.dumps({"url": here.url, "home": str(here.home), "tokens": tokens, "password": PASSWORD, "code": create_login_code(here.home)}), flush=True)
        for line in sys.stdin:
            answer: dict[str, Any] = {"done": True}
            match line.split():
                case ["code"]:
                    answer = {"code": create_login_code(here.home)}
                case ["kill-runtime"]:
                    here.daemon.kill()
                case ["start-runtime"]:
                    here.daemon.start()
                case ["add-computer", *allow]:
                    other = Computer(FEW, a.studio)
                    running.append(other)
                    other.state.member.every = 0.5
                    fleet.join(other.home, here.url, here.state.hub.create_code("test")["code"], f"robot-{len(running)}", allow[0] if allow else "stop")
                    answer = {"name": f"robot-{len(running)}", "url": other.url, "home": str(other.home), "code": create_login_code(other.home)}
                case ["remove-computer"]:
                    running.pop().stop()
                case _:
                    answer = {"error": f"Unknown: {line.strip()}"}
            print(json.dumps(answer), flush=True)
    finally:
        for computer in reversed(running):
            computer.stop()


if __name__ == "__main__":
    main()
