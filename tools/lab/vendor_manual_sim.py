"""End-to-end simulation acceptance: actual WebGUI/Core/socket/HTTP -> vendor Servo.
Run in a dedicated localhost ROS domain with the AgileX mock demo and VirtualBus.
Never starts a physical CAN connection. The working directory must be disposable.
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
from std_srvs.srv import SetBool, Empty
from diagnostic_msgs.msg import DiagnosticArray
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
feedback=None;motors=None;gate_ack=None;drive_calls=[]
http=None;core=None;core_thread=None;http_thread=None;private=None;browser=None;published=[]
def state(msg):
    global latest
    latest=msg
def real_feedback(msg):
    global feedback
    feedback=(time.monotonic(),msg)
def motor_feedback(msg):
    global motors
    # Use named vendor diagnostics, not the SDK command return or synthetic UI data.
    by_name={row.name:row for row in msg.status}
    values=[]
    for i in range(1,8):
        row=by_name.get(f"joint{i}")
        value=None if row is None or row.level not in (0, b"\x00") else dict((x.key,x.value) for x in row.values).get("enabled")
        values.append(True if value=="true" else False if value=="false" else None)
    if motors is None:
        print("FIRST VENDOR DIAGNOSTICS",[(r.name,r.hardware_id,r.level,r.message,dict((x.key,x.value) for x in r.values).get("enabled")) for r in msg.status],flush=True)
    motors=(time.monotonic(),values)
def drive_read():
    sample=motors
    enabled=sample[1].copy() if sample is not None and time.monotonic()-sample[0]<=.5 else [None]*7
    return {"enabled":enabled,"gateAcknowledged":gate_ack}
def feedback_pose():
    sample=feedback
    if sample is None or time.monotonic()-sample[0]>.5:
        raise RuntimeError("Vendor joint feedback unavailable")
    msg=sample[1]
    d=dict(zip(msg.name,msg.position))
    return [d[f"joint{i}"] for i in range(1,8)]
def diff(a,b):
    return max(abs(x-y) for x,y in zip(a,b))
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
    # Vendor ROS driver and SDK run in a separate process with process-local
    # VirtualBus and an AF_CAN-denying audit hook. No physical driver launch.
    node.create_subscription(JointState,"/feedback/joint_states",real_feedback,1)
    node.create_subscription(DiagnosticArray,"/feedback/motor_status",motor_feedback,10)
    driver=spawn([sys.executable,"-B",str(ROOT/"tools/lab/vendor_virtual_agilex.py")],"virtual-driver.log")
    enable_service=node.create_client(SetBool,"/enable_agx_arm")
    gate_service=node.create_client(SetBool,"/control_enable")
    stop_service=node.create_client(Empty,"/emergency_stop")
    assert wait_for(lambda:feedback is not None and drive_read()["enabled"]==[False]*7
                    and enable_service.service_is_ready() and gate_service.service_is_ready()
                    and stop_service.service_is_ready(),12),"Vendor virtual feedback unavailable"
    assert call(gate_service,SetBool.Request(data=False)).success
    gate_ack=False
    result["startupDriveFeedback"]=drive_read()
    print("VENDOR VIRTUAL FEEDBACK; ALL DRIVES DISABLED",flush=True)
    # Use the vendor mock demo's standard follow path.
    node.create_subscription(JointState,"/control/joint_states",state,1)
    node.create_subscription(String,"/robot_description",desc,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
    client=node.create_client(ListControllers,"/controller_manager/list_controllers")
    hw=node.create_client(ListHardwareComponents,"/controller_manager/list_hardware_components")
    spawn(["ros2","launch","agx_arm_moveit","demo.launch.py","arm_type:=nero","effector_type:=none","follow:=true","use_rviz:=false","db:=false"],"stock-demo.log")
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
    point=JointTrajectoryPoint(positions=feedback_pose(),time_from_start=Duration(sec=3))
    goal.trajectory.points=[point]
    f=ac.send_goal_async(goal);ex.spin_until_future_complete(f,timeout_sec=3)
    assert f.done() and f.result().accepted
    f=f.result().get_result_async();ex.spin_until_future_complete(f,timeout_sec=8)
    assert f.done() and f.result().result.error_code==0
    spin(.4);start_pose=feedback_pose()
    assert diff(pose(),start_pose)<1e-5 and drive_read()["enabled"]==[False]*7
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
      "joint_topic":"/feedback/joint_states","command_out_topic":"/arm_controller/joint_trajectory",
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
    # Core's existing request workers call manufacturer services; the existing
    # fixture executor receives ROS responses and diagnostic samples.
    def service(cli,req,timeout=4.):
        if not cli.service_is_ready():
            raise RuntimeError("Vendor service unavailable")
        future=cli.call_async(req)
        done=threading.Event()
        future.add_done_callback(lambda _:done.set())
        if not done.wait(timeout):
            raise RuntimeError("Vendor service outcome unknown; no retry")
        return future.result()
    def set_gate(value):
        global gate_ack
        gate_ack=None
        response=service(gate_service,SetBool.Request(data=value))
        if not response.success:
            raise RuntimeError("Vendor rejected gate request")
        gate_ack=value
    def wait_drives(value):
        deadline=time.monotonic()+1.5
        while time.monotonic()<deadline:
            if drive_read()["enabled"]==[value]*7:
                return
            time.sleep(.025)
        raise RuntimeError("Seven drive states not confirmed by vendor feedback")
    def drive_command(action):
        if action is None:
            return drive_read()
        if action=="ENABLE":
            if drive_read()!={"enabled":[False]*7,"gateAcknowledged":False}:
                raise RuntimeError("Enable requires confirmed disabled drives and closed gate")
            if diff(feedback_pose(),pose())>=.001 or not statuses.get("0",0):
                raise RuntimeError("Vendor JTC and joint feedback not synchronized")
            response=service(enable_service,SetBool.Request(data=True))
            if not response.success:
                raise RuntimeError("Vendor enable failed")
            wait_drives(True)
            set_gate(True)
        elif action=="HOLD":
            set_gate(False)
            service(stop_service,Empty.Request())
            # Empty has no result. Only gate acknowledgement and later
            # observed feedback are reported; no claimed HOLD confirmation.
        elif action=="DISABLE":
            set_gate(False)
            response=service(enable_service,SetBool.Request(data=False))
            if not response.success:
                raise RuntimeError("Vendor disable failed")
            wait_drives(False)
        else:
            raise ValueError("Unknown action")
        value=drive_read()
        drive_calls.append({"action":action,"feedback":value})
        return value
    if os.environ.get("VISION_SIM_ACCEPTANCE")=="1":
        # Independently test the vendor services at the initial, aligned
        # simulated joint pose. No WebGUI focus or RELEASE aids this test.
        assert drive_read()=={"enabled":[False]*7,"gateAcknowledged":False}
        assert diff(feedback_pose(),pose())<.001,"Initial JTC/feedback mismatch"
        assert call(enable_service,SetBool.Request(data=True),timeout=10.).success
        assert wait_for(lambda:drive_read()["enabled"]==[True]*7,4)
        # Isolate HOLD at the downstream manufacturer interface: standard
        # JTC action in GenericSystem, with the original driver on VirtualBus.
        # Servo has not received a Twist; no browser release or Servo timeout
        # can explain the result. The virtual action keeps running after HOLD.
        assert call(gate_service,SetBool.Request(data=True)).success
        gate_ack=True
        before=feedback_pose()
        target=before.copy();target[1]+=.02
        motion=FollowJointTrajectory.Goal()
        motion.trajectory.joint_names=[f"joint{i}" for i in range(1,8)]
        motion.trajectory.points=[JointTrajectoryPoint(positions=target,time_from_start=Duration(sec=2))]
        f=ac.send_goal_async(motion);ex.spin_until_future_complete(f,timeout_sec=3.)
        assert f.done() and f.result().accepted
        execution=f.result().get_result_async()
        deadline=time.monotonic()+1.5
        while time.monotonic()<deadline:
            recent=feedback_pose()
            spin(.06)
            requested=feedback_pose()
            if diff(before,requested)>1e-4 and diff(recent,requested)>1e-5:
                break
        assert diff(before,requested)>1e-4 and diff(recent,requested)>1e-5 and not execution.done(),"No motion before vendor HOLD"
        assert call(gate_service,SetBool.Request(data=False)).success
        gate_ack=False
        call(stop_service,Empty.Request())
        spin(.12)
        held=feedback_pose()
        mock_at_hold=pose()
        ex.spin_until_future_complete(execution,timeout_sec=5.)
        assert execution.done() and execution.result().result.error_code==0
        spin(.5)
        after=feedback_pose()
        assert diff(held,after)<.001 and diff(mock_at_hold,pose())>1e-4
        assert drive_read()=={"enabled":[True]*7,"gateAcknowledged":False}
        result["independentHold"]={"preRequestMotionRad":diff(before,requested),
            "recentMotionRad":diff(recent,requested),"afterRequestDisplacementRad":diff(requested,held),
            "mockControllerContinuedRad":diff(mock_at_hold,pose()),"postHoldDriftRad":diff(held,after),
            "drivesEnabled":drive_read()["enabled"],"gateAcknowledged":False,
            "source":"stock JTC action on GenericSystem; vendor VirtualBus",
            "explicitZeroSent":False}
        print("INDEPENDENT_VENDOR_HOLD",json.dumps(result["independentHold"]),flush=True)
        fault=Path("lab-feedback-loss")
        assert not fault.exists()
        def log_count(fragment):
            return Path("virtual-driver.log").read_text(errors="replace").count(fragment)
        def feedback_cycle(expect_power):
            lost0=log_count("Agx_arm feedback lost")
            recovered0=log_count("Agx_arm feedback recovered")
            reenable0=log_count("Re-enabling the arm after feedback recovery")
            fault.touch()
            try:
                assert wait_for(lambda:log_count("Agx_arm feedback lost")>lost0
                    and feedback is not None and time.monotonic()-feedback[0]>.5
                    and drive_read()["enabled"]==[None]*7,15),"No confirmed feedback loss"
            finally:
                fault.unlink(missing_ok=True)
            assert wait_for(lambda:log_count("Agx_arm feedback recovered")>recovered0,12),"No confirmed recovery"
            assert wait_for(lambda:drive_read()["enabled"]==[expect_power]*7,12),"Unexpected recovery drive state"
            spin(1.0)
            reenable=log_count("Re-enabling the arm after feedback recovery")-reenable0
            return {"expectedOn":expect_power,"enabled":drive_read()["enabled"],
                "vendorRecoveryReenableLogCount":reenable,"gateAcknowledged":gate_ack}
        after_enabled=feedback_cycle(True)
        assert after_enabled["vendorRecoveryReenableLogCount"]>=1,after_enabled
        assert call(enable_service,SetBool.Request(data=False),timeout=10.).success
        assert wait_for(lambda:drive_read()["enabled"]==[False]*7,4)
        after_disabled=feedback_cycle(False)
        assert after_disabled["vendorRecoveryReenableLogCount"]==0,after_disabled
        result["feedbackRecovery"]={"enabledBeforeLoss":after_enabled,"disabledBeforeLoss":after_disabled,
            "automaticReenableObserved":True,"physicalAcceptance":"BLOCKED"}
        print("FEEDBACK_RECOVERY_CONFIRMED",json.dumps(result["feedbackRecovery"]),flush=True)
    else:
        private=tempfile.TemporaryDirectory(prefix="vm-",dir=os.environ["VISION_SIM_TMP"])
        root=Path(private.name)
        accounts=root/"accounts.json"
        password=secrets.token_urlsafe(32)
        provision_account(accounts,"simoperator",password,role="operator")
        core=CoreServer(root/"ipc/core.sock",host_factory=lambda:CoreHost(
            root/"library",diagnostics=lambda:(),simulation_twist=publish,simulation_drive=drive_command))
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
        snapshots={};deadline=time.monotonic()+(115 if os.environ.get("VISION_SIM_AXES")=="1" else 70)
        while browser.poll() is None and time.monotonic()<deadline:
            spin(.04)
            if marker.exists():
                for line in marker.read_text().splitlines():
                    phase=json.loads(line)
                    if phase["name"] not in snapshots:
                        snapshots[phase["name"]]=(feedback_pose(),len(published),traj_count)
        assert browser.poll()==0, "Browser failed or timed out; see browser-test.log"
        if marker.exists():
            for line in marker.read_text().splitlines():
                phase=json.loads(line)
                if phase["name"] not in snapshots:
                    snapshots[phase["name"]]=(feedback_pose(),len(published),traj_count)
        def delta(a,b):
            return max(abs(x-y) for x,y in zip(snapshots[a][0],snapshots[b][0]))
        def inputs(a,b):
            return [v for _,v in published[snapshots[a][1]:snapshots[b][1]]]
        if os.environ.get("VISION_SIM_AXES")=="1":
            import math
            from moveit_msgs.srv import GetPositionFK
            from scipy.spatial.transform import Rotation
            fk=node.create_client(GetPositionFK,"/compute_fk")
            assert wait_for(fk.service_is_ready,5),"Vendor FK service unavailable"
            def tcp(joints):
                r=GetPositionFK.Request()
                r.header.frame_id="base_link";r.fk_link_names=["tcp_link"]
                r.robot_state.is_diff=True
                r.robot_state.joint_state.name=[f"joint{i}" for i in range(1,8)]
                r.robot_state.joint_state.position=list(joints)
                response=call(fk,r)
                assert response.error_code.val==1 and len(response.pose_stamped)==1
                p=response.pose_stamped[0].pose
                return [p.position.x,p.position.y,p.position.z],Rotation.from_quat([p.orientation.x,p.orientation.y,p.orientation.z,p.orientation.w])
            axes=[("ArrowUp",0,1),("ArrowDown",0,-1),("ArrowRight",1,1),("ArrowLeft",1,-1),
                ("PageUp",2,1),("PageDown",2,-1),("KeyE",3,1),("KeyQ",3,-1),
                ("KeyF",4,1),("KeyR",4,-1),("KeyG",5,1),("KeyT",5,-1)]
            result["keyboardAxes"]=[]
            for key,axis,sign in axes:
                start,settled,end=[f"axis_{key}_{phase}" for phase in ("start","settled","end")]
                stream=inputs(start,end)
                nonzero=[v for v in stream if any(v)]
                expected=[0.]*6;expected[axis]=sign*(.003 if axis<3 else math.radians(1.5))
                vector_ok=len(nonzero)>=3 and all(diff(v,expected)<1e-10 for v in nonzero)
                zeros=sum(not any(v) for v in stream)
                p0,r0=tcp(snapshots[start][0]);p1,r1=tcp(snapshots[settled][0])
                linear=[(b-a)*1000 for a,b in zip(p0,p1)]
                angular=(r1*r0.inv()).as_rotvec(degrees=True).tolist()
                measured=(linear+angular)[axis]
                drift=delta(settled,end)
                summary={"key":key,"axis":axis,"direction":sign,"inputVectorCorrect":vector_ok,
                    "inputSamples":len(nonzero),"releaseZeros":zeros,
                    "signedTcpDisplacement":measured,"unit":"mm" if axis<3 else "deg",
                    "settledJointDriftRad":drift,"directionObserved":measured*sign>.02}
                result["keyboardAxes"].append(summary)
                print("AXIS_RESULT",json.dumps(summary),flush=True)
            result["keyboardAxesPassed"]=sum(r["inputVectorCorrect"] and r["releaseZeros"]>=1
                and r["directionObserved"] and r["settledJointDriftRad"]<.001 for r in result["keyboardAxes"])
            print("AXES_PASSED",result["keyboardAxesPassed"],flush=True)
            assert result["keyboardAxesPassed"]==12,"Not all TCP directions passed"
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
        assert [row["action"] for row in drive_calls]==["ENABLE","HOLD","DISABLE"],drive_calls
        assert drive_calls[0]["feedback"]=={"enabled":[True]*7,"gateAcknowledged":True}
        assert drive_calls[1]["feedback"]=={"enabled":[True]*7,"gateAcknowledged":False}
        assert drive_calls[2]["feedback"]=={"enabled":[False]*7,"gateAcknowledged":False}
        hold_drift=delta("hold_settled","hold_end")
        assert hold_drift<.001, "Vendor feedback did not settle after HOLD request"
        result.update({"vendorServices":drive_calls,"holdSettledDriftRad":hold_drift,
            "feedbackVsJtcRad":diff(feedback_pose(),pose()),"finalDriveFeedback":drive_read()})
    result["status"]="PASS"
except BaseException as e:
    result["error"]=str(e) or type(e).__name__
    print("SIMULATION_BLOCKED",repr(e),flush=True)
finally:
    if os.environ.get("VISION_SIM_ACCEPTANCE")=="1" and "driver" in globals() and driver.poll() is None:
        Path("lab-feedback-loss").unlink(missing_ok=True)
        try:
            if "gate_service" in globals() and gate_service.service_is_ready():
                call(gate_service,SetBool.Request(data=False))
            if "enable_service" in globals() and enable_service.service_is_ready() and drive_read()["enabled"]!=[False]*7:
                call(enable_service,SetBool.Request(data=False),timeout=10.)
                wait_for(lambda:drive_read()["enabled"]==[False]*7,4)
        except Exception as cleanup_error:
            print("VIRTUAL_CLEANUP",repr(cleanup_error),flush=True)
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
    receipt=Path("virtual-driver-result.json")
    if receipt.exists():
        plant=json.loads(receipt.read_text())
        result["virtualPlant"]=plant
        if os.environ.get("VISION_SIM_ACCEPTANCE")=="1" and result["status"]=="PASS":
            events=plant["faultEvents"]
            if not (len(events)==4 and [e["event"] for e in events]==["LOSS","RESTORE","LOSS","RESTORE"]
                    and events[0]["wasEnabled"] is True and events[0]["enabled"] is False
                    and events[2]["wasEnabled"] is False
                    and events[2]["enableFrames"]>events[1]["enableFrames"]
                    and plant["counts"]["enable"]==events[3]["enableFrames"]):
                result["status"]="FAIL";result.setdefault("error","Virtual fault evidence mismatch")
        if not (plant["error"] is None and plant["counts"]["enable"]>=1 and plant["counts"]["disable"]>=1
                and plant["counts"]["move_j"]>0 and not plant["finalVirtualDrivesEnabled"]
                and plant["physicalCanTxBefore"]==plant["physicalCanTxAfter"]==tx_before):
            result["status"]="FAIL";result.setdefault("error","Virtual plant verification failed")
    else:
        result["status"]="FAIL";result.setdefault("error","Missing virtual plant receipt")
    Path("vendor-manual-result.json").write_text(json.dumps(result,indent=2)+"\n")
    print("RESULT",json.dumps(result),flush=True)
if result["status"]!="PASS":sys.exit(1)
