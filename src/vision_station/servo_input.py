"""Keyboard intent -> SI Cartesian velocity; no robot driver or kinematics."""
import math
import stat
import time
from contextlib import contextmanager
from pathlib import Path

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
# Vendor ROS _enable_arm waits up to 30 s for low-speed feedback, then
# uses its nominal 5 s SDK enable/disable loop. These are client response
# budgets for disconnected stationary commissioning, not motion deadlines.
VENDOR_ENABLE_RESPONSE_TIMEOUT = 45.0
VENDOR_DISABLE_RESPONSE_TIMEOUT = 10.0
VENDOR_CONTROL_RESPONSE_TIMEOUT = 2.0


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


def drive_result_matches(action, result, report, *, uncertain=False):
    """Validate the isolated fixture's result against its subsequent report."""
    if not valid_drive(result) or not valid_drive(report):
        return False
    projected = {**result, "gateAcknowledged": None} if uncertain else result
    return (projected == report and
            ((action == "ENABLE" and result == {"enabled": [True] * 7, "gateAcknowledged": True})
             or (action == "HOLD" and result["gateAcknowledged"] is False)
             or (action == "DISABLE" and result == {"enabled": [False] * 7, "gateAcknowledged": False})))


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

    The caller must establish the commissioning prerequisites. The DEV
    transport and the isolated fixture share this service sequence.
    ENABLE deliberately leaves the motion gate closed.
    """
    from std_srvs.srv import Empty, SetBool

    if action not in DRIVE_ACTIONS:
        raise ValueError("Unknown action")
    if action == "HOLD":
        try:
            vendor_gate_request(invoke, acknowledge_gate, False)
        finally:
            # Like the Stream Deck HOLD path, request stopping even if gate
            # closure is uncertain. An exception still reaches the caller.
            if invoke("emergency_stop", Empty.Request()) is None:
                raise RuntimeError("Vendor HOLD outcome unknown")
        # Empty acknowledges only receipt, not stopping or holding position.
        return
    if action == "DISABLE":
        vendor_gate_request(invoke, acknowledge_gate, False)
    enabled = action == "ENABLE"
    response = invoke("enable_agx_arm", SetBool.Request(data=enabled))
    if response is None or response.success is not True:
        raise RuntimeError("Vendor drive request failed")
    confirm_drives(enabled)


def valid_manual_dev_report(value):
    return (type(value) is dict and value.get("schema") == MANUAL_DEV_SCHEMA
            and valid_report({**value, "schema": "vision.api.simulation-servo.v1"}))


def manual_feedback(report, enabled):
    """Require startup interlocks and observed drive state, not gate readback.

    Vendor control_enabled is static startup configuration: control_enable
    changes an internal attribute, not that parameter. Retain the required
    startup values; only the separate service acknowledgement tracks software
    gate requests. Neither configuration nor acknowledgement proves a stop.
    """
    return (report["graph"] == "ACTIVE" and report["observer"] == "ACTIVE"
            and report["motors"] is not None and report["parameters"] is not None
            and report["joints"] is not None
            and report["parameters"]["values"].get("control_enabled") is False
            and report["parameters"]["values"].get("auto_enable") is False
            and all(row["enabled"] is enabled for row in report["motors"]["rows"]))


def disconnected_feedback(report):
    return manual_feedback(report, False)


class DevServoPublisher:
    """Direct Servo input and opt-in orchestration of the existing DEV ROS services."""
    TOPIC = "/vision_motion_dev/servo_node/delta_twist_cmds"
    JTC = "/vision_motion_dev/arm_controller/joint_trajectory"
    OUTPUT = "/vision_motion_dev/unconnected/joint_states"
    PHYSICAL = "/nero_guarded/control/"
    COMMAND_SINK = "/vision_motion_dev/unconnected/joint_commands"
    CONTROLLER = "/vision_motion_dev/arm_controller"

    def __init__(self, *, drive_commissioning=False, stop_log=None):
        import os
        import rclpy
        from rclpy.context import Context
        from rclpy.signals import SignalHandlerOptions
        from geometry_msgs.msg import TwistStamped
        if os.environ.get("ROS_DOMAIN_ID") != "181" or os.environ.get("ROS_LOCALHOST_ONLY") != "1":
            raise ValueError("local physical DEV ROS domain required")
        if stop_log is not None and not drive_commissioning:
            raise ValueError("connected MANUAL requires drive commissioning")
        self.stop_log = Path(stop_log) if stop_log is not None else None
        self.connected = self.stop_log is not None
        self.context = Context()
        rclpy.init(context=self.context, signal_handler_options=SignalHandlerOptions.NO)
        self.node = rclpy.create_node("vision_core_manual_dev", context=self.context)
        self.message = TwistStamped
        self.publisher = self.node.create_publisher(TwistStamped, self.TOPIC, 1)
        self.drive_clients = None
        if drive_commissioning:
            from std_srvs.srv import Empty, SetBool
            self.drive_clients = {name: self.node.create_client(kind, "/nero_guarded/" + name)
                                  for name, kind in (("control_enable", SetBool),
                                                     ("enable_agx_arm", SetBool),
                                                     ("emergency_stop", Empty))}

    def drive_owner(self):
        from .nero import NODE
        names = self.node.get_node_names_and_namespaces()
        if sum(ns.rstrip("/") + "/" + name == NODE for name, ns in names) != 1:
            return False
        try:
            providers = {key: [] for key in self.drive_clients}
            for name, ns in names:
                for service, types in self.node.get_service_names_and_types_by_node(name, ns):
                    for key in providers:
                        if service == "/nero_guarded/" + key:
                            providers[key].append((ns.rstrip("/") + "/" + name, tuple(types)))
            return all(providers[key] == [(NODE, ("std_srvs/srv/" +
                       ("Empty" if key == "emergency_stop" else "SetBool"),))]
                       for key in providers)
        except Exception:
            return False

    def invoke_drive(self, name, request, *, before_send=None):
        if self.drive_clients is None or not self.drive_owner():
            raise RuntimeError("Vendor service owner unavailable")
        client = self.drive_clients[name]
        if not client.wait_for_service(timeout_sec=0.5) or not self.drive_owner():
            raise RuntimeError("Vendor service unavailable")
        timeout = (VENDOR_ENABLE_RESPONSE_TIMEOUT if request.data else VENDOR_DISABLE_RESPONSE_TIMEOUT
                   ) if name == "enable_agx_arm" else VENDOR_CONTROL_RESPONSE_TIMEOUT
        response = self._call(client, request, timeout, before_send=before_send)
        if not self.drive_owner():
            raise RuntimeError("Vendor service owner changed")
        return response

    def _call(self, client, request, timeout, *, before_send=None):
        import rclpy
        from rclpy.executors import SingleThreadedExecutor

        executor = SingleThreadedExecutor(context=self.context)
        try:
            # Revalidate after discovery waits and executor construction, at
            # the last local boundary before submitting the service request.
            if before_send is not None:
                before_send()
            future = client.call_async(request)
            try:
                rclpy.spin_until_future_complete(self.node, future, executor=executor, timeout_sec=timeout)
                if not future.done():
                    raise RuntimeError("ROS service outcome unknown")
                return future.result()
            finally:
                if not future.done():
                    # Remove only the local future. The vendor may still execute
                    # the request; this is not remote cancellation or permission to retry.
                    client.remove_pending_request(future)
        finally:
            executor.shutdown()

    def stop_snapshot(self):
        try:
            info = self.stop_log.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode):
            return None
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)

    @contextmanager
    def lock_gate_open(self, snapshot):
        """Serialize opening with the existing Stream Deck HOLD client."""
        import fcntl

        lock_path = self.stop_log.with_name(self.stop_log.name + ".lock")
        with lock_path.open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if snapshot is None or self.stop_snapshot() != snapshot:
                raise RuntimeError("Local HOLD invalidated motion authorization")
            yield

    def controller_matches(self, feedback, *, timeout):
        from control_msgs.msg import JointTrajectoryControllerState
        from rclpy.qos import qos_profile_sensor_data
        from rclpy.wait_for_message import wait_for_message

        rows = feedback["joints"]["rows"]
        measured = {row["joint"]: row["positionRad"] for row in rows}
        ok, state = wait_for_message(
            JointTrajectoryControllerState, self.node, self.CONTROLLER + "/controller_state",
            time_to_wait=timeout, qos_profile=qos_profile_sensor_data,
        )
        if not ok or len(measured) != 7 or len(state.joint_names) != 7 or set(state.joint_names) != set(measured):
            return False
        stamp = state.header.stamp.sec * 1_000_000_000 + state.header.stamp.nanosec
        if not 0 <= self.node.get_clock().now().nanoseconds - stamp <= 250_000_000:
            return False
        return all(len(p.positions) == 7 and all(
            abs(value - measured[joint]) < .00005
            for joint, value in zip(state.joint_names, p.positions)
        ) for p in (state.feedback, state.reference))

    def prepare_measured_controller(self, feedback):
        """Reset the stock controller after software gate closure is acknowledged."""
        from builtin_interfaces.msg import Duration
        from controller_manager_msgs.srv import ListHardwareComponents, SwitchController
        from moveit_msgs.msg import PlanningSceneComponents
        from moveit_msgs.srv import GetPlanningScene
        from rcl_interfaces.msg import ParameterType
        from rcl_interfaces.srv import GetParameters
        from std_srvs.srv import SetBool

        deadline = time.monotonic() + 2.5

        def request(kind, path, value):
            client = self.node.create_client(kind, path)
            try:
                if not client.wait_for_service(timeout_sec=min(.4, max(0., deadline - time.monotonic()))):
                    raise RuntimeError("Measured MANUAL service unavailable")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("Measured MANUAL preparation timed out")
                return self._call(client, value, remaining)
            finally:
                self.node.destroy_client(client)

        hardware = request(ListHardwareComponents, "/vision_motion_dev/controller_manager/list_hardware_components",
                           ListHardwareComponents.Request())
        if hardware is None or [component.plugin_name for component in hardware.component] != [
            "joint_state_topic_hardware_interface/JointStateTopicSystem"
        ]:
            raise RuntimeError("Measured MANUAL hardware interface unavailable")
        scene_request = GetPlanningScene.Request()
        scene_request.components.components = (
            PlanningSceneComponents.WORLD_OBJECT_GEOMETRY | PlanningSceneComponents.ROBOT_STATE_ATTACHED_OBJECTS
        )
        scene = request(GetPlanningScene, "/vision_motion_dev/get_planning_scene", scene_request)
        if (scene is None or not scene.scene.world.collision_objects
                or not any(tool.link_name == "link7" for tool in scene.scene.robot_state.attached_collision_objects)):
            raise RuntimeError("MANUAL collision scene unavailable")
        params = request(GetParameters, self.CONTROLLER + "/get_parameters", GetParameters.Request(names=[
            "set_last_command_interface_value_as_state_on_activation", "interpolate_from_desired_state",
        ]))
        if params is None or len(params.values) != 2 or any(
            v.type != ParameterType.PARAMETER_BOOL or v.bool_value for v in params.values
        ):
            raise RuntimeError("Joint trajectory controller is not configured for measured activation")

        pause_path = "/vision_motion_dev/servo_node/pause_servo"
        paused = request(SetBool, pause_path, SetBool.Request(data=True))
        if paused is None or not paused.success:
            raise RuntimeError("Servo did not pause")
        for field in ("deactivate_controllers", "activate_controllers"):
            switch = SwitchController.Request(strictness=SwitchController.Request.STRICT, timeout=Duration(sec=1))
            setattr(switch, field, ["arm_controller"])
            response = request(SwitchController, "/vision_motion_dev/controller_manager/switch_controller", switch)
            if response is None or not response.ok:
                raise RuntimeError("Controller reactivation failed")

        remaining = deadline - time.monotonic()
        if remaining <= 0 or not self.controller_matches(feedback, timeout=remaining):
            raise RuntimeError("Controller did not acquire the measured position")
        resumed = request(SetBool, pause_path, SetBool.Request(data=False))
        if resumed is None or not resumed.success:
            raise RuntimeError("Servo did not resume")

    @staticmethod
    def _endpoints(infos):
        return [(i.node_namespace, i.node_name) for i in infos]

    def ready(self):
        n = self.node
        physical = [t for t, _ in n.get_topic_names_and_types()
                    if t.startswith(self.PHYSICAL)]
        target = self.PHYSICAL + "joint_states"
        if target not in physical or any(n.count_publishers(t) for t in physical if t != target):
            return False
        if self.connected:
            publishers = self._endpoints(n.get_publishers_info_by_topic(target))
            if (n.count_publishers(self.COMMAND_SINK) != 0
                    or self._endpoints(n.get_subscriptions_info_by_topic(target))
                    != [("/nero_guarded", "agx_arm_ctrl_single_node")]
                    or len(publishers) != 1 or publishers[0][0] != "/vision_motion_dev"):
                return False
        elif n.count_publishers(target) != 0:
            return False
        return (n.count_subscribers(self.OUTPUT) == 0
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
