"""The relational database: the same schema and behaviour on SQLite and PostgreSQL, and what happens when it is away."""

import datetime as dt
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from alembic import command
from conftest import Daemon, raises
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from yantra_api import models as m
from yantra_api import store
from yantra_api.db import KINDS, RETENTION_DAYS, Database, apply_retention, page, retention


class Postgres:
    """A private server on a socket in a temporary folder. It never touches an installed database."""

    def __init__(self, programs: Path) -> None:
        self.programs, self.folder = programs, Path(tempfile.mkdtemp(prefix="pg", dir=os.environ.get("YANTRA_TEST_TMP")))
        subprocess.run([programs / "initdb", "-D", self.folder / "d", "-U", "yantra", "-A", "trust", "--no-sync", "-E", "UTF8", "--locale=C"], check=True, capture_output=True)
        self.start()
        self.count = 0

    def control(self, *args: str) -> None:
        options = f"-k {self.folder} -c listen_addresses='' -c fsync=off -c shared_buffers=16MB -c max_connections=30"
        subprocess.run([self.programs / "pg_ctl", "-D", self.folder / "d", "-l", self.folder / "log", "-w", "-o", options, *args], check=True, stdout=subprocess.DEVNULL)

    def start(self) -> None:
        self.control("start")

    def stop(self) -> None:
        self.control("-m", "immediate", "stop")

    def database(self) -> str:
        self.count += 1
        subprocess.run([self.programs / "createdb", "-h", self.folder, "-U", "yantra", f"t{self.count}"], check=True)
        return f"postgresql+psycopg://yantra@/t{self.count}?host={self.folder}"


@pytest.fixture(scope="session")
def postgres():
    found = shutil.which("initdb") or next(iter(sorted(map(str, Path("/usr/lib/postgresql").glob("*/bin/initdb")), reverse=True)), None)
    if not found:
        pytest.skip("PostgreSQL is not installed")
    if os.geteuid() == 0:
        pytest.skip("PostgreSQL refuses to run as root")
    server = Postgres(Path(found).resolve().parent)
    yield server
    server.stop()
    shutil.rmtree(server.folder, ignore_errors=True)


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def db(request, tmp_path):
    url = f"sqlite:///{tmp_path / 'central.db'}" if request.param == "sqlite" else request.getfixturevalue("postgres").database()
    database = Database(url)
    database.upgrade()
    yield database
    database.close()


def count(s, model, *where):
    return s.scalar(select(func.count()).select_from(model).where(*where))


# --- Schema ---

def test_migrations_match_the_models_and_can_be_undone(db):
    command.check(db.config())  # raises when the models have something the migrations do not
    tables = set(inspect(db.engine).get_table_names())
    assert {"users", "organizations", "devices", "robots", "drivers", "firmware_versions", "applications", "application_installations", "tasks", "task_executions", "sensor_readings", "telemetry",
            "system_events", "permissions", "audit_logs", "configurations", "ai_models", "simulation_sessions"} <= tables
    with db.session() as s:
        assert list(s.scalars(select(m.Permission.action).where(m.Permission.role == "viewer"))) == ["*.read"]
        assert {"tasks.run", "devices.arm"} <= set(s.scalars(select(m.Permission.action).where(m.Permission.role == "operator")))
    db.downgrade("base")
    assert set(inspect(db.engine).get_table_names()) == {"alembic_version"} and db.revision() is None
    db.upgrade()
    assert db.revision() is not None


def test_a_database_that_cannot_be_used_is_explained(monkeypatch):
    with raises("DATABASE_UNAVAILABLE") as caught:
        Database("nonsense with a secret")
    assert "secret" not in str(caught.value)
    monkeypatch.setitem(sys.modules, "psycopg", None)  # as if it were not installed
    with raises("DATABASE_UNAVAILABLE") as caught:
        Database("postgresql+psycopg://somebody:secret@127.0.0.1/none")
    assert "'.[postgres]'" in str(caught.value) and "secret" not in str(caught.value)


