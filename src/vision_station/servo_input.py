"""Simulation-only keyboard intent -> SI Cartesian velocity; no robot driver."""
import math
import time

from .inspection import HEX32

KEYS = {
    "ArrowUp": (0, 1), "ArrowDown": (0, -1),
    "ArrowRight": (1, 1), "ArrowLeft": (1, -1),
    "PageUp": (2, 1), "PageDown": (2, -1),
    "KeyE": (3, 1), "KeyQ": (3, -1),
    "KeyF": (4, 1), "KeyR": (4, -1),
    "KeyG": (5, 1), "KeyT": (5, -1),
}
FIELDS = {"instanceId", "key", "linearMmS", "angularDegS", "sentAt"}
DRIVE_FIELDS = {"instanceId", "action", "sentAt"}
DRIVE_ACTIONS = ("ENABLE", "HOLD", "DISABLE")


def velocity(intent, *, now_ms=None):
    """Only unit conversion and key mapping, not kinematics or a motion loop."""
    if type(intent) is not dict or set(intent) != FIELDS:
        raise ValueError("invalid input")
    instance, key = intent["instanceId"], intent["key"]
    if not isinstance(instance, str) or not HEX32.fullmatch(instance):
        raise ValueError("invalid instance")
    if key is not None and (type(key) is not str or key not in KEYS):
        raise ValueError("invalid key")
    linear, angular, sent = (intent[k] for k in ("linearMmS", "angularDegS", "sentAt"))
    if (type(linear) not in (int, float) or not 1 <= linear <= 5
            or type(angular) not in (int, float) or not 1 <= angular <= 2
            or type(sent) is not int):
        raise ValueError("invalid simulation velocity or timestamp")
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    if not 0 <= now - sent <= 150:
        raise ValueError("expired simulation input")
    result = [0.0] * 6
    if key is not None:
        axis, sign = KEYS[key]
        result[axis] = sign * (linear / 1000 if axis < 3 else math.radians(angular))
    return tuple(result)


def valid_report(value):
    return (type(value) is dict and set(value) == {"schema", "source", "instanceId", "available", "drive"}
            and value["schema"] == "vision.api.simulation-servo.v1" and value["source"] == "STATION"
            and isinstance(value["instanceId"], str) and HEX32.fullmatch(value["instanceId"]) is not None
            and type(value["available"]) is bool
            and (value["drive"] is None or valid_drive(value["drive"])))

def valid_drive(value):
    return (type(value) is dict and set(value) == {"enabled", "gateAcknowledged"}
            and type(value["enabled"]) is list and len(value["enabled"]) == 7
            and all(x is None or type(x) is bool for x in value["enabled"])
            and (value["gateAcknowledged"] is None or type(value["gateAcknowledged"]) is bool))


def valid_drive_intent(value):
    return (type(value) is dict and set(value) == DRIVE_FIELDS
            and isinstance(value["instanceId"], str) and HEX32.fullmatch(value["instanceId"]) is not None
            and value["action"] in DRIVE_ACTIONS and type(value["sentAt"]) is int
            and 0 <= time.time_ns() // 1_000_000 - value["sentAt"] <= 1000)
