"""TEST ONLY. Unmodified vendor ROS node and SDK, connected to a virtual plant."""
import os,sys,socket,time,math,struct,json,hashlib,inspect,uuid
from pathlib import Path
from threading import Thread,Event
if sys.flags.optimize or os.environ.get("ROS_DOMAIN_ID")!="229" or os.environ.get("ROS_LOCALHOST_ONLY")!="1":
    raise SystemExit("Require localhost simulation domain 229 and enabled assertions")
def deny_can(event,args):
    if event=="socket.__new__" and len(args)>1 and args[1]==getattr(socket,"AF_CAN",-999):
        raise RuntimeError("Physical SocketCAN forbidden")
sys.addaudithook(deny_can)
import can,rclpy
from can.interfaces.virtual import VirtualBus
from pyAgxArm import AgxArmFactory,ArmModel,NeroFW,create_agx_arm_config
from agx_arm_ctrl import agx_arm_ctrl_single_node as vendor
from rclpy.executors import ExternalShutdownException
# Prove the executed ROS node is the unmodified installed manufacturer file.
source_hash=hashlib.sha256(Path(inspect.getsourcefile(vendor)).read_bytes()).hexdigest()
assert source_hash=="52d9101bf8519bf4a71f9b491d259dc4501e72aeb35eba361d1f25f7ef0ca2c3",source_hash
channel="vision-stock-virtual-"+uuid.uuid4().hex
def virtual_config(**kw):
    assert kw.get("robot")==ArmModel.NERO and kw.get("firmeware_version")==NeroFW.V121
    return create_agx_arm_config(**{**kw,"interface":"virtual","channel":channel,
        "enable_check_can":False,"auto_connect":False,"timeout":.02})
# Only the SDK's transport configuration is substituted by this fixture.
vendor.create_agx_arm_config=virtual_config
codec=AgxArmFactory.create_arm(virtual_config(robot=ArmModel.NERO,firmeware_version=NeroFW.V121))
assert not codec.is_connected()
rx_ids={name:i for i,(name,_,_) in codec._parser._rx_map.items()}
motion_msgs=codec._deal_move_j_msgs([0.]*7)
motion_ids={codec._parser.pack(msg).arbitration_id:i for i,msg in enumerate(motion_msgs)}
mode_id=codec._parser.pack(codec._msg_mode).arbitration_id
power={}
for label,flag in (("enable",2),("disable",1)):
    msg=codec._parser.pack(codec._MSG_MotorEnableDisableConfig(joint_index=codec.joint_nums+1,enable_flag=flag))
    power[(msg.arbitration_id,bytes(msg.data))]=label
# Plant is deliberately idealized: accepts complete encoded position
# targets, returns the vendor's synthetic position and drive feedback.
# Frame layouts derive from the installed codec, not a production sender.
bus=VirtualBus(channel=channel)
stop=Event()
q=[round(math.degrees(x)*1000) for x in [.2,.6,.1,1.,.1,-.3,.2]]
enabled=False
counts={"enable":0,"disable":0,"move_j":0,"mode":0,"unexpected":0}
error=None
pending={}
# Optional fault injection confined to this process-local VirtualBus.
# Never modify vendor source, SDK health checks, or an operational driver.
fault_path=Path("lab-feedback-loss")
fault_mode=os.environ.get("VISION_SIM_ACCEPTANCE")=="1"
fault_active=False
fault_events=[]
def emit(name,data):
    bus.send(can.Message(arbitration_id=rx_ids[name],is_extended_id=False,data=data))
def plant():
    global enabled,q,error,fault_active
    try:
        while not stop.is_set():
            fault=fault_mode and fault_path.exists()
            if fault!=fault_active:
                fault_active=fault
                before=enabled
                if fault:
                    # Model a device losing drive power and feedback together.
                    # Its ROS driver is NOT told that power was lost.
                    enabled=False
                    pending.clear()
                fault_events.append({"event":"LOSS" if fault else "RESTORE",
                    "wasEnabled":before,"enabled":enabled,"enableFrames":counts["enable"]})
                print("VIRTUAL_FEEDBACK_FAULT",json.dumps(fault_events[-1]),flush=True)
            for _ in range(256):
                m=bus.recv(timeout=0.)
                if m is None:break
                key=(m.arbitration_id,bytes(m.data))
                if key in power:
                    label=power[key];counts[label]+=1;enabled=label=="enable";pending.clear()
                elif m.arbitration_id==mode_id:
                    counts["mode"]+=1
                elif m.arbitration_id in motion_ids:
                    i=motion_ids[m.arbitration_id]
                    if i==0:pending.clear()
                    if i!=len(pending):raise RuntimeError("incomplete or out-of-order vendor target")
                    pending[i]=struct.unpack(">ii",bytes(m.data))
                    if len(pending)==4:
                        assert enabled,"target with virtual drives disabled"
                        q=[v for j in range(4) for v in pending[j]][:7]
                        counts["move_j"]+=1;pending.clear()
                else:
                    counts["unexpected"]+=1
                    raise RuntimeError("unexpected SDK output in isolated plant")
            if fault_active:
                stop.wait(.01)
                continue
            emit("arm_status",bytes([1,0 if enabled else 6,1,0,0,0,0,0]))
            for name,a,b in (("joint_12",0,1),("joint_34",2,3),("joint_56",4,5)):
                emit(name,struct.pack(">ii",q[a],q[b]))
            emit("joint_7",struct.pack(">ii",q[6],0))
            for i in range(1,8):
                emit(f"driver_state_{i}",struct.pack(">HhbBH",480,25,25,64 if enabled else 0,0))
                emit(f"motor_state_{i}",b"\x00"*8)
            stop.wait(.01)
    except BaseException as e:
        error=repr(e);stop.set()
        print("VIRTUAL_PLANT_ERROR",error,flush=True)
th=Thread(target=plant,daemon=True);th.start()
node=None;tx0=int(Path("/sys/class/net/can0/statistics/tx_packets").read_text())
rclpy.init(args=["--ros-args","-p","can_port:=vision-virtual","-p","arm_type:=nero","-p","fw_version:=v122",
                 "-p","auto_enable:=false","-p","control_enabled:=false","-p","fast_mode:=false","-p","effector_type:=none"])
try:
    node=vendor.AgxArmRosNode()
    assert node.agx_arm.is_connected() and not node.auto_enable and not node.control_enabled
    assert node.agx_arm._config["comm"]["can"]["interface"]=="virtual"
    print("VENDOR_DRIVER_VIRTUAL_READY",source_hash,flush=True)
    rclpy.spin(node)
except (KeyboardInterrupt,ExternalShutdownException):pass
finally:
    rclpy.try_shutdown()
    if node is not None:
        node.publisher_thread.join(3.)
        node.agx_arm.disconnect()
        node.destroy_node()
    stop.set();th.join(2.);bus.shutdown()
    tx1=int(Path("/sys/class/net/can0/statistics/tx_packets").read_text())
    value={"vendorSourceSha256":source_hash,"virtualBus":True,"counts":counts,
           "finalVirtualDrivesEnabled":enabled,"error":error,"faultEvents":fault_events,"physicalCanTxBefore":tx0,"physicalCanTxAfter":tx1}
    Path("virtual-driver-result.json").write_text(json.dumps(value,indent=2)+"\n")
    print("VIRTUAL_DRIVER_RESULT",json.dumps(value),flush=True)
    assert error is None and not th.is_alive() and tx1==tx0
