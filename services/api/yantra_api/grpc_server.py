"""The gRPC door. It uses the same sessions, roles and runtime connection as the REST API."""

from __future__ import annotations

import logging
import queue
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

import grpc
from google.protobuf import json_format, struct_pb2
from yantrastack.errors import InvalidArguments, SafetyRefused, YantraError

from .access import AccessError, Identity
from .grpc_gen.yantra.v1 import robot_pb2 as pb
from .grpc_gen.yantra.v1 import robot_pb2_grpc as service
from .web import status_of

if TYPE_CHECKING:
    from .app import State

log = logging.getLogger("yantra.grpc")
Json = dict[str, Any]
CODES = {401: grpc.StatusCode.UNAUTHENTICATED, 403: grpc.StatusCode.PERMISSION_DENIED, 404: grpc.StatusCode.NOT_FOUND, 409: grpc.StatusCode.FAILED_PRECONDITION, 422: grpc.StatusCode.INVALID_ARGUMENT,
         429: grpc.StatusCode.RESOURCE_EXHAUSTED, 503: grpc.StatusCode.UNAVAILABLE}
FINISHED = ("completed", "failed", "cancelled", "faulted")


def struct(data: Json | None) -> struct_pb2.Struct | None:
    if data is None:
        return None
    out = struct_pb2.Struct()
    json_format.ParseDict(data, out)
    return out


def plain(data: struct_pb2.Struct) -> Json:
    """Struct holds every number as a double. Whole numbers become integers again."""
    def tidy(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: tidy(x) for k, x in v.items()}
        if isinstance(v, list):
            return [tidy(x) for x in v]
        return int(v) if isinstance(v, float) and v.is_integer() and abs(v) < 2**53 else v
    return dict(tidy(json_format.MessageToDict(data)))


def capability(c: Json) -> pb.Capability:
    steering = c.get("steering") or {}
    return pb.Capability(name=c["name"], description=c["description"], physical_motion=c["physical_motion"], params=struct(c["params"]), steering=struct(steering.get("params")), steering_timeout_ms=steering.get("timeout_ms", 0))


def device(d: Json) -> pb.Device:
    x = d["descriptor"] or {}
    return pb.Device(id=d["id"], driver=d["driver"], simulated=d["simulated"], link=d["link"], manufacturer=x.get("manufacturer", ""), model=x.get("model", ""), firmware_version=x.get("firmware_version", ""),
                     interfaces=d["interfaces"], capabilities=[capability(c) for c in d["capabilities"]],
                     fault=pb.Problem(code=d["fault"]["code"], message=d["fault"]["message"]) if d["fault"] else None, armed_until_ms=d["armed_until"] or 0)


def task(t: Json) -> pb.Task:
    result = None
    if t.get("result") is not None:
        result = struct_pb2.Value()
        json_format.ParseDict(t["result"], result)
    return pb.Task(id=t["id"], device=t["device"], capability=t["capability"], owner=t["owner"], state=pb.TaskState.Value(f"TASK_STATE_{t['state'].upper()}"), simulated=t["simulated"], stage=t["stage"],
                   progress=t["progress"], args=struct(t["args"]), plan=struct(t["plan"]), result=result, error=pb.Problem(code=t["error"]["code"], message=t["error"]["message"]) if t.get("error") else None,
                   created_at_ms=t["created_at"], started_at_ms=t["started_at"] or 0, finished_at_ms=t["finished_at"] or 0)


