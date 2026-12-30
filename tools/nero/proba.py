"""Pelna proba w kontenerze bez sieci: AgileX, JTC, MoveIt i nero_ruch.py uruchamiany jak przez operatora."""
import json, os, pty, select, subprocess as sp, sys, time
from pathlib import Path
assert os.listdir('/sys/class/net') == ['lo']
import shutil; shutil.copytree('/t', '/tmp/t', symlinks=True)      # znacznik aparatu wymaga zapisu
D, L = '/vision_motion_dev', '/opt/ros/jazzy/lib/'
def start(n, *a): return sp.Popen(a, stdout=open(f'/tmp/{n}.log', 'w'), stderr=sp.STDOUT)
NS = ['--ros-args', '-r', '__ns:=' + D]; FB = ['-r', 'joint_states:=/nero_guarded/feedback/joint_states']
U = ['-r', f'joint_states:={D}/unconnected/joint_states', '-r', f'/joint_states:={D}/unconnected/joint_states']
start('agx', 'python3', '-B', '/t/wirtualny_robot.py'); time.sleep(3)
start('rsp', L + 'robot_state_publisher/robot_state_publisher', *NS, '--params-file', '/t/profil/rsp.yaml', *FB)
start('cm', L + 'controller_manager/ros2_control_node', *NS, '--params-file', '/t/profil/controllers.yaml', *U)
mg = start('mg', L + 'moveit_ros_move_group/move_group', *NS, '--params-file', '/t/profil/move_group.yaml', *FB); time.sleep(2)
assert start('sp', L + 'controller_manager/spawner', 'arm_controller', '--inactive', '-c', D + '/controller_manager', '-p', '/t/profil/controllers.yaml').wait(40) == 0
import rclpy
import math
from moveit_msgs.msg import RobotState
from moveit_msgs.srv import GetStateValidity
from sensor_msgs.msg import JointState
rclpy.init(); n = rclpy.create_node('proba')
robot = lambda: json.loads(Path('/tmp/robot.json').read_text())
droga, wyscig = [], []
def program(*a, enter=None, utrata=None, wpisz=None, namysl=0):
    Path('/tmp/zeruj').touch(); pid, fd = pty.fork()
    if pid == 0: os.execv('/bin/bash', ['bash', '/tmp/t/start.sh', *a])
    out, wpisane, t_ruch, t_stop = '', False, None, None; t = time.time()
    while time.time() - t < 120:
        if select.select([fd], [], [], .02)[0]:
            try: b = os.read(fd, 4096)
            except OSError: break
            if not b: break
            out += b.decode(errors='replace')
        if ('aby wykonac:' in out or 'Potwierdz stan J7' in out) and not wpisane: time.sleep(namysl); os.write(fd, ((wpisz or (a[1].upper() if len(a) > 1 else 'WYLACZ')) + '\n').encode()); wpisane = True
        if 'RUCH. ENTER' in out and t_ruch is None: t_ruch = time.time()
        if t_ruch and enter and t_stop is None and time.time() - t_ruch > enter: droga.append(robot()['q']); os.write(fd, b'\n'); t_stop = time.time()
        if t_ruch and utrata and t_stop is None and time.time() - t_ruch > utrata: Path('/tmp/utrata').touch(); t_stop = time.time()
    kod = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]); r = robot()
    linie = [x for x in out.replace('\r', '').splitlines() if x.strip() and 'rcl' not in x and not x.startswith((' -', 'Potwierdz'))]
    print(f'\n### {a} kod={kod} {time.time()-t:.0f}s q={[round(v,2) for v in r["q"]]} on={r["on"]} tryb={r["tryb"]} vmax={r["vmax"]:.1f}'); print('   ' + '\n   '.join(linie[-7:]), flush=True)
    if 'nie podjal trasy' in out:       # znany wyscig JTC: bezpieczna odmowa, operator powtarza polecenie
        wyscig.append(a); assert kod == 1 and len(wyscig) < 6; return program(*a, enter=enter, utrata=utrata)
    return kod, out, r
