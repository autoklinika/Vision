"""Reuse the archived static table/tool model in disconnected NERO DEV only.

Preparation changes only a private, already initialized configuration prefix.
Application uses standard MoveIt services; no motion publishers or drive calls.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import rclpy
import xacro
import yaml
from ament_index_python.packages import get_package_share_directory
from moveit_msgs.msg import CollisionObject, PlanningScene
from moveit_msgs.srv import ApplyPlanningScene, GetPlanningScene, GetStateValidity
from rcl_interfaces.srv import GetParameters
from rclpy.serialization import deserialize_message
from vision_station.nero import NeroMonitor
from vision_station.servo_input import disconnected_feedback

NS = "/vision_motion_dev"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def xml_key(e):
    def value(s):
        try:
            return tuple(float(x) for x in s.split())
        except ValueError:
            return s
    return (e.tag, sorted((k, value(v)) for k, v in e.attrib.items()),
            value((e.text or "").strip()), tuple(xml_key(x) for x in e))


def geometry(xml):
    root = ET.fromstring(xml)
    return {e.attrib["name"]: xml_key(e) for e in root if e.tag in ("link", "joint")}


def archive_data(root):
    manifest = json.loads((root / "manifest.json").read_text())
    assembly = json.loads((root / "assembly.json").read_text())
    if manifest["physicalExecutionAllowed"] is not False or assembly["physicalExecutionAllowed"] is not False:
        raise ValueError("archive must be the disconnected diagnostic assembly")
    for name in ("model.urdf", "model.srdf", "scene.cdr"):
        if digest(root / name) != manifest["sha256"][name]:
            raise ValueError("archive hash mismatch: " + name)
    for uri, expected in manifest["collisionMeshSha256"].items():
        package, path = uri.removeprefix("package://").split("/", 1)
        if not uri.startswith("package://") or digest(Path(get_package_share_directory(package)) / path) != expected:
            raise ValueError("vendor mesh mismatch: " + uri)
    flange = Path(get_package_share_directory("agx_arm_description")) / "agx_arm_urdf/nero/urdf/nero_with_flange_description.xacro"
    if digest(flange) != assembly["factoryFlangeXacroSha256"]:
        raise ValueError("vendor flange Xacro mismatch")
    scene = deserialize_message((root / "scene.cdr").read_bytes(), PlanningScene)
    if (len(scene.world.collision_objects) != 1
            or len(scene.robot_state.attached_collision_objects) != 1
            or scene.world.octomap.octomap.data):
        raise ValueError("expected the archived table/Sony-only scene")
    tool = scene.robot_state.attached_collision_objects[0]
    if tool.link_name != "link7" or list(tool.touch_links) != ["flange_link"]:
        raise ValueError("unexpected archived tool mounting policy")
    return manifest, scene


def prepare(args, manifest):
    config = args.prefix / "share/agx_arm_moveit/config"
    urdf = config / "agx_arm.urdf.xacro"
    srdf = config / "agx_arm.srdf.xacro"
    if not urdf.is_file() or not (config / "initial_positions.yaml").is_file():
        raise ValueError("run the existing initial positions preparation first")
    text = urdf.read_text()
    old = '$(arg arm_type)_description.urdf'
    if text.count(old) != 1 or text.count('parent link="${flange_link}"') != 1:
        raise ValueError("unexpected vendor Xacro; no changes made")
    text = text.replace(old, 'nero_with_flange_description.xacro')
    text = text.replace('parent link="${flange_link}"', 'parent link="flange_link"')
    # Preserve the reviewed SRDF, including only its existing factory flange pairs.
    semantic = (args.archive / "model.srdf").read_text()
    tcp = manifest["tcp"]
    xyz = [float(v) / 1000 for v in tcp["offsetMm"]]
    rpy = [float(v) for v in tcp["rpyRad"]]
    urdf.write_text(text)
    srdf.write_text(semantic)
    model = xacro.process_file(str(urdf), mappings={
        "arm_type": "nero", "effector_type": "none", "revo2_type": "left",
        "tcp_offset_xyz": " ".join(map(str, xyz)),
        "tcp_offset_rpy": " ".join(map(str, rpy)),
    }).toxml()
    if geometry(model) != geometry((args.archive / "model.urdf").read_text()):
        raise RuntimeError("generated factory model differs from archive")
    servo = yaml.safe_load(args.servo_template.read_text())
    p = servo["/vision_motion_dev/servo_node"]["ros__parameters"]
    if not p["moveit_servo"]["check_collisions"] or not p["moveit_servo"]["check_octomap_collisions"]:
        raise ValueError("collision checking must remain enabled")
    p["robot_description"], p["robot_description_semantic"] = model, semantic
    (args.prefix / "stock-servo.yaml").write_text(yaml.safe_dump(servo, sort_keys=False))
    (args.prefix / "tcp-offset.json").write_text(json.dumps(xyz + rpy))
    print("Archive model match; vendor flange reused, TCP from archive, stock controller unchanged.")


def apply(args, saved):
    rclpy.init()
    n = rclpy.create_node("vision_dev_static_scene_setup")
    def call(typ, name, request):
        c = n.create_client(typ, NS + name)
        try:
            if not c.wait_for_service(timeout_sec=10):
                raise RuntimeError("unavailable " + name)
            f = c.call_async(request)
            rclpy.spin_until_future_complete(n, f, timeout_sec=8)
            if not f.done() or f.result() is None:
                raise RuntimeError("timeout " + name)
            return f.result()
        finally:
            n.destroy_client(c)
    def observe():
        report = NeroMonitor(args.observation).report("0" * 32)
        physical = [t for t, _ in n.get_topic_names_and_types() if t.startswith("/nero_guarded/control/")]
        if (not disconnected_feedback(report) or report["can"] is None
                or len(physical) != 8
                or "/nero_guarded/control/joint_states" not in physical
                or any(n.count_publishers(t) for t in physical)
                or n.count_subscribers(NS + "/unconnected/joint_states")
                or n.count_publishers("/nero_guarded/feedback/joint_states") != 1
                or any(j["velocityRadS"] != 0. for j in report["joints"]["rows"])):
            raise RuntimeError("fresh stationary drive-OFF and disconnected graph required")
        return report
    def read_scene():
        req = GetPlanningScene.Request()
        req.components.components = 1023
        return call(GetPlanningScene, "/get_planning_scene", req).scene
    def pose(p):
        return tuple(round(v, 9) for v in (p.position.x, p.position.y, p.position.z,
                     p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w))
    def signature(o):
        return (o.id, o.header.frame_id, pose(o.pose),
                tuple((p.type, tuple(p.dimensions)) for p in o.primitives),
                tuple(pose(p) for p in o.primitive_poses), len(o.meshes))
    try:
        # DDS discovery can take several seconds after replacing DEV nodes.
        # Retry the complete unchanged preflight, never bypass it.
        deadline = time.monotonic() + 12
        while True:
            try:
                before = observe()
                break
            except RuntimeError:
                if time.monotonic() >= deadline:
                    raise
                rclpy.spin_once(n, timeout_sec=.2)
                time.sleep(.3)
        req = GetParameters.Request(names=["robot_description", "robot_description_semantic"])
        expected = [geometry((args.archive / "model.urdf").read_text()),
                    xml_key(ET.parse(args.archive / "model.srdf").getroot())]
        for name in ("/move_group", "/servo_node"):
            values = call(GetParameters, name + "/get_parameters", req).values
            if len(values) != 2 or [geometry(values[0].string_value),
                    xml_key(ET.fromstring(values[1].string_value))] != expected:
                raise RuntimeError("live model differs from verified archive: " + name)
        current = read_scene()
        if current.world.collision_objects or current.robot_state.attached_collision_objects:
            raise RuntimeError("scene must be empty before applying archive")
        diff = PlanningScene(is_diff=True)
        diff.robot_state.is_diff = True
        diff.world.collision_objects = list(saved.world.collision_objects)
        diff.robot_state.attached_collision_objects = list(saved.robot_state.attached_collision_objects)
        for o in diff.world.collision_objects:
            o.operation = CollisionObject.ADD
        for a in diff.robot_state.attached_collision_objects:
            a.object.operation = CollisionObject.ADD
        if not call(ApplyPlanningScene, "/apply_planning_scene", ApplyPlanningScene.Request(scene=diff)).success:
            raise RuntimeError("MoveIt rejected archive")
        scene = read_scene()
        if ([signature(o) for o in scene.world.collision_objects] != [signature(o) for o in saved.world.collision_objects]
                or [(signature(a.object), a.link_name, list(a.touch_links)) for a in scene.robot_state.attached_collision_objects]
                   != [(signature(a.object), a.link_name, list(a.touch_links)) for a in saved.robot_state.attached_collision_objects]):
            raise RuntimeError("scene readback differs from archive")
        q = GetStateValidity.Request(group_name="arm")
        q.robot_state.is_diff = True
        q.robot_state.joint_state.name = [j["joint"] for j in before["joints"]["rows"]]
        q.robot_state.joint_state.position = [j["positionRad"] for j in before["joints"]["rows"]]
        valid = call(GetStateValidity, "/check_state_validity", q)
        print("World objects:", [o.id for o in scene.world.collision_objects])
        print("Attached objects:", [(a.object.id, a.link_name, list(a.touch_links)) for a in scene.robot_state.attached_collision_objects])
        print("Current pose valid:", valid.valid, "contacts:", [(c.contact_body_1, c.contact_body_2) for c in valid.contacts])
        print("OctoMap bytes:", len(scene.world.octomap.octomap.data))
        after = observe()
        if (after["can"]["txPackets"] != before["can"]["txPackets"]
                or [j["positionRad"] for j in after["joints"]["rows"]] != list(q.robot_state.joint_state.position)):
            raise RuntimeError("physical feedback or CAN TX changed")
        print("CAN TX unchanged:", after["can"]["txPackets"], "drives OFF: 7/7")
        if not valid.valid:
            raise RuntimeError("current pose invalid; leave physical execution disconnected")
    finally:
        n.destroy_node()
        rclpy.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "apply"))
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--prefix", required=True, type=Path)
    parser.add_argument("--servo-template", type=Path)
    parser.add_argument("--observation", type=Path)
    args = parser.parse_args()
    if os.environ.get("ROS_DOMAIN_ID") != "181" or os.environ.get("ROS_LOCALHOST_ONLY") != "1":
        parser.error("requires local DEV domain 181")
    if not args.prefix.resolve().is_relative_to(Path("/srv/vision-data/staging")):
        parser.error("requires a private DEV prefix on NVMe")
    manifest, saved = archive_data(args.archive)
    if args.operation == "prepare":
        if args.servo_template is None:
            parser.error("--servo-template required")
        prepare(args, manifest)
    else:
        if args.observation is None:
            parser.error("--observation required")
        apply(args, saved)


if __name__ == "__main__":
    main()
