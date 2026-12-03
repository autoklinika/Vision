"""Keyboard intent -> SI Cartesian velocity; no robot driver or kinematics."""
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
MANUAL_DEV_SCHEMA = "vision.api.manual-dev-servo.v1"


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
        raise ValueError("invalid MANUAL velocity or timestamp")
    now = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    if not 0 <= now - sent <= 150:
        raise ValueError("expired MANUAL input")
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


def vendor_gate_request(invoke, acknowledge, enabled):
    """Use the stock SetBool service; an acknowledgement is not safety feedback."""
    from std_srvs.srv import SetBool

    if type(enabled) is not bool:
        raise ValueError("invalid vendor gate request")
    acknowledge(None)
    response = invoke("control_enable", SetBool.Request(data=enabled))
    if response is None or response.success is not True:
        raise RuntimeError("Vendor rejected gate request")
    acknowledge(enabled)


def vendor_drive_action(action, *, invoke, acknowledge_gate, confirm_drives):
    """Shared vendor service calls, with no ROS node, clients, or retry loop.

    The caller must establish the commissioning prerequisites. This is used
    by the existing isolated test fixture only until physical commissioning
    is accepted. ENABLE deliberately does not open the motion gate.
    """
    from std_srvs.srv import Empty, SetBool

    if action not in DRIVE_ACTIONS:
        raise ValueError("Unknown action")
    if action in ("HOLD", "DISABLE"):
        vendor_gate_request(invoke, acknowledge_gate, False)
    if action == "HOLD":
        if invoke("emergency_stop", Empty.Request()) is None:
            raise RuntimeError("Vendor HOLD outcome unknown")
        # Empty acknowledges only receipt, not stopping or holding position.
        return
    enabled = action == "ENABLE"
    response = invoke("enable_agx_arm", SetBool.Request(data=enabled))
    if response is None or response.success is not True:
        raise RuntimeError("Vendor drive request failed")
    confirm_drives(enabled)


def valid_manual_dev_report(value):
    return (type(value) is dict and value.get("schema") == MANUAL_DEV_SCHEMA
            and value.get("drive") is None
            and valid_report({**value, "schema": "vision.api.simulation-servo.v1"}))


def disconnected_feedback(report):
    """Reuse the existing validated read-only NERO observation; fail closed."""
    return (report["graph"] == "ACTIVE" and report["observer"] == "ACTIVE"
            and report["motors"] is not None and report["parameters"] is not None
            and report["joints"] is not None
            and report["parameters"]["values"].get("control_enabled") is False
            and report["parameters"]["values"].get("auto_enable") is False
            and all(row["enabled"] is False for row in report["motors"]["rows"]))


class DevServoPublisher:
    """One direct standard ROS publisher inside Core, only for disconnected DEV.

    No subscriptions to robot telemetry, CAN access, drive service clients,
    trajectory publisher, executor, or command loop.
    """
    TOPIC = "/vision_motion_dev/servo_node/delta_twist_cmds"
    JTC = "/vision_motion_dev/arm_controller/joint_trajectory"
    OUTPUT = "/vision_motion_dev/unconnected/joint_states"
    PHYSICAL = "/nero_guarded/control/"

    def __init__(self):
        import os
        import rclpy
        from rclpy.context import Context
        from rclpy.signals import SignalHandlerOptions
        from geometry_msgs.msg import TwistStamped
        if os.environ.get("ROS_DOMAIN_ID") != "181" or os.environ.get("ROS_LOCALHOST_ONLY") != "1":
            raise ValueError("local physical DEV ROS domain required")
        self.context = Context()
        rclpy.init(context=self.context, signal_handler_options=SignalHandlerOptions.NO)
        self.node = rclpy.create_node("vision_core_manual_dev", context=self.context)
        self.message = TwistStamped
        self.publisher = self.node.create_publisher(TwistStamped, self.TOPIC, 1)

    @staticmethod
    def _endpoints(infos):
        return [(i.node_namespace, i.node_name) for i in infos]

    def ready(self):
        n = self.node
        physical = [t for t, _ in n.get_topic_names_and_types()
                    if t.startswith(self.PHYSICAL)]
        return (self.PHYSICAL + "joint_states" in physical
                and all(n.count_publishers(t) == 0 for t in physical)
                and n.count_subscribers(self.OUTPUT) == 0
                and self._endpoints(n.get_publishers_info_by_topic(self.OUTPUT))
                    == [("/vision_motion_dev", "joint_state_broadcaster")]
                and self._endpoints(n.get_publishers_info_by_topic("/nero_guarded/feedback/joint_states"))
                    == [("/nero_guarded", "agx_arm_ctrl_single_node")]
                and self._endpoints(n.get_publishers_info_by_topic(self.TOPIC))
                    == [("/", "vision_core_manual_dev")]
                and self._endpoints(n.get_subscriptions_info_by_topic(self.TOPIC))
                    == [("/vision_motion_dev", "servo_node")]
                and self._endpoints(n.get_publishers_info_by_topic(self.JTC))
                    == [("/vision_motion_dev", "servo_node")]
                and self._endpoints(n.get_subscriptions_info_by_topic(self.JTC))
                    == [("/vision_motion_dev", "arm_controller")])

    def publish(self, values, sent_at):
        from vision_api.access import ReportUnavailable
        if not self.ready() or not 0 <= time.time_ns() // 1_000_000 - sent_at <= 150:
            raise ReportUnavailable()
        m = self.message()
        m.header.stamp.sec = sent_at // 1000
        m.header.stamp.nanosec = (sent_at % 1000) * 1000000
        m.header.frame_id = "base_link"
        m.twist.linear.x, m.twist.linear.y, m.twist.linear.z = values[:3]
        m.twist.angular.x, m.twist.angular.y, m.twist.angular.z = values[3:]
        self.publisher.publish(m)

    def close(self):
        self.node.destroy_node()
        self.context.try_shutdown()
