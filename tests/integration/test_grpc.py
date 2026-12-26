"""The gRPC door: the same rules as the REST API, for programs in other languages."""

import time

import grpc
import pytest
from conftest import Daemon
from starlette.testclient import TestClient
from test_api import BASE, Api
from yantra_api.grpc_gen.yantra.v1 import robot_pb2 as pb
from yantra_api.grpc_gen.yantra.v1 import robot_pb2_grpc as rpc
from yantra_api.grpc_server import plain, serve, struct


@pytest.fixture
def door(daemon, monkeypatch, unused_port):
    monkeypatch.setenv("YANTRA_HOME", str(daemon.home))
    api = Api(daemon)
    with TestClient(api.app, base_url=BASE):
        server = serve(api.state, "127.0.0.1", unused_port)
        api.state.access.add_user("asha", "a long password", "operator")
        api.address = f"127.0.0.1:{unused_port}"
        r = daemon.connect()
        r.call("devices.add", device="arm", driver="sim-arm", config={"model": "gantry", "speed": 0}, auto_connect=False)
        yield api
        server.stop(0)


@pytest.fixture
def unused_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    def __init__(self, api, role):
        _, who = api.state.access.login("asha", "a long password")
        token, _ = api.state.access.create_token(who, "test", role, 1)
        self.metadata = (("authorization", f"Bearer {token}"),)
        self.stub = rpc.RobotServiceStub(grpc.insecure_channel(api.address))

    def __getattr__(self, name):
        return lambda request, **k: getattr(self.stub, name)(request, metadata=self.metadata, timeout=20, **k)


def refused(call, status, code=None):
    with pytest.raises(grpc.RpcError) as e:
        call()
    assert e.value.code() == status, e.value
    if code:
        assert dict(e.value.trailing_metadata())["yantra-code"] == code


def test_a_task_from_start_to_finish(door):
    c = Client(door, "operator")
    assert c.ConnectDevice(pb.ConnectDeviceRequest(device="arm")).device.link == "online"
    devices = c.ListDevices(pb.ListDevicesRequest()).devices
    assert [d.id for d in devices] == ["arm"] and devices[0].simulated and "arm.pick_and_place" in [x.name for x in devices[0].capabilities]
    states = c.WatchState(pb.WatchStateRequest(device="arm", hz=20, channels=["tool"]))
    first = next(states)
    assert set(first.channels.fields) == {"tool"}
    states.cancel()
    t = c.CreateTask(pb.CreateTaskRequest(device="arm", capability="arm.pick_and_place", args=struct({"object_id": "red_box", "destination": "shelf_2"}))).task
    assert t.state == pb.TASK_STATE_CREATED
    plan = plain(c.PlanTask(pb.PlanTaskRequest(task=t.id)).task.plan)
    assert plan["valid"]
    refused(lambda: c.StartTask(pb.StartTaskRequest(task=t.id)), grpc.StatusCode.FAILED_PRECONDITION, "HARDWARE_NOT_CONFIRMED")
    c.StartTask(pb.StartTaskRequest(task=t.id, simulation=True, basis=plan["basis"]))
    seen = [pb.TaskState.Name(m.task.state) for m in c.WatchTask(pb.WatchTaskRequest(task=t.id))]
    assert seen[-1] == "TASK_STATE_COMPLETED"
    assert c.GetTask(pb.GetTaskRequest(task=t.id)).task.owner == "user:asha"
    assert c.ListTasks(pb.ListTasksRequest(device="arm")).tasks[0].id == t.id


def test_a_task_can_be_steered_by_a_stream(door):
    c = Client(door, "operator")
    c.ConnectDevice(pb.ConnectDeviceRequest(device="arm"))
    follow = next(x for x in c.ListDevices(pb.ListDevicesRequest()).devices[0].capabilities if x.name == "arm.follow_joints")
    assert follow.steering_timeout_ms == 200 and "x" in follow.steering.fields
    joints = {k: {"value": v["value"], "unit": v["unit"]} for k, v in plain(c.ReadState(pb.ReadStateRequest(device="arm", channels=["joints"])).channels)["joints"].items()}
    t = c.CreateTask(pb.CreateTaskRequest(device="arm", capability="arm.follow_joints", args=struct({"linger": {"value": 0.5, "unit": "s"}}))).task
    c.StartTask(pb.StartTaskRequest(task=t.id, simulation=True))

    def updates(n, late=0):
        for _ in range(n):
            time.sleep(0.02)
            yield pb.SteerTaskRequest(task=t.id, set_points=struct(joints), issued_at_ms=int(time.time() * 1000) - late)
    assert c.SteerTask(updates(10)).updates == 10
    refused(lambda: c.SteerTask(updates(3, late=5000)), grpc.StatusCode.FAILED_PRECONDITION, "STALE_COMMAND")
    *_, last = c.WatchTask(pb.WatchTaskRequest(task=t.id))
    assert last.task.state == pb.TASK_STATE_COMPLETED and plain(last.task.result.struct_value)["updates"] == 10


def test_sessions_and_roles_apply(door):
    bare = rpc.RobotServiceStub(grpc.insecure_channel(door.address))
    refused(lambda: bare.ListDevices(pb.ListDevicesRequest(), timeout=5), grpc.StatusCode.UNAUTHENTICATED, "UNAUTHENTICATED")
    viewer = Client(door, "viewer")
    viewer.ListDevices(pb.ListDevicesRequest())
    refused(lambda: viewer.ConnectDevice(pb.ConnectDeviceRequest(device="arm")), grpc.StatusCode.PERMISSION_DENIED)
    refused(lambda: viewer.CreateTask(pb.CreateTaskRequest(device="arm", capability="arm.home")), grpc.StatusCode.PERMISSION_DENIED)
    operator = Client(door, "operator")
    refused(lambda: operator.GetDevice(pb.GetDeviceRequest(device="nope")), grpc.StatusCode.NOT_FOUND, "UNKNOWN_DEVICE")
    operator.ConnectDevice(pb.ConnectDeviceRequest(device="arm"))
    refused(lambda: operator.CreateTask(pb.CreateTaskRequest(device="arm", capability="arm.move_to", args=struct({"target": {"value": [1, 2, 3], "unit": "mm", "frame": "world"}}))), grpc.StatusCode.INVALID_ARGUMENT, "UNIT_MISMATCH")


def test_events_are_streamed_and_the_stream_ends_with_the_runtime(door):
    c = Client(door, "operator")
    events = c.WatchEvents(pb.WatchEventsRequest(topic="device.*"))
    events.initial_metadata()  # subscribed from here on
    c.ConnectDevice(pb.ConnectDeviceRequest(device="arm"))
    e = next(events)
    assert e.topic == "device.state" and e.source == "arm" and plain(e.data)["link"] == "starting"
    door.daemon.kill()
    started = time.monotonic()
    with pytest.raises(grpc.RpcError):
        for _ in events:
            pass
    assert time.monotonic() - started < 5
    refused(lambda: c.ListDevices(pb.ListDevicesRequest()), grpc.StatusCode.UNAVAILABLE)
    door.daemon.start()
    assert Daemon.until(lambda: c.ListDevices(pb.ListDevicesRequest()).devices)


def test_numbers_keep_their_type_through_struct():
    data = {"pin": 7, "x": 0.5, "big": 2**40, "deep": [{"n": 1, "ok": True, "none": None}], "text": "7"}
    back = plain(struct(data))
    assert back == data and isinstance(back["pin"], int) and isinstance(back["x"], float) and back["deep"][0]["ok"] is True
