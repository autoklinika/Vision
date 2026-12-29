"""TYLKO TEST. Niezmieniony wezel i SDK AgileX na wirtualnej szynie, w kontenerze bez sieci."""
import json, math, os, struct, threading, time
from pathlib import Path
assert os.listdir('/sys/class/net') == ['lo'], 'tylko kontener bez sieci'
import can, rclpy
from can.interfaces.virtual import VirtualBus
from pyAgxArm import AgxArmFactory, ArmModel, NeroFW, create_agx_arm_config
from agx_arm_ctrl import agx_arm_ctrl_single_node as vendor
CH = 'nero-test'
def cfg(**k):
    return create_agx_arm_config(**{**k, 'interface': 'virtual', 'channel': CH, 'enable_check_can': False,
                                    'auto_connect': False, 'timeout': .02})
vendor.create_agx_arm_config = cfg
c = AgxArmFactory.create_arm(cfg(robot=ArmModel.NERO, firmeware_version=NeroFW.V121))
rx = {n: i for i, (n, _, _) in c._parser._rx_map.items()}
cele = {c._parser.pack(m).arbitration_id: i for i, m in enumerate(c._deal_move_j_msgs([0.] * 7))}
tryb_id = c._parser.pack(c._msg_mode).arbitration_id
moc = {}
for on, f in ((True, 2), (False, 1)):
    m = c._parser.pack(c._MSG_MotorEnableDisableConfig(joint_index=8, enable_flag=f)); moc[(m.arbitration_id, bytes(m.data))] = on
bus = VirtualBus(channel=CH)
q = [v / 1000 for v in json.loads(Path('/t/profil/park-exact.json').read_text())['lift']['q'][0]]     # SLEEP, plik prywatny
cel, on, tryb, licz, vmax = None, False, 3, {'n_on': 0, 'n_off': 0, 'cel': 0, 'cel_przy_off': 0}, 0.
def emit(n, d): bus.send(can.Message(arbitration_id=rx[n], is_extended_id=False, data=d))
def robot():
    global cel, on, tryb, vmax
    buf, t0, zapis = {}, time.monotonic(), 0
    while True:
        while (m := bus.recv(timeout=0.)) is not None:
            k = (m.arbitration_id, bytes(m.data))
            if k in moc:
                on = moc[k]; licz['n_on' if on else 'n_off'] += 1; cel = None
                if on: q[1] += .004                                  # drobne osiadanie po zwolnieniu hamulcow
            elif m.arbitration_id == tryb_id: tryb = m.data[0]
            elif m.arbitration_id in cele:
                i = cele[m.arbitration_id]
                if i == 0: buf.clear()
                buf[i] = struct.unpack('>ii', bytes(m.data))
                if len(buf) == 4:
                    p = [v / 1000 for j in range(4) for v in buf[j]][:7]; buf.clear()
                    if on: cel = p; licz['cel'] += 1
                    else: licz['cel_przy_off'] += 1
        t = time.monotonic(); dt, t0 = t - t0, t
        ruch = 0.
        if on and cel:
            for i in range(7):                                       # opoznienie i staly blad jak w prawdziwym napedzie
                d = cel[i] + (.05 if i == 1 else 0.) - q[i]
                k = max(-20 * dt, min(20 * dt, d * min(1., dt / .08))); q[i] += k; ruch = max(ruch, abs(k) / dt)
        try: Path('/tmp/zeruj').unlink(); vmax = 0.                        # jedna operacja: zadanie zerowania nie ginie
        except FileNotFoundError: pass
        vmax = max(vmax, ruch)
        if not Path('/tmp/utrata').exists():
            emit('arm_status', bytes([tryb, 0 if on else 6, 1, 0, 0, 0, 0, 0]))
            z = [round(v * 1000) for v in q]
            for n, a in (('joint_12', 0), ('joint_34', 2), ('joint_56', 4)): emit(n, struct.pack('>ii', z[a], z[a + 1]))
            emit('joint_7', struct.pack('>ii', z[6], 0))
            for i in range(1, 8):
                emit(f'driver_state_{i}', struct.pack('>HhbBH', 240, 25, 25, 64 if on else 0, 0)); emit(f'motor_state_{i}', b'\0' * 8)
        if t - zapis > .1:
            zapis = t; Path('/tmp/r.tmp').write_text(json.dumps({'q': q, 'on': on, 'tryb': tryb, 'vmax': vmax, **licz})); os.replace('/tmp/r.tmp', '/tmp/robot.json')
        time.sleep(.005)
threading.Thread(target=robot, daemon=True).start()
rclpy.init(args=['--ros-args', '-r', '__ns:=/nero_guarded', '--params-file', '/t/profil/agilex.yaml', '-p', 'arm_type:=nero', '-p', 'can_port:=wirtualny', '-p', 'fw_version:=v122',
                 '-p', 'auto_enable:=false', '-p', 'control_enabled:=false', '-p', 'fast_mode:=false', '-p', 'effector_type:=none'])
rclpy.spin(vendor.AgxArmRosNode())
