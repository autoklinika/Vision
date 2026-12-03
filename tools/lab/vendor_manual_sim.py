"""End-to-end simulation acceptance: actual WebGUI/Core/socket/HTTP -> vendor Servo.
Run in a dedicated localhost ROS domain with only the AgileX mock demo.
Never starts the physical driver or uses CAN. The working directory must be disposable.
"""
import os,subprocess,time,signal,json,socket,sys,tempfile,threading,secrets
from pathlib import Path
if sys.flags.optimize or os.environ.get("ROS_DOMAIN_ID")!="229" or os.environ.get("ROS_LOCALHOST_ONLY")!="1":
    raise SystemExit("Require localhost simulation domain 229 and enabled assertions")
def deny_can(event,args):
    if event=="socket.__new__" and len(args)>1 and args[1]==getattr(socket,"AF_CAN",-999):
        raise RuntimeError("Physical CAN forbidden")
sys.addaudithook(deny_can)
import yaml,rclpy
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import QoSProfile,DurabilityPolicy
from rclpy.action import ActionClient
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from geometry_msgs.msg import TwistStamped
from trajectory_msgs.msg import JointTrajectory,JointTrajectoryPoint
from controller_manager_msgs.srv import ListControllers,ListHardwareComponents
from control_msgs.action import FollowJointTrajectory
from moveit_msgs.srv import ServoCommandType
from moveit_msgs.msg import ServoStatus
from moveit_configs_utils import MoveItConfigsBuilder
from builtin_interfaces.msg import Duration

from moveit_msgs.srv import GetPlanningScene, ApplyPlanningScene
from vision_station.host import CoreHost
from vision_station.server import CoreServer
from vision_station.client import RemoteStationOwner
from vision_api.identity import IdentityStore, provision_account
from vision_api.station import StationApplication
from waitress import create_server

ROOT=Path(__file__).resolve().parents[2]
assert (ROOT/"webgui/dist/index.html").is_file(), "Build the station WebGUI first"
assert Path.cwd() != ROOT and not (Path.cwd()/".git").exists()
ctx=Context();rclpy.init(args=[],context=ctx,domain_id=229)
node=rclpy.create_node("vision_vendor_manual_sim_test",context=ctx,start_parameter_services=False)
ex=SingleThreadedExecutor(context=ctx);ex.add_node(node)
latest=None;model=None;statuses={};traj_count=0;children=[];logs=[]
http=None;core=None;core_thread=None;http_thread=None;private=None;browser=None;published=[]
def state(msg):
    global latest
    latest=msg
def desc(msg):
    global model
    model=msg.data
def status(msg):
    statuses[str(msg.code)]=statuses.get(str(msg.code),0)+1
def traj(msg):
    global traj_count
    traj_count+=1
def spin(seconds):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        ex.spin_once(timeout_sec=min(.02,max(0.,end-time.monotonic())))
        if any(p.poll() is not None for p in children):
            raise RuntimeError("A simulator process exited")
def wait_for(predicate,seconds):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate():return True
        spin(.05)
    return bool(predicate())
def call(cli,req,timeout=3.):
    f=cli.call_async(req);ex.spin_until_future_complete(f,timeout_sec=timeout)
    if not f.done():raise RuntimeError("ROS service timeout")
    return f.result()
