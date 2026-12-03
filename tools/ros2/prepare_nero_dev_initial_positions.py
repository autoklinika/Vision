"""Prepare the vendor's initial_positions.yaml for disconnected physical DEV.

One-shot configuration only: no controller, ROS publisher, service call, or CAN access.
Run with the vendor ROS environment sourced and PYTHONPATH pointing at Vision/src.
"""
import argparse
import os
from pathlib import Path
import shutil
import time

import yaml
import rclpy
from ament_index_python.packages import get_package_prefix
from vision_station.nero import NeroMonitor, JOINTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observation", required=True, type=Path)
    parser.add_argument("--prefix", required=True, type=Path)
    args = parser.parse_args()
    if os.environ.get("ROS_DOMAIN_ID") != "181" or os.environ.get("ROS_LOCALHOST_ONLY") != "1":
        parser.error("requires local physical DEV ROS domain 181")
    prefix = args.prefix.resolve()
    if not prefix.is_relative_to(Path("/srv/vision-data")) or prefix.exists():
        parser.error("requires a new configuration prefix on Vision NVMe")
    vendor = Path(get_package_prefix("agx_arm_moveit")).resolve()
    if vendor == prefix or prefix.is_relative_to(vendor):
        parser.error("vendor configuration must remain unchanged")
    rclpy.init()
    node = rclpy.create_node("vision_dev_initial_positions_check")
    try:
        # Discovery is bounded; fail closed if the expected guarded graph is absent.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            names = node.get_node_names_and_namespaces()
            if ("agx_arm_ctrl_single_node", "/nero_guarded") in names:
                break
            time.sleep(.1)
        time.sleep(1)
        topics = dict(node.get_topic_names_and_types())
        physical = [t for t in topics if t.startswith("/nero_guarded/control/")]
        if ("/nero_guarded/control/joint_states" not in physical
                or any(node.count_publishers(t) for t in physical)
                or node.count_subscribers("/vision_motion_dev/unconnected/joint_states")
                or node.count_publishers("/nero_guarded/feedback/joint_states") != 1):
            raise RuntimeError("physical execution is not demonstrably disconnected")
        report = NeroMonitor(args.observation).report("0" * 32)
        if (report["graph"] != "ACTIVE" or report["observer"] != "ACTIVE"
                or report["joints"] is None or report["motors"] is None
                or report["parameters"] is None
                or report["parameters"]["values"].get("control_enabled") is not False
                or report["parameters"]["values"].get("auto_enable") is not False
                or any(row["enabled"] is not False for row in report["motors"]["rows"])
                or any(row["velocityRadS"] != 0.0 for row in report["joints"]["rows"])):
            raise RuntimeError("fresh stationary drive-OFF feedback required")
        values = {row["joint"]: row["positionRad"] for row in report["joints"]["rows"]}
        if tuple(values) != tuple(JOINTS):
            raise RuntimeError("incomplete joint feedback")
        share = prefix / "share"
        package = share / "agx_arm_moveit"
        shutil.copytree(vendor / "share/agx_arm_moveit", package,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        marker = share / "ament_index/resource_index/packages/agx_arm_moveit"
        marker.parent.mkdir(parents=True)
        marker.touch()
        initial = package / "config/initial_positions.yaml"
        data = yaml.safe_load(initial.read_text())
        data["initial_positions"].update(values)
        initial.write_text(yaml.safe_dump(data, sort_keys=False))
        print("Initial positions (rad):", values)
        print("DEV configuration prefix:", prefix)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