def test_every_foreign_key_has_an_index(db):
    """Without one, deleting a parent row reads the whole child table."""
    i = inspect(db.engine)
    for table in i.get_table_names():
        starts = [tuple(x["column_names"]) for x in i.get_indexes(table)] + [tuple(u["column_names"]) for u in i.get_unique_constraints(table)] + [tuple(i.get_pk_constraint(table)["constrained_columns"])]
        for key in i.get_foreign_keys(table):
            columns = tuple(key["constrained_columns"])
            assert any(s[:len(columns)] == columns for s in starts), f"{table}{columns}"


def test_bad_rows_are_refused_and_children_go_with_their_parent(db):
    with db.session() as s:
        org = m.Organization(name="Workshop")
        s.add(org)
        s.flush()
        node = m.Node(organization_id=org.id, name="bench")
        s.add_all([node, m.User(organization_id=org.id, name="asha", role="operator")])
        s.flush()
        s.add(m.Device(node_id=node.id, name="arm", simulated=True))
        s.flush()
        s.add(m.SensorReading(device_id=s.scalar(select(m.Device.id)), sensor="t", value=1.0, unit="degC", at=m.now()))
        org_id, node_id = org.id, node.id
    bad = [lambda: m.User(organization_id=org_id, name="asha", role="viewer"), lambda: m.User(organization_id=org_id, name="eve", role="root"), lambda: m.Device(node_id=node_id, name="arm", simulated=True),
           lambda: m.Device(node_id="missing", name="x", simulated=True), lambda: m.Task(id="t", node_id=node_id, device_name="arm", capability="c", owner="o", state="dancing", simulated=True, args={}, created_at=m.now())]
    for make in bad:
        with pytest.raises(IntegrityError), db.session() as s:
            s.add(make())
    with db.session() as s:
        s.delete(s.get_one(m.Organization, org_id))
    with db.session() as s:
        assert [count(s, t) for t in (m.Node, m.User, m.Device, m.SensorReading)] == [0, 0, 0, 0]


def test_times_come_back_in_utc(db):
    at = dt.datetime(2026, 1, 2, 3, 4, 5, 678000, dt.timezone(dt.timedelta(hours=5, minutes=30)))
    with db.session() as s:
        s.add(m.Organization(name="x", created_at=at))
    with db.session() as s:
        assert s.scalar(select(m.Organization.created_at)) == at and s.scalar(select(m.Organization.created_at)).utcoffset() == dt.timedelta(0)
    with pytest.raises(Exception, match="time zone"), db.session() as s:
        s.add(m.Organization(name="y", created_at=dt.datetime(2026, 1, 1)))


# --- Copying the journal ---

def batch(state="running", events=3):
    descriptor = {"manufacturer": "Y", "model": "Arm", "hardware_revision": "A", "firmware_version": "1.0", "protocol": "p", "frames": ["world"], "limits": {}, "calibration": {"status": "calibrated", "revision": "r1"}}
    start = 1_760_000_000_000
    return {"status": {"version": "0.3.0"}, "drivers": [{"name": "d", "version": "1.0.0", "simulated": True, "publisher": "Y"}],
            "devices": [{"id": "arm", "driver": "d", "simulated": True, "link": "online", "status": {"health": "ok"}, "descriptor": descriptor, "interfaces": ["Device", "RoboticArm"], "last_seen_at": start, "config": {}, "commissioning": None}],
            "apps": [{"name": "a", "version": "1.0.0", "manifest": {"title": "A", "signed_by": "developer"}}],
            "tasks": [{"id": "t1", "device": "arm", "capability": "arm.home", "owner": "user:x", "state": state, "simulated": True, "args": {}, "created_at": start, "started_at": start + 5, "finished_at": start + 900 if state != "running" else None,
                       "result": {"ok": True} if state == "completed" else None, "error": None, "transitions": [{"to_state": state}]}],
            "events": [{"id": i + 1, "at": start + i, "topic": "device.state", "severity": "info", "source": "arm", "data": {"n": i}} for i in range(events)],
            "audit": [{"id": 1, "at": start, "actor": "user:x", "action": "tasks.run", "target": "t1", "outcome": "ok", "details": {}}],
            "readings": [], "telemetry": []}