wyn = []
def ok(nazwa, w): wyn.append((nazwa, bool(w))); print('  ', 'PASS' if w else 'FAIL', nazwa, flush=True)
k, o, r = program('sprawdz'); ok('odczyt nic nie wysyla', k == 0 and not r['on'] and r['cel'] == r['n_on'] == 0)
k, o, r = program('jedz', 'TOOL'); ok('nie mozna pominac LIFT', k == 1 and not r['on'])
def zderzenie_ze_stolem():                    # J2 o 8 st. ponizej SLEEP, czyli w glab blatu
    c = n.create_client(GetStateValidity, D + '/check_state_validity'); assert c.wait_for_service(timeout_sec=10)
    q = list(robot()['q']); q[1] += 8
    f = c.call_async(GetStateValidity.Request(group_name='arm', robot_state=RobotState(is_diff=True, joint_state=JointState(
        name=[f'joint{i}' for i in range(1, 8)], position=[math.radians(v) for v in q]))))
    rclpy.spin_until_future_complete(n, f, timeout_sec=5)
    return not f.result().valid and any('table' in (x.contact_body_1, x.contact_body_2) for x in f.result().contacts)
ok('przed startem programu MoveIt nie zna stolu', not zderzenie_ze_stolem())
k, o, r = program('jedz', 'LIFT', wpisz='nie'); ok('program wczytal scene, stol wykrywany', zderzenie_ze_stolem()); ok('brak potwierdzenia = brak ruchu', k == 1 and not r['on'])
k, o, r = program('jedz', 'LIFT', namysl=12); ok('SLEEP -> LIFT po 12 s namyslu', k == 0 and r['on'] and r['tryb'] == 1 and r['vmax'] < 3)
k, o, r = program('jedz', 'TOOL', enter=6); czas, a = o, r['q']; ok('LIFT -> TOOL z pelna predkoscia', int(czas.split('czas ')[1].split()[0]) < 30); time.sleep(1.5); b = robot()['q']
ok('ENTER zatrzymuje, napedy trzymaja', print('   droga od ENTER [st.]:', round(max(abs(x-y) for x, y in zip(droga[0], b)), 2)) or k == 1 and 'Ramie stoi' in o and r['on'] and max(abs(x-y) for x, y in zip(a, b)) < .1)
def przejazdy(*cele, dopisek=''):
    for c_ in cele:
        k, o, r = program('jedz', c_); ok('przejazd ' + c_ + dopisek, k == 0 and r['on'] and r['vmax'] < 1.6 * (5 if 'aparatem' in dopisek else 8))
przejazdy('TOOL', 'READY')
k, o, r = program('aparat', 'zalozony'); ok('aparatu nie zalozysz poza TOOL', k == 1)
przejazdy('TOOL')
k, o, r = program('aparat', 'zalozony'); ok('aparat zalozony w TOOL, bez ruchu', k == 0 and r['vmax'] < .1)
k, o, r = program('jedz', 'LIFT'); ok('z aparatem nie zjedzie ponizej TOOL', k == 1 and 'uderzy w stol' in o and r['vmax'] < .1)
przejazdy('READY', 'TOOL', dopisek=' z aparatem')
k, o, r = program('aparat', 'zdjety'); ok('aparat zdjety', k == 0)
przejazdy('LIFT', 'SLEEP')
k, o, r = program('wylacz', namysl=12); ok('wylaczenie w SLEEP po 12 s namyslu', k == 0 and not r['on'])
from rclpy.qos import qos_profile_sensor_data
ile = []; sub = n.create_subscription(JointState, '/nero_guarded/control/joint_states', ile.append, qos_profile_sensor_data); t_ = time.time()
while time.time() - t_ < 4: rclpy.spin_once(n, timeout_sec=.05)
ok('po wylaczeniu regulator milczy', n.count_publishers('/nero_guarded/control/joint_states') <= 1 and not ile and 'Uwaga' not in o); n.destroy_subscription(sub)
k, o, r = program('jedz', 'LIFT'); k, o, r = program('jedz', 'TOOL', utrata=5); a = r['q']
cele = r['cel']; Path('/tmp/utrata').unlink(missing_ok=True); time.sleep(4); r = robot()
ok('utrata telemetrii: brak ruchu po powrocie', k == 1 and max(abs(x-y) for x, y in zip(a, r['q'])) < .5 and r['cel'] == cele)
k, o, r = program('jedz', 'LIFT'); ok('powrot po awarii', k == 0)
k, o, r = program('wylacz'); ok('odmowa wylaczenia poza SLEEP', k == 1 and r['on'])
print('\nWYNIK', sum(w for _, w in wyn), '/', len(wyn), [n for n, w in wyn if not w], 'wyscig JTC', wyscig, 'robot', robot())
