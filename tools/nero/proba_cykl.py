"""Proba okna w kontenerze bez sieci: prawdziwe okno, start.sh i nero_ruch.py, wirtualny robot, sztuczny aparat."""
import json, os, shutil, subprocess as sp, sys, time
from pathlib import Path
assert os.listdir('/sys/class/net') == ['lo']
shutil.copytree('/t', '/tmp/t', symlinks=True)
Path('/tmp/t/foto.py').write_text('''import json,sys,time
from PIL import Image
time.sleep(.3)
if sys.argv[1] != "ustaw":
    from pathlib import Path
    Path(sys.argv[2]).mkdir(parents=True, exist_ok=True); Image.new("RGB",(600,400),(90,120,90)).save(sys.argv[2]+"/x.jpg"); print(json.dumps({"plik":"x"}))
''')
D, L = '/vision_motion_dev', '/opt/ros/jazzy/lib/'
def start(n, *a): return sp.Popen(a, stdout=open(f'/tmp/{n}.log', 'w'), stderr=sp.STDOUT)
NS = ['--ros-args', '-r', '__ns:=' + D]; FB = ['-r', 'joint_states:=/nero_guarded/feedback/joint_states']
U = ['-r', f'joint_states:={D}/unconnected/joint_states', '-r', f'/joint_states:={D}/unconnected/joint_states']
start('agx', 'python3', '-B', '/t/wirtualny_robot.py'); time.sleep(3)
start('rsp', L + 'robot_state_publisher/robot_state_publisher', *NS, '--params-file', '/t/profil/rsp.yaml', *FB)
start('cm', L + 'controller_manager/ros2_control_node', *NS, '--params-file', '/t/profil/controllers.yaml', *U)
start('mg', L + 'moveit_ros_move_group/move_group', *NS, '--params-file', '/t/profil/move_group.yaml', *FB); time.sleep(2)
assert start('sp', L + 'controller_manager/spawner', 'arm_controller', '--inactive', '-c', D + '/controller_manager', '-p', '/t/profil/controllers.yaml').wait(40) == 0
os.environ['XDG_RUNTIME_DIR'] = '/tmp'; start('br', 'gtk4-broadwayd', '-a', '127.0.0.1', ':5'); time.sleep(1)
os.environ.update(GDK_BACKEND='broadway', BROADWAY_DISPLAY=':5', GSK_RENDERER='cairo', GSETTINGS_BACKEND='memory')
sys.path.insert(0, '/tmp/t')
import cykl
from gi.repository import Gio, GLib
usb = [False]; cykl.sony_na_usb = lambda: usb[0]; cykl.SESJE = Path('/tmp/sesje')
app = cykl.Aplikacja(flags=Gio.ApplicationFlags.NON_UNIQUE); app.register(None); app.activate()
o = app.get_active_window(); ctx = GLib.MainContext.default()
robot = lambda: json.loads(Path('/tmp/robot.json').read_text())
def krec(war, limit=90):
    t = time.time()
    while not war() and time.time() - t < limit: ctx.iteration(False); time.sleep(.005)
    return war()
wyn = []
def ok(nazwa, w): wyn.append((nazwa, bool(w))); print('PASS' if w else 'FAIL', nazwa, '|', o.stan.get_label(), flush=True)
def klik(pole=True):
    if pole and o.pole.get_visible(): o.pole.set_active(True)
    o.guzik.emit('clicked') if o.guzik.get_sensitive() else print('   przycisk zablokowany:', o.stan.get_label())
def cicho(): return krec(lambda: not o.proces)
def krok(i):
    """Krok i; znany wyscig JTC to bezpieczna odmowa, operator powtarza."""
    assert o.i == i, (o.i, i); klik(); cicho()
    while o.i == i and 'nie podjal trasy' in getattr(o, 'ostatni_blad', ''): o.ostatni_blad = ''; print('   powtorka po wyscigu JTC'); klik(); cicho()
    ok(f'{i + 1}. {cykl.KROKI[i].tytul}', i in o.zrobione and o.i == min(i + 1, 13))
cicho(); ok('start: sam odczyt, nastepny krok LIFT', o.i == 1 and not robot()['on'] and robot()['cel'] == 0)
klik(pole=False); ok('bez zaznaczenia pola nie rusza', not o.proces)
usb[0] = True; o.odswiez(); klik(); ok('kabel USB blokuje ruch', not o.proces and 'USB' in o.stan.get_label()); usb[0] = False
o.wybierz(4); klik(); ok('nie mozna przeskoczyc krokow', not o.proces); o.wybierz(1)
krok(1)
klik(); krec(lambda: o.proces and o.proces['ruch']); krec(lambda: False, 4); o.stop(); cicho(); a = robot()['q']; krec(lambda: False, 1.5)
ok('STOP zatrzymuje, napedy trzymaja', 'zatrzymal operator' in o.ostatni_blad and robot()['on'] and max(abs(x - y) for x, y in zip(a, robot()['q'])) < .1 and o.i == 2 and 2 not in o.zrobione)
klik(); o.stop(); cicho(); ok('STOP przed startem = brak ruchu', max(abs(x - y) for x, y in zip(a, robot()['q'])) < .1)
klik(); krec(lambda: o.proces and o.proces['ruch']); krec(lambda: False, 2); ok('okna nie zamkniesz w ruchu', o.zamykanie(None) is True); cicho(); ok('zamykanie zatrzymalo ramie', 'zatrzymal operator' in o.ostatni_blad)
krok(2); krok(3)
o.wybierz(11); klik(); ok('z aparatem nie zjedzie do LIFT', not o.proces and 'aparat' in o.stan.get_label()); o.wybierz(4)
krok(4); klik(); ok('bez kabla brak podgladu', not o.proces); usb[0] = True; o.odswiez()
krok(5); ok('podglad widoczny', o.obraz.get_paintable()); krok(6); krok(7)
klik(); ok('kabel podlaczony: nie przejdziesz dalej', 8 not in o.zrobione); usb[0] = False; o.odswiez()
for i in range(8, 14): krok(i)
r = robot(); ok('koniec: SLEEP, napedy wylaczone', not r['on'] and r['cel_przy_off'] == 0 and 'zako' in o.stan.get_label())
# nagla smierc okna w trakcie ruchu
o.wybierz(1); klik(); krec(lambda: o.proces and o.proces['ruch']); krec(lambda: False, 2); x = o.proces; o.proces = None; os.close(x['fd'])
t = time.time(); x['p'].wait(15); a = robot()['q']; time.sleep(1.5)
ok(f'smierc okna zatrzymuje ramie ({time.time() - t - 1.5:.1f} s)', x['p'].returncode and max(abs(p - q) for p, q in zip(a, robot()['q'])) < .1)
print('\nWYNIK', sum(w for _, w in wyn), '/', len(wyn), [n for n, w in wyn if not w])
sys.exit(not all(w for _, w in wyn))