class Robots(service.RobotServiceServicer):
    def __init__(self, state: State) -> None:
        self.state = state

    def who(self, context: grpc.ServicerContext) -> Identity:
        given = dict(context.invocation_metadata()).get("authorization", "")
        scheme, _, token = (given.decode() if isinstance(given, bytes) else given).partition(" ")
        who = self.state.access.check(token.strip()) if scheme.lower() == "bearer" and token else None
        if who is None:
            raise AccessError("UNAUTHENTICATED", 'Send an API token as metadata "authorization: Bearer ...".')
        if not self.state.limits["person"].allow(who.token_id):
            raise AccessError("RATE_LIMITED", "Too many requests. Wait a moment.")
        return who

    def call(self, who: Identity, method: str, **params: Any) -> Any:
        return self.state.edge.shared.call(method, _as={"actor": who.actor, "role": who.role}, **params)

    def ListDevices(self, request: pb.ListDevicesRequest, context: grpc.ServicerContext) -> pb.ListDevicesResponse:
        return pb.ListDevicesResponse(devices=[device(d) for d in self.call(self.who(context), "devices.list")])

    def GetDevice(self, request: pb.GetDeviceRequest, context: grpc.ServicerContext) -> pb.GetDeviceResponse:
        return pb.GetDeviceResponse(device=device(self.call(self.who(context), "devices.get", device=request.device)))

    def ConnectDevice(self, request: pb.ConnectDeviceRequest, context: grpc.ServicerContext) -> pb.ConnectDeviceResponse:
        return pb.ConnectDeviceResponse(device=device(self.call(self.who(context), "devices.connect", device=request.device)))

    def ReadState(self, request: pb.ReadStateRequest, context: grpc.ServicerContext) -> pb.ReadStateResponse:
        wanted = {"channels": list(request.channels)} if request.channels else {}
        return pb.ReadStateResponse(channels=struct(self.call(self.who(context), "devices.read", device=request.device, **wanted)["channels"]))

    def WatchState(self, request: pb.WatchStateRequest, context: grpc.ServicerContext) -> Iterator[pb.WatchStateResponse]:
        wanted = set(request.channels)
        latest: queue.Queue[Json] = queue.Queue(1)

        def keep_newest(message: Json) -> None:
            try:
                latest.get_nowait()
            except queue.Empty:
                pass
            latest.put_nowait(message)
        with self.state.edge.open(self.who(context)) as runtime, runtime.watch(request.device, keep_newest, min(60.0, request.hz or 5)):
            while context.is_active():
                try:
                    message = latest.get(timeout=0.5)
                except queue.Empty:
                    if runtime.closed:
                        raise YantraError("RUNTIME_STOPPED", "The runtime stopped.") from None
                    continue
                channels = message["state"]["channels"]
                yield pb.WatchStateResponse(at_ms=message.get("at") or 0, channels=struct({k: v for k, v in channels.items() if not wanted or k in wanted}))

    def CreateTask(self, request: pb.CreateTaskRequest, context: grpc.ServicerContext) -> pb.CreateTaskResponse:
        return pb.CreateTaskResponse(task=task(self.call(self.who(context), "tasks.create", device=request.device, capability=request.capability, args=plain(request.args), timeout_ms=int((request.timeout_s or 120) * 1000))))

    def PlanTask(self, request: pb.PlanTaskRequest, context: grpc.ServicerContext) -> pb.PlanTaskResponse:
        return pb.PlanTaskResponse(task=task(self.call(self.who(context), "tasks.plan", task=request.task)))

    def StartTask(self, request: pb.StartTaskRequest, context: grpc.ServicerContext) -> pb.StartTaskResponse:
        who = self.who(context)
        t = self.call(who, "tasks.get", task=request.task)
        if t["simulated"] != request.simulation:
            raise SafetyRefused("HARDWARE_NOT_CONFIRMED", f"{t['device']} is {'simulated' if t['simulated'] else 'physical hardware'}, but the request says simulation={str(request.simulation).lower()}.")
        if not request.simulation and not request.issued_at_ms:
            raise InvalidArguments("INVALID_REQUEST", "Starting a physical task needs issued_at_ms.")
        return pb.StartTaskResponse(task=task(self.call(who, "tasks.start", task=request.task, basis=request.basis, issued_at=request.issued_at_ms or int(time.time() * 1000))))

    def SteerTask(self, requests: Iterator[pb.SteerTaskRequest], context: grpc.ServicerContext) -> pb.SteerTaskResponse:
        who, updates = self.who(context), 0
        for r in requests:
            self.call(who, "tasks.steer", task=r.task, set_points=plain(r.set_points), issued_at=r.issued_at_ms)
            updates += 1
        return pb.SteerTaskResponse(updates=updates)

    def CancelTask(self, request: pb.CancelTaskRequest, context: grpc.ServicerContext) -> pb.CancelTaskResponse:
        return pb.CancelTaskResponse(task=task(self.call(self.who(context), "tasks.cancel", task=request.task)))

    def GetTask(self, request: pb.GetTaskRequest, context: grpc.ServicerContext) -> pb.GetTaskResponse:
        return pb.GetTaskResponse(task=task(self.call(self.who(context), "tasks.get", task=request.task)))

    def ListTasks(self, request: pb.ListTasksRequest, context: grpc.ServicerContext) -> pb.ListTasksResponse:
        return pb.ListTasksResponse(tasks=[task(t) for t in self.call(self.who(context), "tasks.list", device=request.device, active=request.active, before=request.before, limit=request.limit or 50)])

    def WatchTask(self, request: pb.WatchTaskRequest, context: grpc.ServicerContext) -> Iterator[pb.WatchTaskResponse]:
        changed: queue.SimpleQueue[None] = queue.SimpleQueue()
        with self.state.edge.open(self.who(context)) as runtime, runtime.on("task.*", lambda e: changed.put(None) if e["data"].get("task") == request.task else None):
            while context.is_active():
                t = runtime.call("tasks.get", task=request.task)
                yield pb.WatchTaskResponse(task=task(t))
                if t["state"] in FINISHED:
                    return
                try:
                    changed.get(timeout=1)
                    while not changed.empty():
                        changed.get_nowait()
                except queue.Empty:
                    continue

    def WatchEvents(self, request: pb.WatchEventsRequest, context: grpc.ServicerContext) -> Iterator[pb.WatchEventsResponse]:
        inbox: queue.Queue[Json] = queue.Queue(5000)

        def keep(e: Json) -> None:
            try:
                inbox.put_nowait(e)
            except queue.Full:
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "This client reads too slowly.")
        with self.state.edge.open(self.who(context)) as runtime, runtime.on(request.topic or "*", keep):
            context.send_initial_metadata(())  # tells the client that nothing is missed from now on
            while context.is_active():
                try:
                    e = inbox.get(timeout=0.5)
                except queue.Empty:
                    if runtime.closed:
                        raise YantraError("RUNTIME_STOPPED", "The runtime stopped.") from None
                    continue
                yield pb.WatchEventsResponse(at_ms=e["at"], topic=e["topic"], severity=e["severity"], source=e["source"], data=struct(e["data"]))