def test_the_same_batch_twice_changes_nothing(db):
    with db.session() as s:
        org = m.Organization(name="o")
        s.add(org)
        s.flush()
        s.add(m.Node(id="n", organization_id=org.id, name="n", local=True))
    tables = (m.Device, m.Robot, m.Driver, m.FirmwareVersion, m.Application, m.ApplicationInstallation, m.Task, m.TaskExecution, m.SystemEvent, m.AuditLog, m.SimulationSession)

    def apply(b):
        with db.session() as s:
            store.apply(s, s.get_one(m.Node, "n"), b)
        with db.session() as s:
            return [count(s, t) for t in tables]
    assert apply(batch()) == apply(batch()) == [1, 1, 1, 1, 1, 1, 1, 1, 3, 1, 1]
    assert apply(batch("completed", events=5)) == [1, 1, 1, 1, 1, 1, 1, 1, 5, 1, 1]
    apply(batch("running"))  # an older batch that arrives late
    with db.session() as s:
        t = s.get_one(m.Task, "t1")
        assert t.state == "completed" and t.execution.outcome == "completed" and t.execution.result == {"ok": True}
    gone = batch("completed", events=5) | {"devices": [], "apps": []}
    apply(gone)
    with db.session() as s:
        assert s.scalar(select(m.Device)).removed_at and s.scalar(select(m.ApplicationInstallation)).removed_at and s.scalar(select(m.SimulationSession)).ended_at


def test_the_kind_of_a_robot_follows_from_what_it_can_do(db):
    kinds = {"arm": (["Device", "RoboticArm"], []), "mobile_base": (["Device", "MobileBase"], ["base.drive"]), "quadruped": (["Device", "MobileBase"], ["base.drive", "body.stand"]), "humanoid": (["Device", "MobileBase", "HumanoidRobot"], ["base.drive", "body.stand"])}
    b = batch()
    b["devices"] = [{**b["devices"][0], "id": kind, "interfaces": interfaces, "capabilities": [{"name": c} for c in can]} for kind, (interfaces, can) in kinds.items()] + [{**b["devices"][0], "id": "board", "interfaces": ["Device", "Sensor"], "capabilities": []}]
    with db.session() as s:
        org = m.Organization(name="o")
        s.add(org)
        s.flush()
        s.add(m.Node(id="n", organization_id=org.id, name="n"))
        s.flush()
        store.apply(s, s.get_one(m.Node, "n"), b)
    with db.session() as s:
        assert {name: kind for name, kind in s.execute(select(m.Device.name, m.Robot.kind).join(m.Robot, m.Robot.device_id == m.Device.id))} == {kind: kind for kind in kinds}


def test_retention_keeps_unfinished_tasks_and_recent_rows(db):
    old, new = m.now() - dt.timedelta(days=400), m.now()
    with db.session() as s:
        org = m.Organization(name="o")
        s.add(org)
        s.flush()
        s.add(m.Node(id="n", organization_id=org.id, name="n"))
        s.flush()
        for i, at in enumerate((old, new)):
            s.add(m.SystemEvent(node_id="n", source_id=i, topic="t", severity="info", source="s", data={}, at=at))
            s.add(m.AuditLog(actor="a", action="b", target="", outcome="ok", at=at))
            s.add(m.Task(id=f"done{i}", node_id="n", device_name="d", capability="c", owner="o", state="completed", simulated=True, args={}, created_at=at, finished_at=at))
        s.add(m.Task(id="open", node_id="n", device_name="d", capability="c", owner="o", state="running", simulated=True, args={}, created_at=old))
    with db.session() as s:
        removed = apply_retention(s)
    assert removed["system_events"] == 1 and removed["tasks"] == 1 and removed["audit_logs"] == 0, "audit records are kept for two years"
    with db.session() as s:
        assert set(s.scalars(select(m.Task.id))) == {"done1", "open"}


def test_people_choose_how_long_records_are_kept(db):
    with db.session() as s:
        assert retention(s) == {kind: RETENTION_DAYS[model] for kind, model in KINDS.items()}
        s.add(m.Configuration(scope="service", key="retention", value={"audit": 30}, updated_by="user:a"))
        s.add_all([m.AuditLog(actor="a", action="b", target=str(days), outcome="ok", at=m.now() - dt.timedelta(days=days)) for days in (0, 29, 31)])
    with db.session() as s:
        assert retention(s)["audit"] == 30 and retention(s)["events"] == RETENTION_DAYS[KINDS["events"]]
        assert apply_retention(s)["audit_logs"] == 1
    with db.session() as s:
        assert set(s.scalars(select(m.AuditLog.target))) == {"0", "29"}


