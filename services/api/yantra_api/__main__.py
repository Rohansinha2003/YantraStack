"""Runs the service: python -m yantra_api --port 8787"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import platform
import sys
from pathlib import Path

import uvicorn
from yantrastack.client import home_dir
from yantrastack.errors import YantraError

from .app import Settings, create_app
from .fleet import own_certificate


def loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def address(a: argparse.Namespace) -> str:
    """Where others find this service, as far as it can know that."""
    if not a.tls_cert:
        return f"http://127.0.0.1:{a.port}"
    host = next(iter(a.allow_host), platform.node() if a.host in ("0.0.0.0", "::") else a.host)  # noqa: S104 - compared, not opened
    return f"https://{f'[{host}]' if ':' in host else host}" + ("" if a.port == 443 else f":{a.port}")


def main() -> None:
    p = argparse.ArgumentParser(prog="yantra-api", description="The YantraStack API and Studio.")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (only this computer)")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--grpc-port", type=int, default=0, help="also offer gRPC on this port (0 is off)")
    p.add_argument("--allow-host", action="append", default=[], help="name under which this service may be reached, such as robot.local")
    p.add_argument("--tls-cert", type=Path)
    p.add_argument("--tls-key", type=Path)
    p.add_argument("--behind-proxy", action="store_true", help="a proxy on this computer handles TLS")
    p.add_argument("--workers", type=int, default=1, help=argparse.SUPPRESS)
    a = p.parse_args()
    if not loopback(a.host) and not (a.tls_cert and a.tls_key) and not a.behind_proxy:
        sys.exit(f"Refusing to offer sign-in on {a.host} without encryption. Give --tls-cert and --tls-key, or --behind-proxy if a proxy adds TLS.")
    logging.basicConfig(level=os.environ.get("YANTRA_API_LOG", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    home = home_dir()
    (home / "run").mkdir(parents=True, exist_ok=True, mode=0o700)
    settings = Settings(home, origins=set(filter(None, os.environ.get("YANTRA_DEV_ORIGIN", "").split(","))), certificate=a.tls_cert)
    settings.any_address = a.host in ("0.0.0.0", "::")  # noqa: S104 - refused above without encryption
    settings.hosts |= set(a.allow_host) | (set() if settings.any_address else {a.host})
    try:
        app = create_app(settings)
    except YantraError as exc:
        sys.exit(str(exc))
    tracing = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if tracing:
        from .tracing import install
        install(app)
    server = uvicorn.Server(uvicorn.Config(app, host=a.host, port=a.port, log_level="warning", access_log=False, ssl_certfile=a.tls_cert, ssl_keyfile=a.tls_key, server_header=False, ws_max_size=1 << 20,
                                           proxy_headers=a.behind_proxy, forwarded_allow_ips="127.0.0.1", timeout_graceful_shutdown=3))
    app.state.yantra.hub.closing = lambda: server.should_exit
    pid, port, about = home / "run" / "api.pid", home / "run" / "api.port", home / "run" / "api.json"
    pid.write_text(str(os.getpid()))
    port.write_text(str(a.port))
    about.write_text(json.dumps({"address": address(a), "certificate": own_certificate(a.tls_cert)}))
    grpc = None
    try:
        if a.grpc_port:
            from .grpc_server import serve
            grpc = serve(app.state.yantra, a.host, a.grpc_port, a.tls_cert, a.tls_key)
        server.run()
    finally:
        if grpc:
            grpc.stop(1)
        for path in (pid, port, about):
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
