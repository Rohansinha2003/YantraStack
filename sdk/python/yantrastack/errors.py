"""Structured errors. Match on the class or on ``error.code``, never on the message text."""

from __future__ import annotations

from typing import Any


class YantraError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        return f"{self.message} [{self.code}]"

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class ConnectionFailed(YantraError):
    """The runtime cannot be reached."""


class PermissionDenied(YantraError):
    """This session may not do that."""


class InvalidArguments(YantraError):
    """An argument is missing, out of range, or in the wrong unit or frame."""


class DeviceUnavailable(YantraError):
    """The device is unknown, offline or faulted."""


class ResourceBusy(YantraError):
    """Another task or application owns the machine."""


class SafetyRefused(YantraError):
    """Physical motion is not allowed right now."""


class TaskRefused(YantraError):
    """The device cannot do this task, for example because the target is out of reach."""


_CLASSES: dict[str, type[YantraError]] = {
    **dict.fromkeys(("RUNTIME_UNREACHABLE", "RUNTIME_STOPPED", "UNAUTHENTICATED"), ConnectionFailed),
    **dict.fromkeys(("PERMISSION_DENIED", "PERMISSION_NOT_GRANTABLE"), PermissionDenied),
    **dict.fromkeys(
        ("MISSING_PARAM", "UNKNOWN_PARAM", "TYPE_MISMATCH", "UNIT_REQUIRED", "UNIT_MISMATCH", "FRAME_MISMATCH",
         "OUT_OF_RANGE", "NOT_ALLOWED", "CHOOSE_ONE", "INVALID_REQUEST", "UNSUPPORTED_CAPABILITY"), InvalidArguments),
    **dict.fromkeys(
        ("UNKNOWN_DEVICE", "DEVICE_OFFLINE", "CONNECTION_LOST", "DRIVER_EXITED", "DRIVER_TIMEOUT", "DISCONNECTED",
         "INCOMPATIBLE_DEVICE", "INCOMPATIBLE_DRIVER"), DeviceUnavailable),
    **dict.fromkeys(("RESOURCE_BUSY", "RESOURCE_LEASED"), ResourceBusy),
    **dict.fromkeys(
        ("PHYSICAL_MOTION_DISABLED", "NOT_COMMISSIONED", "NOT_CALIBRATED", "CALIBRATION_CHANGED", "NOT_ARMED",
         "STALE_COMMAND", "STALE_PLAN", "HARDWARE_NOT_CONFIRMED"), SafetyRefused),
    **dict.fromkeys(
        ("OUT_OF_REACH", "JOINT_LIMIT", "COLLISION", "UNKNOWN_OBJECT", "UNKNOWN_LOCATION", "INVALID_PLAN", "NO_PATH",
         "OUTSIDE_WORKSPACE", "LOCATION_OCCUPIED"), TaskRefused),
}


def from_code(code: str, message: str, details: dict[str, Any] | None = None) -> YantraError:
    return _CLASSES.get(code, YantraError)(code, message, details)
