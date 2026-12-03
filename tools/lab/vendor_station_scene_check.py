"""Private archive scene acceptance with stock MoveIt, no actuator or controller."""
import hashlib
import json
import math
import os
import signal
import socket
import subprocess
import sys
import time
from copy import deepcopy
from pathlib import Path

if sys.flags.optimize or os.environ.get("ROS_DOMAIN_ID")!="230" or os.environ.get("ROS_LOCALHOST_ONLY")!="1":
    raise SystemExit("Require localhost-only lab domain 230 and enabled assertions")
def deny_can(event,args):
    if event=="socket.__new__" and len(args)>1 and args[1]==getattr(socket,"AF_CAN",-999):
        raise RuntimeError("Physical CAN forbidden")
sys.addaudithook(deny_can)

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import Pose, TwistStamped
from moveit_configs_utils import MoveItConfigsBuilder
from moveit_msgs.msg import PlanningScene, CollisionObject, AttachedCollisionObject, ServoStatus
from moveit_msgs.srv import ApplyPlanningScene, GetPlanningScene, GetStateValidity, GetPositionFK, ServoCommandType
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import JointState
from shape_msgs.msg import SolidPrimitive

archive=Path(os.environ["VISION_SIM_STATION_ARCHIVE"])
manifest=json.loads((archive/"manifest.json").read_text())
assert manifest["physicalExecutionAllowed"] is False
for name in ("source.urdf","model.urdf","model.srdf","scene.cdr","historical-pose.json"):
    assert hashlib.sha256((archive/name).read_bytes()).hexdigest()==manifest["sha256"][name],name
for uri,digest in manifest["collisionMeshSha256"].items():
    assert uri.startswith("package://")
    package,rel=uri[len("package://"):].split("/",1)
    assert hashlib.sha256((Path(get_package_share_directory(package))/rel).read_bytes()).hexdigest()==digest,uri

cfg=(MoveItConfigsBuilder("agx_arm",package_name="agx_arm_moveit")
    .robot_description(file_path="config/agx_arm.urdf.xacro",mappings={"arm_type":"nero","effector_type":"none",
        "revo2_type":"left","tcp_offset_xyz":"0 0 0","tcp_offset_rpy":"0 0 0"})
    .robot_description_semantic(file_path="config/agx_arm.srdf.xacro",mappings={"arm_type":"nero","effector_type":"none","revo2_type":"left"})
    .robot_description_kinematics(file_path="config/kinematics.yaml")
    .joint_limits(file_path="config/joint_limits.yaml").to_moveit_configs())
params=cfg.to_dict()
params["robot_description"]=(archive/"model.urdf").read_text()
params["robot_description_semantic"]=(archive/"model.srdf").read_text()
params.update({"publish_robot_description_semantic":True,"allow_trajectory_execution":False,
    "publish_planning_scene":True,"publish_geometry_updates":True,"publish_state_updates":True,
    "publish_transforms_updates":True,"monitor_dynamics":False})
# No RGB-D subscriber or OctoMap input is synthesized.
params.pop("sensors",None)
Path("move-group.yaml").write_text(yaml.safe_dump({"move_group":{"ros__parameters":params}}))
Path("rsp.yaml").write_text(yaml.safe_dump({"robot_state_publisher":{"ros__parameters":{"robot_description":params["robot_description"]}}}))

names=[f"joint{i}" for i in range(1,8)]
q=[.2,.6,.1,1.,.1,-.3,.2]
# Optional physical-pose review uses only the existing read-only observation.
# No live-domain subscription, physical driver, trajectory controller or Servo
# is started in this mode. It is not a commissioning authorization.
observed=None
observation_path=os.environ.get("VISION_SIM_OBSERVATION")
if observation_path:
    deadline=time.monotonic()+3.0
    while True:
        observation=json.loads(Path(observation_path).read_text())
        now=time.time()
        assert observation["schema"]=="vision.nero-observation.v1" and observation["graph"]=="ACTIVE"
        stamps=(observation["capturedAt"],observation["joints"]["stamp"],observation["motors"]["stamp"],observation["parameters"]["stamp"])
        if all(0<=now-float(t)<1.0 for t in stamps):
            break
        assert time.monotonic()<deadline,"Observation is stale"
        time.sleep(.1)
    joints=observation["joints"]["rows"]
    motors=observation["motors"]["rows"]
    assert [j["joint"] for j in joints]==names and [m["joint"] for m in motors]==names
    assert all(m["enabled"] is False for m in motors),"Drives not confirmed OFF"
    assert observation["parameters"]["values"]["control_enabled"] is False,"Gate not confirmed closed"
    assert all(math.isfinite(float(j["positionRad"])) and abs(float(j["velocityRadS"]))<1e-6 for j in joints),"Arm not stationary"
    observed=[float(j["positionRad"]) for j in joints]
    q=observed.copy()