def test_pages_join_without_gaps_or_repeats(db):
    with db.session() as s:
        s.add_all([m.AuditLog(actor="a", action="b", target=str(i), outcome="ok") for i in range(25)])
    seen, before = [], None
    while True:
        with db.session() as s:
            rows, before = page(s, select(m.AuditLog), m.AuditLog.id, before, 10)
        seen += [r.id for r in rows]
        if before is None:
            break
    assert len(seen) == 25 and seen == sorted(set(seen), reverse=True)


def test_frequent_queries_use_an_index(tmp_path):
    db = Database(f"sqlite:///{tmp_path / 'x.db'}")
    db.upgrade()
    queries = [select(m.SensorReading).where(m.SensorReading.device_id == 1, m.SensorReading.at >= m.now()).order_by(m.SensorReading.at), select(m.SystemEvent).where(m.SystemEvent.source == "arm"),
               select(m.Task).where(m.Task.node_id == "n").order_by(m.Task.created_at.desc()), select(m.AccessToken).where(m.AccessToken.token_hash == "x"), select(m.AuditLog).where(m.AuditLog.actor == "x")]
    with db.engine.connect() as c:
        for q in queries:
            sql = str(q.compile(db.engine, compile_kwargs={"literal_binds": True}))
            plan = " ".join(r[3] for r in c.execute(text(f"EXPLAIN QUERY PLAN {sql}")))
            assert "INDEX" in plan and "SCAN" not in plan, f"{plan}\n{sql}"
    db.close()


# --- The whole service on PostgreSQL, with an outage ---

@pytest.mark.postgres
def test_live_control_survives_a_database_outage_and_history_catches_up(daemon, postgres, monkeypatch):
    from test_api import Api, ok, refused
    from yantra_api.edge import Edge

    monkeypatch.setenv("YANTRA_HOME", str(daemon.home))
    api = Api(daemon, database_url=postgres.database())
    assert isinstance(api.state.edge, Edge)
    from starlette.testclient import TestClient
    with TestClient(api.app, base_url="http://127.0.0.1:8787"):
        c = api.client("admin")
        ok(c.post("/api/v1/devices", json={"id": "uno-1", "driver": "virtual-uno"}), 201)
        ok(c.post("/api/v1/devices/uno-1/connect"))

        def run():
            return ok(c.post("/api/v1/tasks/run", json={"device": "uno-1", "capability": "led.identify", "simulation": True}), 201)["id"]
        tasks = [run()]
        Daemon.until(lambda: api.state.mirror.behind == "" and ok(c.get("/api/v1/devices/uno-1/history"))["items"])
        postgres.stop()
        try:
            Daemon.until(lambda: ok(c.get("/healthz")) == {"ok": False, "runtime": True, "database": False}, 15)
            tasks += [run() for _ in range(3)]  # the session was checked a moment ago
            assert ok(c.get("/api/v1/devices"))[0]["link"] == "online"
            refused(c.get("/api/v1/devices/uno-1/history"), 503, "DATABASE_UNAVAILABLE")
            Daemon.until(lambda: "database does not answer" in api.state.mirror.behind, 15)
        finally:
            postgres.start()

        def caught_up():
            with api.state.db.session() as s:
                return set(tasks) <= set(s.scalars(select(m.Task.id).where(m.Task.state.in_(("completed", "running", "queued")))))
        Daemon.until(caught_up, 20)
        runtime = daemon.connect()
        Daemon.until(lambda: all(runtime.call("tasks.get", task=t)["finished_at"] for t in tasks))
        journal = sorted(e["id"] for e in runtime.call("events.recent", limit=500))

        def copied():
            with api.state.db.session() as s:
                return list(s.scalars(select(m.SystemEvent.source_id).order_by(m.SystemEvent.source_id)))
        Daemon.until(lambda: len(copied()) >= len(journal), 10)
        assert copied() == journal, "no event is missing and none is there twice"
