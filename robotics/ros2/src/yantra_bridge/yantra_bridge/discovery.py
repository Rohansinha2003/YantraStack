"""Every device of the YantraStack runtime in ROS: a list, events, diagnostics, and a service that connects them."""

from __future__ import annotations

import json
from typing import Any

from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.node import Node
from rclpy.time import Time
from rosidl_runtime_py import set_message_fields
from yantra_interfaces.msg import Device, DeviceList, Event
from yantra_interfaces.srv import ConnectDevice
from yantrastack import ConnectionFailed, Runtime, YantraError

from .robot import LATCHED, spin

Json = dict[str, Any]
LEVELS = {"ok": DiagnosticStatus.OK, "warning": DiagnosticStatus.WARN, "fault": DiagnosticStatus.ERROR}


def describe(d: Json) -> Json:
    about, fault = d.get("descriptor") or {}, d.get("fault") or {}
    return {"id": d["id"], "driver": d["driver"], "simulated": d["simulated"], "link": d["link"], "manufacturer": str(about.get("manufacturer") or ""), "model": str(about.get("model") or ""),
            "firmware_version": str(about.get("firmware_version") or ""), "interfaces": d["interfaces"], "capabilities": [x["name"] for x in d["capabilities"]], "armed": bool(d["armed_until"]),
            "fault_code": str(fault.get("code") or ""), "fault_message": str(fault.get("message") or "")}


class Discovery(Node):  # type: ignore[misc]
    def __init__(self, runtime: Runtime | None = None) -> None:
        super().__init__("yantra_discovery")
        self.runtime = runtime or Runtime()
        shared = ReentrantCallbackGroup()
        self.devices = self.create_publisher(DeviceList, "yantra/devices", LATCHED)
        self.events = self.create_publisher(Event, "yantra/events", 50)
        self.diagnostics = self.create_publisher(DiagnosticArray, "/diagnostics", 10)
        self.create_service(ConnectDevice, "yantra/connect_device", self.connect, callback_group=shared)
        self.known: list[Json] = []
        self.runtime.on("*", self.on_event)
        self.create_timer(1.0, self.look, shared)
        self.look()

    def on_event(self, event: Json) -> None:
        if event["topic"] == "task.progress":  # the actions report it
            return
        stamp = Time(nanoseconds=int(event["at"]) * 1_000_000).to_msg()
        data = event.get("data") or {}
        self.events.publish(Event(stamp=stamp, topic=event["topic"], severity=event.get("severity") or "info", device=str(data.get("device") or event.get("source") or ""), data_json=json.dumps(data)))

    def look(self) -> None:
        if self.runtime.closed:
            raise ConnectionFailed("RUNTIME_STOPPED", "The connection to the YantraStack runtime is lost.")
        now, found = self.get_clock().now().to_msg(), self.runtime.call("devices.list")
        listed = [describe(d) for d in found]
        if listed != self.known or not self.known:
            self.known = listed
            message = DeviceList(devices=[self.device(d) for d in listed])
            message.header.stamp = now
            self.devices.publish(message)
        report = DiagnosticArray(status=[self.diagnose(d) for d in found])
        report.header.stamp = now
        self.diagnostics.publish(report)

    @staticmethod
    def device(fields: Json) -> Any:
        out = Device()
        set_message_fields(out, fields)
        return out

    @staticmethod
    def diagnose(d: Json) -> Any:
        status, fault = d.get("status") or {}, d.get("fault") or {}
        online = d["link"] == "online"
        level = LEVELS.get(status.get("health", ""), DiagnosticStatus.WARN) if online else DiagnosticStatus.ERROR if fault else DiagnosticStatus.STALE
        message = fault.get("message") or status.get("message") or ("Working" if online else f"The device is {d['link']}")
        values = {"link": d["link"], "health": status.get("health", "unknown"), "simulated": d["simulated"], "armed": bool(d["armed_until"])}
        return DiagnosticStatus(level=level, name=f"yantra: {d['id']}", hardware_id=d["id"], message=message, values=[KeyValue(key=k, value=str(v).lower() if isinstance(v, bool) else str(v)) for k, v in values.items()])

    def connect(self, request: Any, response: Any) -> Any:
        try:
            self.runtime.call("devices.connect" if request.connect else "devices.disconnect", _timeout=90, device=request.device)
            response.success = True
        except YantraError as exc:
            response.error_code, response.message = exc.code, exc.message
        return response

    def destroy_node(self) -> None:
        self.runtime.close()
        super().destroy_node()


def main() -> None:
    spin(Discovery)