class Errors(grpc.ServerInterceptor):
    """Turns YantraStack errors into gRPC status codes, with the error code as metadata."""

    def intercept_service(self, continuation: Callable[[Any], Any], details: Any) -> Any:
        handler = continuation(details)
        if handler is None:
            return None

        def report(context: grpc.ServicerContext, exc: Exception) -> None:
            if isinstance(exc, YantraError):
                context.set_trailing_metadata((("yantra-code", exc.code),))
                context.abort(CODES.get(status_of(exc), grpc.StatusCode.INVALID_ARGUMENT), exc.message)
            log.exception("Unexpected error in %s", details.method, exc_info=exc)
            context.abort(grpc.StatusCode.INTERNAL, "Unexpected error. Details are in the log of this service.")

        def one(request: Any, context: grpc.ServicerContext) -> Any:
            try:
                return (handler.stream_unary or handler.unary_unary)(request, context)
            except Exception as exc:
                if type(exc) is Exception:  # raised by context.abort
                    raise
                return report(context, exc)

        def many(request: Any, context: grpc.ServicerContext) -> Any:
            try:
                yield from handler.unary_stream(request, context)
            except Exception as exc:
                if type(exc) is Exception:
                    raise
                report(context, exc)
        make = grpc.unary_stream_rpc_method_handler if handler.unary_stream else grpc.stream_unary_rpc_method_handler if handler.stream_unary else grpc.unary_unary_rpc_method_handler
        return make(many if handler.unary_stream else one, handler.request_deserializer, handler.response_serializer)


def serve(state: State, host: str, port: int, cert: Path | None = None, key: Path | None = None) -> grpc.Server:
    server = grpc.server(ThreadPoolExecutor(24, "yantra-grpc"), interceptors=[Errors()], options=[("grpc.max_receive_message_length", 4 << 20), ("grpc.so_reuseport", 0)])
    service.add_RobotServiceServicer_to_server(Robots(state), server)
    address = f"{f'[{host}]' if ':' in host else host}:{port}"
    bound = server.add_secure_port(address, grpc.ssl_server_credentials([(key.read_bytes(), cert.read_bytes())])) if cert and key else server.add_insecure_port(address)
    if not bound:
        raise YantraError("PORT_IN_USE", f"gRPC cannot listen on {address}.")
    server.start()
    log.info("gRPC is listening on %s", address)
    return server