ctx=Context();rclpy.init(args=[],context=ctx,domain_id=230)
node=rclpy.create_node("vision_archive_collision_lab",context=ctx,start_parameter_services=False)
ex=SingleThreadedExecutor(context=ctx);ex.add_node(node)
joint_pub=node.create_publisher(JointState,"/joint_states",10)
def joint_state():
    msg=JointState()
    msg.header.stamp=node.get_clock().now().to_msg()
    msg.name=names;msg.position=q;msg.velocity=[0.]*7
    joint_pub.publish(msg)
node.create_timer(.025,joint_state)
children=[];logs=[];statuses={}
def spin(seconds):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        ex.spin_once(timeout_sec=min(.02,max(0.,end-time.monotonic())))
        if any(p.poll() is not None for p in children):
            raise RuntimeError("Planning-only lab process exited")
def wait_for(predicate,seconds):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if predicate():return True
        spin(.05)
    return bool(predicate())
def call(cli,req,timeout=6.):
    f=cli.call_async(req);ex.spin_until_future_complete(f,timeout_sec=timeout)
    if not f.done():raise RuntimeError("Planning service timeout: "+cli.srv_name)
    return f.result()
def spawn(argv,name):
    f=Path(name).open("w");logs.append(f)
    p=subprocess.Popen(argv,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
    children.append(p)
def stat(msg):
    statuses[str(msg.code)]=statuses.get(str(msg.code),0)+1
tx=Path("/sys/class/net/can0/statistics/tx_packets")
result={"status":"FAIL","physicalExecutionAllowed":False,"physicalAcceptance":"BLOCKED",
    "canTxBefore":int(tx.read_text()),"verifiedVendorMeshes":len(manifest["collisionMeshSha256"])}
try:
    spin(1.)
    assert all(n=="vision_archive_collision_lab" for n,_ in node.get_node_names_and_namespaces()),"Lab domain occupied"
    spawn(["ros2","run","robot_state_publisher","robot_state_publisher","--ros-args","--params-file",str(Path("rsp.yaml").resolve())],"rsp.log")
    spawn(["ros2","run","moveit_ros_move_group","move_group","--ros-args","--params-file",str(Path("move-group.yaml").resolve())],"move-group.log")
    get=node.create_client(GetPlanningScene,"/get_planning_scene")
    apply=node.create_client(ApplyPlanningScene,"/apply_planning_scene")
    valid=node.create_client(GetStateValidity,"/check_state_validity")
    fk=node.create_client(GetPositionFK,"/compute_fk")
    assert wait_for(lambda:all(x.service_is_ready() for x in (get,apply,valid,fk)),25),"Stock planning services unavailable"
    req=GetPlanningScene.Request();req.components.components=1023
    def read_scene():return call(get,req).scene
    def apply_diff(scene):
        assert call(apply,ApplyPlanningScene.Request(scene=scene)).success
    def validity(joints):
        request=GetStateValidity.Request()
        request.group_name="arm";request.robot_state.is_diff=True
        request.robot_state.joint_state.name=names;request.robot_state.joint_state.position=list(joints)
        ans=call(valid,request)
        return {"valid":bool(ans.valid),"contacts":[[c.contact_body_1,c.contact_body_2] for c in ans.contacts[:12]]}
    def clear_geometry():
        old=read_scene()
        change=PlanningScene();change.is_diff=True;change.robot_state.is_diff=True
        change.robot_state.attached_collision_objects=[AttachedCollisionObject(link_name=a.link_name,
            object=CollisionObject(id=a.object.id,operation=CollisionObject.REMOVE))
            for a in old.robot_state.attached_collision_objects]
        apply_diff(change)
        old=read_scene()
        change=PlanningScene();change.is_diff=True;change.robot_state.is_diff=True
        change.world.collision_objects=[CollisionObject(id=o.id,operation=CollisionObject.REMOVE) for o in old.world.collision_objects]
        apply_diff(change)
        clean=read_scene()
        assert not clean.world.collision_objects and not clean.robot_state.attached_collision_objects
    def load(saved):
        clear_geometry()
        change=PlanningScene();change.is_diff=True;change.robot_state.is_diff=True
        change.world.collision_objects=deepcopy(list(saved.world.collision_objects))
        change.robot_state.attached_collision_objects=deepcopy(list(saved.robot_state.attached_collision_objects))
        for o in change.world.collision_objects:o.operation=CollisionObject.ADD
        for a in change.robot_state.attached_collision_objects:a.object.operation=CollisionObject.ADD
        apply_diff(change)
        seen=read_scene()
        def signature(o):return (o.id,tuple((p.type,tuple(p.dimensions)) for p in o.primitives),
            tuple((len(m.vertices),len(m.triangles)) for m in o.meshes))
        assert {signature(o) for o in seen.world.collision_objects}=={signature(o) for o in saved.world.collision_objects}
        assert {(signature(a.object),a.link_name,frozenset(a.touch_links)) for a in seen.robot_state.attached_collision_objects}=={
            (signature(a.object),a.link_name,frozenset(a.touch_links)) for a in saved.robot_state.attached_collision_objects}
        return {"worldObjects":len(seen.world.collision_objects),"attachedObjects":len(seen.robot_state.attached_collision_objects),
            "octomapBytes":len(seen.world.octomap.octomap.data)}
    spin(1.)
    original_q=q.copy()
    historical=manifest["historicalPose"]["positionsRad"]
    park=yaml.safe_load(Path(os.environ["VISION_SIM_PARK_PROFILE"]).read_text())["joint_positions_rad"]
    poses={"observed":observed} if observed is not None else {"synthetic":original_q,"historical":historical,"park":[float(park[n]) for n in names]}
    if observed is not None:
        result["mode"]="read_only_physical_pose_review"
        result["sourceObservationAgeMsAtCapture"]=round((now-observation["joints"]["stamp"])*1000,1)
        result["observedDrivesOff"]=True
        result["observedGateClosed"]=True
        fkr=GetPositionFK.Request();fkr.header.frame_id="base_link";fkr.fk_link_names=["tcp_link"]
        fkr.robot_state.is_diff=True;fkr.robot_state.joint_state.name=names;fkr.robot_state.joint_state.position=observed
        fka=call(fk,fkr)
        assert fka.error_code.val==1 and len(fka.pose_stamped)==1,"Observed pose FK unavailable"
        result["observedFkValid"]=True
    result["bareModel"]={k:validity(v) for k,v in poses.items()}
    recent=deserialize_message((archive/"scene.cdr").read_bytes(),PlanningScene)
    older=deserialize_message(Path(os.environ["VISION_SIM_ECU_ARCHIVE"]).read_bytes(),PlanningScene)
    result["candidates"]={}
    for name,saved in (("archived_ecu",older),("recent_table_tool",recent)):
        summary=load(saved)
        summary["states"]={k:validity(v) for k,v in poses.items()}
        result["candidates"][name]=summary
        print("ARCHIVED_SCENE_VALIDITY",name,json.dumps(summary),flush=True)
    if observed is None:
        # Choose a known archived collision state rather than move a robot.
        # This is fixed simulated feedback, not a trajectory or actuator command.
        states=result["candidates"]["recent_table_tool"]["states"]
        candidates=[k for k,v in states.items() if not v["valid"] and v["contacts"]]
        if candidates:
            selected=candidates[0];q=list(poses[selected]);spin(.6)
            result["negativeControlSource"]="archived_table_tool_contact"
        else:
            selected="synthetic";q=original_q.copy();spin(.4)
            fkr=GetPositionFK.Request();fkr.header.frame_id="world";fkr.fk_link_names=["link7"]
            fkr.robot_state.is_diff=True;fkr.robot_state.joint_state.name=names;fkr.robot_state.joint_state.position=q
            fka=call(fk,fkr)
            assert fka.error_code.val==1 and len(fka.pose_stamped)==1
            obstacle=CollisionObject(id="vision_lab_collision_negative_control",operation=CollisionObject.ADD)
            obstacle.header.frame_id="world";obstacle.pose.position=fka.pose_stamped[0].pose.position
            obstacle.pose.orientation.w=1.
            obstacle.primitives=[SolidPrimitive(type=SolidPrimitive.BOX,dimensions=[.12,.12,.12])]
            obstacle.primitive_poses=[Pose()];obstacle.primitive_poses[0].orientation.w=1.
            change=PlanningScene();change.is_diff=True;change.robot_state.is_diff=True
            change.world.collision_objects=[obstacle];apply_diff(change)
            result["negativeControlSource"]="synthetic_obstacle_on_archived_scene"
        result["negativeControl"]=validity(q)
        assert not result["negativeControl"]["valid"] and result["negativeControl"]["contacts"]
        result["negativeControlPose"]=selected
        # Servo has NO execution consumer. It runs its standard collision monitor
        # against the same archived model and MoveGroup scene.
        servo_params={key:params[key] for key in ("robot_description","robot_description_semantic",
            "robot_description_kinematics","robot_description_planning") if key in params}
        servo_params["moveit_servo"]={"move_group_name":"arm","command_in_type":"speed_units",
            "publish_period":.02,"incoming_command_timeout":.15,"joint_topic":"/joint_states",
            "command_out_topic":"/lab/unconnected_trajectory","cartesian_command_in_topic":"/servo_node/delta_twist_cmds",
            "status_topic":"/servo_node/status","command_out_type":"trajectory_msgs/JointTrajectory",
            "publish_joint_positions":True,"publish_joint_velocities":True,"publish_joint_accelerations":False,
            "use_smoothing":False,"check_collisions":True,"check_octomap_collisions":True,
            "is_primary_planning_scene_monitor":False,"monitored_planning_scene_topic":"/monitored_planning_scene",
            "apply_twist_commands_about_ee_frame":True}
        Path("servo.yaml").write_text(yaml.safe_dump({"servo_node":{"ros__parameters":servo_params}}))
        node.create_subscription(ServoStatus,"/servo_node/status",stat,10)
        twist=node.create_publisher(TwistStamped,"/servo_node/delta_twist_cmds",1)
        prefix=Path(os.environ["STOCK_SERVO_PREFIX"])
        spawn([str(prefix/"lib/moveit_servo/servo_node"),"--ros-args","-r","__node:=servo_node",
            "--params-file",str(Path("servo.yaml").resolve())],"servo.log")
        mode=node.create_client(ServoCommandType,"/servo_node/switch_command_type")
        assert wait_for(lambda:mode.service_is_ready() and twist.get_subscription_count()>0,20)
        assert call(mode,ServoCommandType.Request(command_type=ServoCommandType.Request.TWIST)).success
        apply_diff(read_scene())
        spin(1.)
        deadline=time.monotonic()+3.
        while time.monotonic()<deadline:
            msg=TwistStamped();msg.header.frame_id="base_link";msg.header.stamp=node.get_clock().now().to_msg()
            msg.twist.linear.z=.005
            twist.publish(msg);spin(.05)
        result["servoStatusCounts"]=statuses
        result["servoCollisionHaltStatuses"]=statuses.get("5",0)
        print("SERVO_COLLISION_STATUS",json.dumps(statuses),flush=True)
        assert result["servoCollisionHaltStatuses"]>0,"No HALT_FOR_COLLISION observed"
    result["status"]="PASS"
except BaseException as e:
    result["error"]=str(e) or type(e).__name__
    print("SCENE_TEST_BLOCKED",repr(e),flush=True)
finally:
    for p in reversed(children):
        if p.poll() is None:os.killpg(p.pid,signal.SIGINT)
    for p in reversed(children):
        try:p.wait(timeout=7)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGTERM)
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
    for f in logs:f.close()
    ex.shutdown();node.destroy_node();rclpy.shutdown(context=ctx)
    result["canTxAfter"]=int(tx.read_text())
    if result["canTxAfter"]!=result["canTxBefore"]:
        result["status"]="FAIL";result["error"]="Physical CAN counter changed"
    Path("station-scene-result.json").write_text(json.dumps(result,indent=2)+"\n")
    print("RESULT",json.dumps(result),flush=True)
if result["status"]!="PASS":sys.exit(1)