def spawn(argv,name):
    f=Path(name).open("w");logs.append(f)
    p=subprocess.Popen(argv,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
    children.append(p);return p
def pose():
    assert latest is not None
    d=dict(zip(latest.name,latest.position))
    return [d[f"joint{i}"] for i in range(1,8)]
tx_before=int(Path("/sys/class/net/can0/statistics/tx_packets").read_text())
result={"status":"FAIL","physicalExecutionAllowed":False,"canTxBefore":tx_before}
try:
    spin(1.0)
    assert all(n=="vision_vendor_manual_sim_test" for n,_ in node.get_node_names_and_namespaces()),"test domain not empty"
    # Launch only the existing AgileX mock demo, never start_single_agx_arm.
    node.create_subscription(JointState,"/control/joint_states",state,1)
    node.create_subscription(String,"/robot_description",desc,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
    client=node.create_client(ListControllers,"/controller_manager/list_controllers")
    hw=node.create_client(ListHardwareComponents,"/controller_manager/list_hardware_components")
    spawn(["ros2","launch","agx_arm_moveit","demo.launch.py","arm_type:=nero","effector_type:=none","follow:=false","use_rviz:=false","db:=false"],"stock-demo.log")
    assert wait_for(lambda:client.service_is_ready() and hw.service_is_ready() and latest is not None and model,20)
    hardware=call(hw,ListHardwareComponents.Request()).component
    assert hardware and all(x.plugin_name=="mock_components/GenericSystem" and x.state.label=="active" for x in hardware)
    assert "mock_components/GenericSystem" in model
    assert wait_for(lambda:any(x.name=="arm_controller" and x.state=="active" for x in call(client,ListControllers.Request()).controller),10)
    print("VENDOR MOCK ACTIVE",flush=True)
    # Choose a non-singular, synthetic starting pose in the mock only, using
    # the standard JTC action. No change to vendor files or real arm.
    ac=ActionClient(node,FollowJointTrajectory,"/arm_controller/follow_joint_trajectory")
    assert ac.wait_for_server(timeout_sec=5)
    goal=FollowJointTrajectory.Goal()
    goal.trajectory.joint_names=[f"joint{i}" for i in range(1,8)]
    point=JointTrajectoryPoint(positions=[.2,.6,.1,1.,.1,-.3,.2],time_from_start=Duration(sec=3))
    goal.trajectory.points=[point]
    f=ac.send_goal_async(goal);ex.spin_until_future_complete(f,timeout_sec=3)
    assert f.done() and f.result().accepted
    f=f.result().get_result_async();ex.spin_until_future_complete(f,timeout_sec=8)
    assert f.done() and f.result().result.error_code==0
    spin(.4);start_pose=pose()
    print("MOCK START POSE READY",flush=True)
    # Same official NERO model, standard Servo interface, standard JTC.
    cfg=(MoveItConfigsBuilder("agx_arm",package_name="agx_arm_moveit")
      .robot_description(file_path="config/agx_arm.urdf.xacro",mappings={"arm_type":"nero","effector_type":"none","revo2_type":"left","tcp_offset_xyz":"0 0 0","tcp_offset_rpy":"0 0 0"})
      .robot_description_semantic(file_path="config/agx_arm.srdf.xacro",mappings={"arm_type":"nero","effector_type":"none","revo2_type":"left"})
      .robot_description_kinematics(file_path="config/kinematics.yaml")
      .joint_limits(file_path="config/joint_limits.yaml").to_moveit_configs())
    params={**cfg.robot_description,**cfg.robot_description_semantic,**cfg.robot_description_kinematics,**cfg.joint_limits}
    params["moveit_servo"]={"move_group_name":"arm","command_in_type":"speed_units",
      "publish_period":.02,"incoming_command_timeout":.15,
      "joint_topic":"/control/joint_states","command_out_topic":"/arm_controller/joint_trajectory",
      "cartesian_command_in_topic":"/servo_node/delta_twist_cmds","status_topic":"/servo_node/status",
      "command_out_type":"trajectory_msgs/JointTrajectory","publish_joint_positions":True,
      "publish_joint_velocities":True,"publish_joint_accelerations":False,"use_smoothing":False,
      "check_collisions":True,"check_octomap_collisions":False,"is_primary_planning_scene_monitor":False,
      "monitored_planning_scene_topic":"/monitored_planning_scene",
      "apply_twist_commands_about_ee_frame":True}
    Path("stock-servo.yaml").write_text(yaml.safe_dump({"servo_node":{"ros__parameters":params}}))
    node.create_subscription(ServoStatus,"/servo_node/status",status,10)
    node.create_subscription(JointTrajectory,"/arm_controller/joint_trajectory",traj,10)
    pub=node.create_publisher(TwistStamped,"/servo_node/delta_twist_cmds",1)
    servo_prefix=Path(os.environ["STOCK_SERVO_PREFIX"])
    spawn([str(servo_prefix/"lib/moveit_servo/servo_node"),"--ros-args","-r","__node:=servo_node","--params-file",str(Path("stock-servo.yaml").resolve())],"stock-servo.log")
    mode=node.create_client(ServoCommandType,"/servo_node/switch_command_type")
    assert wait_for(lambda:mode.service_is_ready() and pub.get_subscription_count()>0,15),"Servo not ready"
    assert call(mode,ServoCommandType.Request(command_type=ServoCommandType.Request.TWIST)).success
    # Use the standard scene services to initialize the secondary monitor.
    get_scene=node.create_client(GetPlanningScene,"/get_planning_scene")
    apply_scene=node.create_client(ApplyPlanningScene,"/apply_planning_scene")
    assert wait_for(lambda:get_scene.service_is_ready() and apply_scene.service_is_ready(),10)
    req=GetPlanningScene.Request();req.components.components=1023
    scene=call(get_scene,req).scene
    assert call(apply_scene,ApplyPlanningScene.Request(scene=scene)).success
    spin(1.)
    print("STOCK SERVO TWIST MODE",flush=True)
    # The only fixture adapter publishes the already validated SI vector
    # to the existing Servo topic. Keep the original browser timestamp.
    def publish(values,sent_at):
        m=TwistStamped()
        m.header.stamp.sec=sent_at//1000
        m.header.stamp.nanosec=(sent_at%1000)*1000000
        m.header.frame_id="base_link"
        m.twist.linear.x,m.twist.linear.y,m.twist.linear.z=values[:3]
        m.twist.angular.x,m.twist.angular.y,m.twist.angular.z=values[3:]
        pub.publish(m)
        published.append((sent_at,values))
    private=tempfile.TemporaryDirectory(prefix="vm-",dir=os.environ["VISION_SIM_TMP"])
    root=Path(private.name)
    accounts=root/"accounts.json"
    password=secrets.token_urlsafe(32)
    provision_account(accounts,"simoperator",password,role="operator")
    core=CoreServer(root/"ipc/core.sock",host_factory=lambda:CoreHost(
        root/"library",diagnostics=lambda:(),simulation_twist=publish))
    core_thread=threading.Thread(target=core.serve_forever,daemon=True);core_thread.start()
    owner=RemoteStationOwner(root/"ipc/core.sock")
    # Bind an unused local port using a short-lived listener probe.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    app=StationApplication(identity=IdentityStore(accounts),owner=owner,dist_root=ROOT/"webgui/dist",
        origins=[f"http://127.0.0.1:{port}"],simulation_servo=True)
    http=create_server(app,host="127.0.0.1",port=port,threads=4)
    http_thread=threading.Thread(target=http.run,daemon=True);http_thread.start()
    marker=root/"phases.jsonl"
    auth=root/"browser.json"
    auth.write_text(json.dumps({"url":f"http://127.0.0.1:{port}","password":password,"marker":str(marker)}))
    auth.chmod(0o600)
    # Node runs the real browser against the real HTTP and Core composition.
    script=ROOT/"webgui/scripts/vendor-manual-simulation.mjs"
    f=Path("browser-test.log").open("w");logs.append(f)
    browser=subprocess.Popen(["node",str(script),str(auth)],cwd=ROOT/"webgui",
        stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
    snapshots={};deadline=time.monotonic()+70
    while browser.poll() is None and time.monotonic()<deadline:
        spin(.04)
        if marker.exists():
            for line in marker.read_text().splitlines():
                phase=json.loads(line)
                if phase["name"] not in snapshots:
                    snapshots[phase["name"]]=(pose(),len(published),traj_count)
    assert browser.poll()==0, "Browser failed or timed out; see browser-test.log"
    if marker.exists():
        for line in marker.read_text().splitlines():
            phase=json.loads(line)
            if phase["name"] not in snapshots:
                snapshots[phase["name"]]=(pose(),len(published),traj_count)
    def delta(a,b):
        return max(abs(x-y) for x,y in zip(snapshots[a][0],snapshots[b][0]))
    def inputs(a,b):
        return [v for _,v in published[snapshots[a][1]:snapshots[b][1]]]
    release_motion=delta("release_start","release_settled")
    release_drift=delta("release_settled","release_end")
    loss_motion=delta("loss_start","loss_settled")
    loss_drift=delta("loss_settled","loss_end")
    release_inputs=inputs("release_start","release_end")
    loss_inputs=inputs("loss_start","loss_end")
    result.update({"releaseMotionRad":release_motion,"releaseDriftRad":release_drift,
        "lossMotionRad":loss_motion,"lossDriftRad":loss_drift,"releaseInputs":len(release_inputs),
        "releaseZeros":sum(not any(v) for v in release_inputs),"lossInputs":len(loss_inputs),
        "lossZeros":sum(not any(v) for v in loss_inputs),"trajectoryMessages":traj_count,
        "servoStatusCounts":statuses,"controller":"stock JointTrajectoryController","mockHardware":"GenericSystem"})
    assert len(release_inputs)>=3 and result["releaseZeros"]>=1, "key release not forwarded"
    assert len(loss_inputs)>=3 and result["lossZeros"]==0, "loss test did not isolate Servo timeout"
    assert release_motion>1e-5 and loss_motion>1e-5, "no observed mock movement"
    assert release_drift<.001 and loss_drift<.001, "mock did not settle"
    result["status"]="PASS"
except BaseException as e:
    result["error"]=str(e) or type(e).__name__
    print("SIMULATION_BLOCKED",repr(e),flush=True)
finally:
    if browser is not None and browser.poll() is None:
        os.killpg(browser.pid,signal.SIGTERM)
        try: browser.wait(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(browser.pid,signal.SIGKILL);browser.wait()
    if http is not None:
        http.close()
        http.task_dispatcher.shutdown()
    if core is not None:
        core.shutdown();core_thread.join();core.server_close()
    if private is not None:private.cleanup()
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
    result["canTxAfter"]=int(Path("/sys/class/net/can0/statistics/tx_packets").read_text())
    assert result["canTxBefore"]==result["canTxAfter"]
    Path("vendor-manual-result.json").write_text(json.dumps(result,indent=2)+"\n")
    print("RESULT",json.dumps(result),flush=True)
if result["status"]!="PASS":sys.exit(1)
