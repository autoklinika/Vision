"""One-shot stock launch route check; never launches an AgileX CAN driver.

Run explicitly on Vision NVMe with the prepared vendor model prefix sourced.
Use an otherwise empty local ROS domain 230 and only a fixture topic.
No motion command or drive-service call is made.
"""
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import time

import rclpy
from ament_index_python.packages import get_package_prefix
from controller_manager_msgs.srv import ListControllers, ListHardwareComponents
from control_msgs.msg import JointTrajectoryControllerState
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState

NS = "/vision_route_fixture"
OUTPUT = NS + "/command_sink/joint_states"
FEEDBACK = NS + "/feedback/joint_states"
CAN_TX = Path("/sys/class/net/can0/statistics/tx_packets")


def main():
    if (os.environ.get("ROS_DOMAIN_ID") != "230"
            or os.environ.get("ROS_LOCALHOST_ONLY") != "1"):
        raise RuntimeError("requires isolated local fixture domain 230")
    root = Path.cwd().resolve()
    if not root.is_relative_to(Path("/srv/vision-data/staging")) or (root / ".git").exists():
        raise RuntimeError("requires disposable private NVMe working directory")
    prefix = Path(get_package_prefix("agx_arm_moveit")).resolve()
    if not prefix.is_relative_to(Path("/srv/vision-data/staging")):
        raise RuntimeError("requires prepared private vendor configuration")
    plugin = (prefix / "share/agx_arm_moveit/config/agx_arm.ros2_control.xacro").read_text()
    if "<plugin>mock_components/GenericSystem</plugin>" not in plugin or plugin.count("<plugin>") != 1:
        raise RuntimeError("vendor mock hardware required")
    before = int(CAN_TX.read_text())
    rclpy.init()
    n = rclpy.create_node("vision_vendor_route_check")
    process = None
    samples = {}
    try:
        until = time.monotonic() + 2
        while time.monotonic() < until:
            rclpy.spin_once(n, timeout_sec=.1)
        if set(n.get_node_names_and_namespaces()) != {("vision_vendor_route_check", "/")}:
            raise RuntimeError("fixture ROS domain is not empty")
        n.create_subscription(JointState, OUTPUT,
                              lambda m: samples.update(output=m), qos_profile_sensor_data)
        n.create_subscription(JointTrajectoryControllerState, NS + "/arm_controller/controller_state",
                              lambda m: samples.update(jtc=m), qos_profile_sensor_data)
        lc = n.create_client(ListControllers, NS + "/controller_manager/list_controllers")
        hw = n.create_client(ListHardwareComponents, NS + "/controller_manager/list_hardware_components")
        tcp = json.dumps(json.loads((prefix / "tcp-offset.json").read_text()))
        with (root / "stock-route.log").open("w") as log:
            process = subprocess.Popen(
                ["ros2", "launch", "agx_arm_moveit", "demo.launch.py",
                 "namespace:=vision_route_fixture", "arm_type:=nero", "effector_type:=none",
                 "tcp_offset:=" + tcp, "follow:=true", "feedback_topic:=" + FEEDBACK,
                 "control_topic:=" + OUTPUT, "allow_trajectory_execution:=false",
                 "auto_control_gate:=false", "use_rviz:=false", "db:=false"],
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("fixture launch exited")
                rclpy.spin_once(n, timeout_sec=.1)
                if len(samples) == 2 and lc.service_is_ready() and hw.service_is_ready():
                    break
            if len(samples) != 2 or not lc.service_is_ready() or not hw.service_is_ready():
                raise RuntimeError("fixture controllers or joint states unavailable")
            def call(client, request):
                f = client.call_async(request)
                rclpy.spin_until_future_complete(n, f, timeout_sec=4)
                if not f.done() or f.result() is None:
                    raise RuntimeError("fixture service timeout")
                return f.result()
            ctrls = call(lc, ListControllers.Request()).controller
            active = {c.name: c.type for c in ctrls if c.state == "active"}
            if active.get("arm_controller") != "joint_trajectory_controller/JointTrajectoryController" or active.get("joint_state_broadcaster") != "joint_state_broadcaster/JointStateBroadcaster":
                raise RuntimeError("expected active stock controllers")
            components = call(hw, ListHardwareComponents.Request()).component
            if not components or not all(c.plugin_name == "mock_components/GenericSystem" and c.state.label == "active" for c in components):
                raise RuntimeError("unexpected hardware plugin")
            out, jtc = samples["output"], samples["jtc"]
            joints = {f"joint{i}" for i in range(1,8)}
            if set(out.name) != joints or len(out.position) != 7 or set(jtc.joint_names) != joints or len(jtc.feedback.positions) != 7:
                raise RuntimeError("incomplete joint state")
            a, b = dict(zip(out.name, out.position)), dict(zip(jtc.joint_names, jtc.feedback.positions))
            if not all(math.isfinite(a[j]) and math.isfinite(b[j]) for j in joints):
                raise RuntimeError("nonfinite joint state")
            delta = max(abs(a[j] - b[j]) for j in joints)
            if delta > 1e-9:
                raise RuntimeError("fixture broadcaster/JTC mismatch")
            pubs = [(x.node_namespace,x.node_name) for x in n.get_publishers_info_by_topic(OUTPUT)]
            if pubs != [(NS,"joint_state_broadcaster")]:
                raise RuntimeError("not a direct stock broadcaster")
            if any(t.startswith("/nero_guarded/") for t,_ in n.get_topic_names_and_types()):
                raise RuntimeError("physical namespace detected in fixture domain")
            if any("agx_arm_ctrl" in name for name,_ in n.get_node_names_and_namespaces()):
                raise RuntimeError("unexpected vendor CAN driver in fixture")
            print("PASS stock direct remap:", OUTPUT, "publisher", pubs, "joints",len(joints),
                  "JTC mismatch rad",delta,flush=True)
            print("PASS stock controllers:", active, "mock hardware only",flush=True)
    finally:
        if process is not None:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid,signal.SIGKILL)
                    process.wait(timeout=5)
            # If launch exited but left any children in its own process group,
            # terminate that specific fixture group only.
            try:
                os.killpg(process.pid,0)
            except ProcessLookupError:
                pass
            else:
                os.killpg(process.pid,signal.SIGKILL)
        n.destroy_node()
        rclpy.shutdown()
        after = int(CAN_TX.read_text())
        print("Physical CAN TX before/after",before,after,flush=True)
        if after != before:
            raise RuntimeError("physical CAN traffic changed")


if __name__ == "__main__":
    main()

