"""A private YantraStack for tests in other languages and in the browser.

    python tests/serve.py [--virtual] [--studio FOLDER] [--port NUMBER]

Prints one line of JSON (address, tokens, passwords) when it is ready, and ends with its standard input.
Everything is in a temporary folder and is deleted at the end. ``--virtual`` registers the usual virtual devices.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import Daemon

PASSWORD = "correct horse battery"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--virtual", action="store_true")
    p.add_argument("--studio", type=Path)
    p.add_argument("--port", type=int, default=0, help="0 takes a free one")
    a = p.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that everything below is cleaned up
    home = Path(tempfile.mkdtemp(prefix="yt-", dir=os.environ.get("YANTRA_TEST_TMP", "/tmp")))
    os.environ["YANTRA_HOME"] = str(home)
    import uvicorn
    from yantra_api.access import create_login_code
    from yantra_api.app import Settings, create_app
    from yantrastack import packaging
    from yantrastack.cli.service import VIRTUAL_DEVICES

    daemon = Daemon(home, {"runtime.discovery": False}).start()
    server = None
    try:
        packaging.create_key("developer", home)
        runtime = daemon.connect()
        devices = VIRTUAL_DEVICES if a.virtual else [{"device": "arm", "driver": "sim-arm", "config": {"model": "scara", "speed": 0}}, {"device": "slow", "driver": "sim-arm", "config": {"model": "six-axis"}}, {"device": "uno-1", "driver": "virtual-uno", "config": {}}]
        for d in devices:
            runtime.call("devices.add", **d, auto_connect=False)
        app = create_app(Settings(home, studio=a.studio))
        with socket.socket() as s:
            s.bind(("127.0.0.1", a.port))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False, ws_max_size=1 << 20, timeout_graceful_shutdown=2))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            if not thread.is_alive():
                sys.exit("The service did not start.")
            time.sleep(0.02)
        access, tokens = app.state.yantra.access, {}
        for role in ("admin", "operator", "viewer"):
            access.add_user(role, PASSWORD, role)
            who = access.check(access.login(role, PASSWORD)[0])
            tokens[role] = access.create_token(who, "tests", role, 1)[0]
        print(json.dumps({"url": f"http://127.0.0.1:{port}", "home": str(home), "tokens": tokens, "password": PASSWORD, "code": create_login_code(home)}), flush=True)
        for line in sys.stdin:  # "code" asks for another one-time code
            if line.strip() == "code":
                print(json.dumps({"code": create_login_code(home)}), flush=True)
            elif line.strip() == "kill-runtime":
                daemon.kill()
                print(json.dumps({"done": True}), flush=True)
            elif line.strip() == "start-runtime":
                daemon.start()
                print(json.dumps({"done": True}), flush=True)
    finally:
        if server:
            server.should_exit = True
            thread.join(6)
        daemon.stop()
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    main()
