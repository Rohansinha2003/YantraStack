"""The container image and the files for Docker Compose: scripts/test.sh containers

Builds the image, so it needs Docker and some minutes, and only runs when YANTRA_TEST_CONTAINERS is set. Each test has a
project of its own with other ports than the usual ones, and removes it with its volumes at the end.
"""

import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = {"base": "infrastructure/docker/compose.yaml", "applications": "infrastructure/docker/applications.yaml", "monitoring": "infrastructure/monitoring/compose.yaml", "hub": "infrastructure/deployment/compose.yaml"}
pytestmark = [pytest.mark.skipif(not os.environ.get("YANTRA_TEST_CONTAINERS"), reason="Containers are tested with: scripts/test.sh containers"), pytest.mark.xdist_group("containers")]


def until(condition, seconds=60):
    deadline = time.monotonic() + seconds
    while True:
        try:
            if value := condition():
                return value
        except (OSError, ValueError, KeyError, AssertionError):
            pass
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for a condition.")
        time.sleep(0.5)


def get(url, token="", context=None, method="GET", timeout=10, **headers):
    request = urllib.request.Request(url, method=method, headers={**({"authorization": f"Bearer {token}"} if token else {}), **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


class Project:
    def __init__(self, name, *files, **env):
        self.name = f"yantra-test-{name}"
        self.argv = ["docker", "compose", "--project-name", self.name, *(x for f in ("base", *files) for x in ("-f", str(ROOT / FILES[f])))]
        self.env = {**os.environ, "YANTRA_PORT": "18787", **env}

    def compose(self, *args, check=True, stdin=""):
        done = subprocess.run([*self.argv, *args], capture_output=True, text=True, env=self.env, input=stdin, timeout=1500)
        assert not check or done.returncode == 0, f"{' '.join(args)}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}"
        return done

    def yantra(self, *args, check=True):
        return self.compose("exec", "-T", "yantra", "yantra", *args, check=check)

    def json(self, *args):
        return json.loads(self.yantra(*args, "--json").stdout)

    def inspect(self, service="yantra"):
        container = self.compose("ps", "-q", service).stdout.strip()
        return json.loads(subprocess.run(["docker", "inspect", container], capture_output=True, text=True, check=True).stdout)[0]

    def __enter__(self):
        return self

    def __exit__(self, *failure):
        if failure[0]:
            print(self.compose("logs", "--tail", "40", check=False).stdout)
        self.compose("down", "--volumes", "--timeout", "5", check=False)


@pytest.fixture(scope="module", autouse=True)
def image():
    Project("build").compose("build", "yantra")


def test_the_usual_container():
    with Project("one") as p:
        p.compose("up", "--detach", "--wait", "yantra")
        status = p.json("status")
        assert len(status["device_list"]) == 8 and all(d["simulated"] for d in status["device_list"]) and not status["safety"]["physical_motion_allowed"]
        assert not [c for c in p.json("doctor") if c["result"] == "fail"]

        about = p.inspect()
        assert about["Config"]["User"] == "yantra" and about["HostConfig"]["ReadonlyRootfs"] and about["HostConfig"]["CapDrop"] == ["ALL"]
        assert [b["HostIp"] for b in about["NetworkSettings"]["Ports"]["8787/tcp"]] == ["127.0.0.1"], "without encryption it is for this computer alone"

        base = "http://127.0.0.1:18787"
        assert json.loads(get(f"{base}/healthz")[1]) == {"ok": True, "runtime": True, "database": True}
        assert "<title>" in get(f"{base}/")[1], "Studio is part of the image"
        assert get(f"{base}/api/v1/devices")[0] == 401 and get(f"{base}/healthz", Host="evil.example")[0] == 421
        assert re.search(r"http://127\.0\.0\.1:8787/#code=\S+", p.yantra("studio", "--no-browser").stdout)

        p.yantra("connect", "sim-scara-01")
        p.yantra("run", "/opt/yantrastack/examples/console/pick_and_place.py", "--device", "sim-scara-01")
        done = p.json("tasks", "list")[0]
        assert done["capability"] == "arm.pick_and_place" and done["state"] == "completed" and done["simulated"], "the physics and Python work, too"


def test_a_crash_ends_the_container_and_docker_starts_it_again():
    with Project("two") as p:
        p.compose("up", "--detach", "--wait", "yantra")
        p.yantra("connect", "uno-1")
        first = p.inspect()
        p.compose("exec", "-T", "yantra", "bash", "-c", "kill -KILL $(cat /var/lib/yantrastack/run/yantrad.pid)", check=False)
        until(lambda: p.inspect()["RestartCount"] == first["RestartCount"] + 1)
        until(lambda: p.inspect()["State"]["Health"]["Status"] == "healthy")
        status = p.json("status")
        assert len(status["device_list"]) == 8 and status["tasks"]["active"] == 0, "the devices are known, and nothing is repeated"
        p.compose("stop")
        container = p.compose("ps", "--all", "-q", "yantra").stdout.strip()
        assert subprocess.run(["docker", "inspect", "--format", "{{.State.ExitCode}}", container], capture_output=True, text=True).stdout.strip() == "0", "stopping on purpose is no failure"


def test_a_backup_is_put_back_from_studio():
    with Project("seven") as p:
        p.compose("up", "--detach", "--wait", "yantra")
        first = p.inspect()
        backups, token = "http://127.0.0.1:18787/api/v1/system/backups", p.yantra("users", "token", "test", "--role", "admin").stdout.strip()
        code, answer = get(backups, token, method="POST")
        assert code == 201, answer
        p.yantra("devices", "remove", "pi-1")
        assert len(p.json("status")["device_list"]) == 7
        code, answer = get(f"{backups}/{json.loads(answer)['name']}/restore", token, method="POST", timeout=60)
        assert code == 200 and "before-restore" in json.loads(answer)["replaced_state_saved_as"], answer
        until(lambda: p.inspect()["RestartCount"] == first["RestartCount"] + 1)  # a restore stops the runtime, and so the container
        until(lambda: p.inspect()["State"]["Health"]["Status"] == "healthy")
        assert len(p.json("status")["device_list"]) == 8 and not [c for c in p.json("doctor") if c["result"] == "fail"]


def test_applications_need_a_permission():
    app = "/opt/yantrastack/examples/apps/robot-diagnostics"
    with Project("three") as p:
        p.compose("up", "--detach", "--wait", "yantra")
        assert "sandbox" in [c["check"] for c in p.json("doctor") if c["result"] == "warn"]
        p.yantra("connect", "uno-1")
        refused = p.yantra("run", app, "--device", "uno-1", check=False)
        assert refused.returncode == 1 and "NO_SANDBOX" in refused.stderr
    profiles = Path("/sys/kernel/security/apparmor/profiles")
    restricted = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
    needs = profiles.exists() and restricted.exists() and restricted.read_text().strip() == "1"
    with Project("four", "applications", **({"YANTRA_APPARMOR": "yantrastack-container"} if needs else {})) as p:
        p.compose("up", "--detach", "--wait", "yantra")
        assert next(c for c in p.json("doctor") if c["check"] == "sandbox")["result"] == "ok"
        p.yantra("connect", "uno-1")
        assert "completed" in p.yantra("run", app, "--device", "uno-1").stdout


def test_monitoring_and_its_alarms(tmp_path):
    token = ROOT / "infrastructure/monitoring/token"
    kept = token.read_text() if token.exists() else None
    ports = {"YANTRA_PROMETHEUS_PORT": "19090", "YANTRA_GRAFANA_PORT": "13000", "YANTRA_TRACES_PORT": "26686"}
    try:
        with Project("five", "monitoring", **ports) as p:
            token.write_text("empty\n")
            p.compose("up", "--detach", "--wait", "yantra")
            token.write_text(p.yantra("users", "token", "prometheus").stdout)
            token.chmod(0o644)
            p.compose("up", "--detach")
            rules = subprocess.run(["docker", "run", "--rm", "--entrypoint", "promtool", "-v", f"{ROOT}/infrastructure/monitoring:/m:ro", "--workdir", "/m", p.inspect("prometheus")["Config"]["Image"], "test", "rules", "alerts.test.yml"], capture_output=True, text=True)
            assert rules.returncode == 0, rules.stdout + rules.stderr

            prometheus = "http://127.0.0.1:19090/api/v1"
            until(lambda: [t["health"] for t in json.loads(get(f"{prometheus}/targets")[1])["data"]["activeTargets"]] == ["up"], 90)
            assert len(json.loads(get(f"{prometheus}/rules")[1])["data"]["groups"][0]["rules"]) >= 10
            online = until(lambda: json.loads(get(f"{prometheus}/query?query=yantra_device_online")[1])["data"]["result"])
            assert {r["metric"]["simulated"] for r in online} == {"true"} and len(online) == 8

            grafana = "http://127.0.0.1:13000/api"
            until(lambda: get(f"{grafana}/health")[0] == 200, 120)
            board = json.loads(get(f"{grafana}/dashboards/uid/yantrastack")[1])["dashboard"]
            for panel in board["panels"]:
                for query in panel["targets"]:
                    expression = query["expr"].replace("$robot", ".*").replace("$__rate_interval", "1m")
                    code, answer = get(f"{prometheus}/query?" + urllib.parse.urlencode({"query": expression}))
                    assert code == 200, f"{panel['title']}: {answer}"
            assert get(f"{grafana}/admin/settings")[0] in (401, 403), "nobody can change anything"
            get("http://127.0.0.1:18787/api/v1/system", token.read_text().strip())
            traces = "http://127.0.0.1:26686/api/v3"
            until(lambda: "yantra-api" in json.loads(get(f"{traces}/services")[1])["services"])
            assert "GET /healthz" not in get(f"{traces}/operations?service=yantra-api")[1]
    finally:
        if kept is None:
            token.unlink(missing_ok=True)
        else:
            token.write_text(kept)


def test_a_hub_with_tls_and_postgresql(tmp_path):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2", "-subj", "/CN=hub.test", "-addext", "subjectAltName=DNS:hub.test,DNS:localhost",
                    "-keyout", tmp_path / "tls.key", "-out", tmp_path / "tls.crt"], check=True, capture_output=True)
    for path in (tmp_path, tmp_path / "tls.key", tmp_path / "tls.crt"):
        path.chmod(0o755 if path.is_dir() else 0o644)  # only for a key that is thrown away
    settings = {"YANTRA_HUB_NAME": "localhost", "YANTRA_HUB_PORT": "18443", "YANTRA_TLS_FOLDER": str(tmp_path), "YANTRA_DATABASE_PASSWORD": "0123456789abcdef"}
    with Project("six", "hub") as p:
        refused = p.compose("config", check=False)
        assert refused.returncode != 0 and "YANTRA_" in refused.stderr, "it does not start without a name and a password"
    with Project("six", "hub", **settings) as p:
        p.compose("up", "--detach", "--wait")
        trust = ssl.create_default_context(cafile=str(tmp_path / "tls.crt"))
        assert json.loads(get("https://localhost:18443/healthz", context=trust)[1])["ok"]
        assert p.json("status")["device_list"] == []
        p.compose("exec", "-T", "-e", "YANTRA_PASSWORD=correct horse battery", "yantra", "yantra", "users", "add", "asha", "--role", "admin")
        p.compose("exec", "-T", "-e", "YANTRA_PASSWORD=correct horse battery", "yantra", "yantra", "users", "add", "bruno", "--role", "viewer")
        assert "asha" in p.compose("exec", "-T", "database", "psql", "-U", "yantra", "-tAc", "SELECT name FROM users").stdout, "the accounts are in PostgreSQL"
        assert "https://localhost:8443" in p.yantra("fleet", "code").stdout
        history = p.compose("exec", "-T", "database", "pg_dump", "-U", "yantra", "yantra").stdout  # as docs/containers.md describes it
        p.yantra("config", "set", "runtime.task_retention_days", "30")
        kept = Path(p.json("backup", "create")["backup"]).name
        p.yantra("config", "set", "runtime.task_retention_days", "60")
        p.yantra("users", "remove", "bruno")
        p.compose("stop", "yantra")
        for program in ("dropdb", "createdb"):
            p.compose("exec", "-T", "database", program, "-U", "yantra", "yantra")
        p.compose("exec", "-T", "database", "psql", "-U", "yantra", "--quiet", "--set", "ON_ERROR_STOP=1", "yantra", stdin=history)
        p.compose("run", "--rm", "-T", "yantra", "yantra", "backup", "restore", "--yes", kept)
        p.compose("up", "--detach", "--wait")
        assert "bruno" in p.yantra("users", "list").stdout and "30" in p.yantra("config", "get", "runtime.task_retention_days").stdout
        outside = p.inspect("database")["NetworkSettings"]["Ports"]
        assert not any(outside.values()), "the database is not reachable from outside"
