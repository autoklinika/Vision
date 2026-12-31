#!/usr/bin/env python3
"""NERO: przejazdy SLEEP <-> LIFT <-> TOOL <-> READY po jednej, stalej trasie.

Uzywa dzialajacych juz elementow: sterownika AgileX, regulatora JTC i MoveIt.
Nie wysyla ramek CAN, nie planuje trasy i nie uruchamia uslug.

  nero_ruch.py sprawdz          tylko odczyt, bez napedow i ruchu
  nero_ruch.py jedz LIFT        jeden odcinek; potem LIFT -> TOOL -> READY i z powrotem
  nero_ruch.py aparat zalozony  zapis po recznym zamocowaniu aparatu w TOOL (bez ruchu);
                                od tej chwili dozwolone tylko TOOL <-> READY
  nero_ruch.py aparat zdjety    zapis po zdjeciu aparatu w TOOL (bez ruchu)
  nero_ruch.py wylacz           wylaczenie napedow, dozwolone tylko w SLEEP

ENTER lub Ctrl+C podczas ruchu = zatrzymanie i utrzymanie pozycji.
To nie jest wylacznik awaryjny. E-STOP musi byc pod reka.
"""
import hashlib, json, math, select, sys, time
from pathlib import Path

PROFIL = Path(__file__).resolve().parent / 'profil'
TRASA = PROFIL / 'park-exact.json'
TRASA_SHA256 = '6a9705e4f5e070e51e38287c9fa518ba0e1537441c0438fafc2d6a3537f1227d'
SCENA = PROFIL / 'scene.cdr'
SCENA_SHA256 = '08807339d92c4a25ee1b76d3b9a1c9c79613918717ea7b28748f9ddc6062b82c'
APARAT = PROFIL / 'aparat.cdr'         # atrapa + Sony z obiektywem, powiekszone o 15 mm, obiektyw +40 mm
APARAT_SHA256 = '3bb68673d2ceeec45683044d9b93b76378a7166d8f87e701939e7e90d2ad34be'
ZNACZNIK = PROFIL.parent / 'APARAT_ZALOZONY'
OSIE = [f'joint{i}' for i in range(1, 8)]
PREDKOSC = 8.0         # najszybsza os, stopnie/s
PREDKOSC_APARAT = 5.0  # TOOL <-> READY z aparatem
PREDKOSC_BLAT = 1.0    # odcinek SLEEP <-> LIFT
PRZYSPIESZENIE = 5.0   # stopnie/s2
START_MAX = 0.5        # najwieksza odleglosc od trasy przed startem, stopnie
CEL_MAX = 0.3          # dokladnosc dojazdu, stopnie
ODCHYLKA_MAX = 2.0     # przerwanie ruchu, stopnie
WIEK_MAX = 0.25        # najstarsza telemetria, s; 8 st./s * 0,25 s = 2 st.; zmierzone maksimum 0,09 s


class Blad(RuntimeError):
    pass


# ---------- trasa: zwykla lista pozycji i cztery nazwane punkty ----------
def wczytaj(plik=TRASA, sha=TRASA_SHA256):
    raw = Path(plik).read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise Blad('plik trasy zostal zmieniony')
    d = json.loads(raw)
    trasa, punkty = [], {'SLEEP': 0}
    for nazwa, klucz in (('LIFT', 'lift'), ('TOOL', 'toolPath'), ('READY', 'readyPath')):
        q = [[v / 1000 for v in w] for w in d[klucz]['q']]
        trasa += q if not trasa else q[1:]
        punkty[nazwa] = len(trasa) - 1
    return trasa, punkty


def odleglosc(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def najblizszy(trasa, q):
    i = min(range(len(trasa)), key=lambda k: odleglosc(trasa[k], q))
    return i, odleglosc(trasa[i], q)


def odcinek(trasa, punkty, q, cel):
    """Indeksy od biezacej pozycji do sasiedniego punktu."""
    i, blad = najblizszy(trasa, q)
    if blad > START_MAX:
        raise Blad(f'robot jest {blad:.2f} st. od trasy; dozwolone {START_MAX}')
    j = punkty[cel]
    # Maly blad dojazdu do punktu nie moze zmienic odcinka, np. LIFT na "przy blacie".
    i = next((k for k in punkty.values() if odleglosc(trasa[k], q) <= CEL_MAX), i)
    if odleglosc(trasa[i], trasa[j]) <= CEL_MAX:
        raise Blad(f'robot juz jest w {cel}')
    for n, k in punkty.items():
        if min(i, j) < k < max(i, j) and odleglosc(trasa[k], q) > CEL_MAX:
            raise Blad(f'najpierw jedz do {n}')
    return list(range(i, j + 1)) if j > i else list(range(i, j - 1, -1))


def rozklad(pozycje, vmax, acc=PRZYSPIESZENIE, dt=0.05):
    """Ta sama trasa z nowym, wolnym czasem: lagodny start i lagodny koniec."""
    s = [0.0]
    for a, b in zip(pozycje, pozycje[1:]):
        s.append(s[-1] + odleglosc(a, b))
    L = s[-1]
    v = min(vmax, math.sqrt(L * acc))
    ta, T = v / acc, L / v + v / acc
    wynik, k = [], 0
    for n in range(math.ceil(T / dt) + 1):
        t = min(n * dt, T)
        x = (acc * t * t / 2 if t < ta else L - acc * (T - t) ** 2 / 2 if t > T - ta
             else v * (t - ta / 2))
        while k < len(s) - 2 and s[k + 1] < x:
            k += 1
        h = s[k + 1] - s[k]
        u = min(1.0, max(0.0, (x - s[k]) / h)) if h else 1.0
        wynik.append((t, [a + u * (b - a) for a, b in zip(pozycje[k], pozycje[k + 1])]))
    wynik[-1] = (T, list(pozycje[-1]))
    return wynik


# ---------- przebieg jednego przejazdu ----------
def jedz(r, trasa, punkty, cel, potwierdz, aparat=False):
    if aparat and cel not in ('TOOL', 'READY'):
        raise Blad('na J7 jest aparat; ponizej TOOL uderzy w stol. Zdejmij go w TOOL i wpisz: aparat zdjety')
    r.sprawdz_otoczenie()
    if (p := r.problem()):
        raise Blad(p)
    q = r.q()
    idx = odcinek(trasa, punkty, q, cel)
    if aparat and min(idx) < punkty['TOOL']:
        raise Blad('na J7 jest aparat, a ramie jest ponizej TOOL; ruch zablokowany')
    pozycje = [trasa[i] for i in idx]
    przy_blacie = min(idx) < punkty['LIFT']
    wykonaj(r, pozycje, PREDKOSC_BLAT if przy_blacie else PREDKOSC_APARAT if aparat else PREDKOSC,
            cel, potwierdz, przy_blacie, aparat)


def wykonaj(r, pozycje, vmax, cel, potwierdz, przy_blacie=False, aparat=False):
    """Jeden ruch przez podane pozycje. Wspolny dla stalej trasy i kalibracji."""
    q = r.q()
    r.sprawdz_kolizje(pozycje, przy_blacie, aparat)
    plan = rozklad(pozycje, vmax)
    print(f'Cel {cel}, czas {plan[-1][0]:.0f} s. Zmiana osi:',
          [round(b - a, 1) for a, b in zip(q, pozycje[-1])])
    if not potwierdz(cel):
        raise Blad('anulowano, nic nie wyslano')
    r.czekaj(0.5)      # podczas wpisywania telemetria nie byla odbierana
    if (p := r.problem()) or odleglosc(q, r.q()) > 0.05:
        raise Blad(p or 'robot zmienil pozycje podczas potwierdzania')
    try:
        r.bramka(False)
        r.wlacz()
        r.czekaj(1.0)
        if (p := r.problem(ruch=True)):
            raise Blad(p)
        if odleglosc(q, r.q()) > START_MAX:
            raise Blad('ramie opadlo po wlaczeniu napedow')
        r.zgraj_regulator()
        r.bramka(True)
        r.wyslij(plan)
        while not r.gotowe():
            if r.przerwano():
                raise Blad('zatrzymal operator')
            if (p := r.problem(ruch=True)):
                raise Blad(p)
        r.czekaj(0.5)
        if (p := r.problem(ruch=True)):
            raise Blad(p)
        if (e := odleglosc(r.q(), pozycje[-1])) > CEL_MAX:
            # Znany wyscig w JTC 4.43 (cmd_timeout): cel przyjety, trasa porzucona, falszywy "sukces".
            if odleglosc(r.q(), q) < 0.1:
                raise Blad('regulator nie podjal trasy, ramie nie ruszylo; powtorz to samo polecenie')
            raise Blad(f'cel nieosiagniety, blad {e:.2f} st.')
        r.bramka(False)
    except BaseException as e:
        r.stop()
        raise Blad(f'ZATRZYMANO: {e or type(e).__name__}') from e
    print(f'{cel} osiagniete. Napedy trzymaja pozycje, bramka zamknieta.')


def zapisz_aparat(r, trasa, punkty, stan, potwierdz, znacznik=ZNACZNIK):
    """Tylko zapis stanu J7. Bez napedow i bez ruchu."""
    if (p := r.problem()):
        raise Blad(p)
    if odleglosc(r.q(), trasa[punkty['TOOL']]) > CEL_MAX:
        raise Blad('aparat zaklada sie i zdejmuje tylko w TOOL')
    if not potwierdz(stan.upper()):
        raise Blad('anulowano')
    if stan == 'zalozony':
        znacznik.touch()
    else:
        znacznik.unlink(missing_ok=True)
    print('Zapisano: aparat', stan)


def wylacz(r, trasa, punkty, potwierdz):
    if (p := r.problem()):
        raise Blad(p)
    if odleglosc(r.q(), trasa[0]) > CEL_MAX:
        raise Blad('wylaczenie tylko w SLEEP; w innym miejscu ramie opadnie')
    if not potwierdz('WYLACZ'):
        raise Blad('anulowano')
    r.czekaj(0.5)
    if (p := r.problem()) or odleglosc(r.q(), trasa[0]) > CEL_MAX:
        raise Blad(p or 'robot zmienil pozycje podczas potwierdzania')
    r.bramka(False)
    r.wylacz_napedy()


# ---------- polaczenie z ROS ----------
class Robot:
    A, V = '/nero_guarded/', '/vision_motion_dev/'

    def __init__(self):
        import os
        if os.environ.get('ROS_DOMAIN_ID') != '181' or os.environ.get('ROS_LOCALHOST_ONLY') != '1':
            raise Blad('uzyj start.sh; wymagana lokalna domena ROS 181')
        import rclpy
        from control_msgs.action import FollowJointTrajectory
        from control_msgs.msg import JointTrajectoryControllerState
        from diagnostic_msgs.msg import DiagnosticArray
        from rclpy.action import ActionClient
        from rclpy.qos import qos_profile_sensor_data
        from rclpy.signals import SignalHandlerOptions
        from sensor_msgs.msg import JointState
        from std_srvs.srv import Empty, SetBool
        self.rclpy, self.SetBool, self.Empty = rclpy, SetBool, Empty
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        self.n = rclpy.create_node('nero_ruch')
        self.dane, self.goal, self.wynik, self.odchylka = {}, None, None, 0.0
        for klucz, typ, temat in (('osie', JointState, self.A + 'feedback/joint_states'),
                                  ('ramie', DiagnosticArray, self.A + 'feedback/arm_status'),
                                  ('napedy', DiagnosticArray, self.A + 'feedback/motor_status'),
                                  ('jtc', JointTrajectoryControllerState, self.V + 'arm_controller/controller_state')):
            self.n.create_subscription(typ, temat, lambda m, k=klucz: self.dane.__setitem__(k, m),
                                       qos_profile_sensor_data)
        self.akcja = ActionClient(self.n, FollowJointTrajectory, self.V + 'arm_controller/follow_joint_trajectory')
        # Klienci zatrzymania powstaja przed ruchem, aby STOP nie czekal na wykrywanie uslug.
        self.k = {'bramka': self.n.create_client(SetBool, self.A + 'control_enable'),
                  'napedy': self.n.create_client(SetBool, self.A + 'enable_agx_arm'),
                  'trzymaj': self.n.create_client(Empty, self.A + 'emergency_stop')}
        self.czekaj(4.0)        # czas na wykrycie takze innych programow sterujacych
        t = time.monotonic() + 15
        while time.monotonic() < t and not ({'osie', 'ramie', 'napedy'} <= self.dane.keys()
                and all(c.service_is_ready() for c in self.k.values()) and self.akcja.server_is_ready()):
            self.czekaj(0.2)
        if 'osie' not in self.dane or 'ramie' not in self.dane or 'napedy' not in self.dane:
            raise Blad('brak telemetrii z robota; sprobuj ponownie')

    def czekaj(self, s):
        t = time.monotonic() + s
        while time.monotonic() < t:
            self.rclpy.spin_once(self.n, timeout_sec=0.02)

    def odbierz(self, f, limit):
        t = time.monotonic() + limit
        while not f.done() and time.monotonic() < t:
            self.rclpy.spin_once(self.n, timeout_sec=0.02)
        if not f.done() or f.result() is None:
            raise Blad('brak odpowiedzi ROS')
        return f.result()

    def usluga(self, typ, nazwa, req, limit=3.0):
        c = self.n.create_client(typ, self.V + nazwa)
        try:
            if not c.wait_for_service(timeout_sec=limit):
                raise Blad('brak uslugi ' + nazwa)
            return self.odbierz(c.call_async(req), limit)
        finally:
            self.n.destroy_client(c)

    def q(self):
        m = self.dane['osie']
        poz = dict(zip(m.name, m.position))
        return [math.degrees(poz[o]) for o in OSIE]

    def problem(self, ruch=False):
        teraz = self.n.get_clock().now().nanoseconds
        for k in ('osie', 'ramie', 'napedy'):
            m = self.dane.get(k)
            if m is None:
                return 'brak telemetrii: ' + k
            wiek = (teraz - m.header.stamp.sec * 10**9 - m.header.stamp.nanosec) / 1e9
            if not -0.05 <= wiek <= WIEK_MAX:
                return f'stara telemetria: {k}, {wiek:.2f} s'
        s = {v.key: v.value for v in self.dane['ramie'].status[0].values}
        if int(s['err_status']) or int(s['teach_status']):
            return f"blad ramienia: err={s['err_status']} teach={s['teach_status']}"
        dozwolone = (0,) if ruch else (0, 6)     # 6 = hamulce niezwolnione przy wylaczonych napedach
        if int(s['arm_status']) not in dozwolone:
            return 'stan ramienia ' + s['arm_status']
        if ruch and int(s['ctrl_mode']) != 1:
            return f"tryb sterowania {s['ctrl_mode']}, wymagany CAN (1); zamknij sterowanie WWW"
        n = self.dane['napedy'].status
        if len(n) != 7 or any(x.level != x.OK for x in n):
            return 'blad lub brak danych napedow'
        if ruch and any(x.message != 'enabled' for x in n):
            return 'nie wszystkie napedy sa wlaczone'
        return None

    def sprawdz_otoczenie(self):
        def wezly(t):
            return [(p.node_namespace, p.node_name) for p in self.n.get_publishers_info_by_topic(t)]
        if wezly(self.A + 'feedback/joint_states') != [('/nero_guarded', 'agx_arm_ctrl_single_node')]:
            raise Blad('wymagany dokladnie jeden sterownik AgileX')
        if wezly(self.A + 'control/joint_states') != [('/vision_motion_dev', 'fakesystem')]:
            raise Blad('inny program moze wysylac pozycje do robota: ' + str(wezly(self.A + 'control/joint_states')))
        for t in ('move_j', 'move_p', 'move_l', 'move_c', 'move_js', 'move_cpv', 'move_mit'):
            if self.n.count_publishers(self.A + 'control/' + t):
                raise Blad('inny program uzywa ' + t)
        if self.n.count_publishers(self.V + 'arm_controller/joint_trajectory'):
            raise Blad('inny program steruje regulatorem')
        for nazwa, c in self.k.items():
            if not c.service_is_ready():
                raise Blad('sterownik AgileX niedostepny: ' + nazwa)
        if not self.akcja.server_is_ready():
            raise Blad('regulator JTC niedostepny')

    def wczytaj_scene(self):
        """MoveIt po starcie nie zna stolu ani kamery. Bez tej sceny nie ma kontroli kolizji."""
        from moveit_msgs.msg import PlanningScene, PlanningSceneComponents
        from moveit_msgs.srv import ApplyPlanningScene, GetPlanningScene
        from rclpy.serialization import deserialize_message
        raw = SCENA.read_bytes()
        if hashlib.sha256(raw).hexdigest() != SCENA_SHA256:
            raise Blad('plik sceny zostal zmieniony')
        s = deserialize_message(raw, PlanningScene)
        s.is_diff = s.robot_state.is_diff = True
        if not self.usluga(ApplyPlanningScene, 'apply_planning_scene', ApplyPlanningScene.Request(scene=s), 10.0).success:
            raise Blad('MoveIt odrzucil scene')
        jest = self.usluga(GetPlanningScene, 'get_planning_scene', GetPlanningScene.Request(
            components=PlanningSceneComponents(components=PlanningSceneComponents.WORLD_OBJECT_NAMES))).scene
        brak = {o.id for o in s.world.collision_objects} - {o.id for o in jest.world.collision_objects}
        if brak or not s.world.collision_objects:
            raise Blad(f'niepelna scena MoveIt: {sorted(brak)}')

    def sprawdz_kolizje(self, pozycje, przy_blacie, aparat=False):
        """Stala scena stanowiska, co najwyzej 0,5 st. miedzy probkami."""
        self.wczytaj_scene()
        from moveit_msgs.msg import RobotState
        from moveit_msgs.srv import GetStateValidity
        from sensor_msgs.msg import JointState
        dodatki = []
        if aparat:
            from moveit_msgs.msg import AttachedCollisionObject
            from rclpy.serialization import deserialize_message
            raw = APARAT.read_bytes()
            if hashlib.sha256(raw).hexdigest() != APARAT_SHA256:
                raise Blad('plik bryly aparatu zostal zmieniony')
            dodatki = [deserialize_message(raw, AttachedCollisionObject)]
        ost = None
        c = self.n.create_client(GetStateValidity, self.V + 'check_state_validity')
        if not c.wait_for_service(timeout_sec=3.0):
            raise Blad('MoveIt niedostepny')
        for p in [*pozycje[:-1], pozycje[-1]]:
            if ost is not None and p is not pozycje[-1] and odleglosc(p, ost) < 0.5 and not przy_blacie:
                continue
            ost = p
            js = JointState(name=OSIE, position=[math.radians(v) for v in p])
            w = self.odbierz(c.call_async(GetStateValidity.Request(
                group_name='arm', robot_state=RobotState(joint_state=js, attached_collision_objects=dodatki, is_diff=True))), 3.0)
            obce = [(x.contact_body_1, x.contact_body_2) for x in w.contacts
                    if not (przy_blacie and {x.contact_body_1, x.contact_body_2} == {'flange_link', 'table'}
                            and abs(x.depth) < 0.0005)]
            if not w.valid and (obce or not w.contacts):
                raise Blad(f'kolizja na trasie: {obce or "bez opisu"}')
        self.n.destroy_client(c)

    def bramka(self, otworz):
        if not self.odbierz(self.k['bramka'].call_async(self.SetBool.Request(data=otworz)), 2.0).success:
            raise Blad('bramka odrzucona')

    def wlacz(self):
        if all(x.message == 'enabled' for x in self.dane['napedy'].status):
            return
        if not self.odbierz(self.k['napedy'].call_async(self.SetBool.Request(data=True)), 45.0).success:
            raise Blad('napedy odrzucily wlaczenie')

    def wylacz_napedy(self):
        ok = self.odbierz(self.k['napedy'].call_async(self.SetBool.Request(data=False)), 12.0).success
        self.czekaj(1.0)
        if not ok or any(x.message != 'disabled' for x in self.dane['napedy'].status):
            raise Blad('wylaczenie niepotwierdzone; sprawdz robota')
        print('Napedy wylaczone 7/7.')
        try:
            self.uspij_regulator()
        except Exception as e:                    # napedy sa juz wylaczone; to tylko obciazenie komputera
            print('Uwaga: regulator nie zostal uspiony:', e)

    def uspij_regulator(self):
        """Przy wylaczonych napedach regulator nie ma czego trzymac. Nastepny przejazd sam go obudzi."""
        from controller_manager_msgs.srv import SetHardwareComponentState, SwitchController
        from lifecycle_msgs.msg import State
        m = 'controller_manager/'
        self.usluga(SwitchController, m + 'switch_controller', SwitchController.Request(
            deactivate_controllers=['arm_controller'], strictness=SwitchController.Request.BEST_EFFORT))
        if not self.usluga(SetHardwareComponentState, m + 'set_hardware_component_state', SetHardwareComponentState.Request(
                name='FakeSystem', target_state=State(id=1, label='unconfigured'))).ok:
            raise Blad('interfejs regulatora nadal aktywny')

    def zgraj_regulator(self):
        """JTC zaczyna od zmierzonej pozycji. Bramka jest wtedy zamknieta."""
        from controller_manager_msgs.srv import (ListControllers, ListHardwareComponents,
                                                 SetHardwareComponentState, SwitchController)
        from lifecycle_msgs.msg import State
        m = 'controller_manager/'
        hw, = self.usluga(ListHardwareComponents, m + 'list_hardware_components', ListHardwareComponents.Request()).component
        if hw.plugin_name != 'joint_state_topic_hardware_interface/JointStateTopicSystem':
            raise Blad('regulator nie korzysta z odczytu robota')
        if hw.state.label != 'active' and not self.usluga(
                SetHardwareComponentState, m + 'set_hardware_component_state',
                SetHardwareComponentState.Request(name=hw.name, target_state=State(id=3, label='active'))).ok:
            raise Blad('interfejs regulatora nieaktywny')
        jtc, = [c for c in self.usluga(ListControllers, m + 'list_controllers', ListControllers.Request()).controller
                if c.name == 'arm_controller']
        for pole in (['deactivate_controllers'] if jtc.state == 'active' else []) + ['activate_controllers']:
            req = SwitchController.Request(strictness=SwitchController.Request.STRICT)
            setattr(req, pole, ['arm_controller'])
            if not self.usluga(SwitchController, m + 'switch_controller', req).ok:
                raise Blad('przelaczenie regulatora odrzucone')
        self.dane.pop('jtc', None)
        self.czekaj(0.4)
        s = self.dane.get('jtc')
        if s is None or len(s.reference.positions) != 7:
            raise Blad('brak stanu regulatora')
        ref = dict(zip(s.joint_names, s.reference.positions))
        if (e := odleglosc([math.degrees(ref[o]) for o in OSIE], self.q())) > 0.1:
            raise Blad(f'regulator rozni sie od pomiaru o {e:.2f} st.')

    def wyslij(self, plan):
        from control_msgs.action import FollowJointTrajectory
        from control_msgs.msg import JointTolerance
        from rclpy.duration import Duration
        from trajectory_msgs.msg import JointTrajectoryPoint
        g = FollowJointTrajectory.Goal()
        g.trajectory.joint_names = OSIE
        g.trajectory.points = [JointTrajectoryPoint(
            positions=[math.radians(v) for v in p], time_from_start=Duration(seconds=t + 1.0).to_msg())
            for t, p in plan]                     # 1 s na lagodne dojscie z pomiaru do trasy
        g.path_tolerance = [JointTolerance(name=o, position=math.radians(ODCHYLKA_MAX)) for o in OSIE]
        g.goal_tolerance = [JointTolerance(name=o, position=math.radians(CEL_MAX)) for o in OSIE]
        g.goal_time_tolerance = Duration(seconds=2.0).to_msg()
        self.termin = time.monotonic() + plan[-1][0] + 5.0
        self.goal = self.odbierz(self.akcja.send_goal_async(g), 2.0)
        if not self.goal.accepted:
            raise Blad('regulator odrzucil trase')
        self.wynik = self.goal.get_result_async()
        print('RUCH. ENTER = zatrzymaj.')

    def gotowe(self):
        self.rclpy.spin_once(self.n, timeout_sec=0.02)
        if (s := self.dane.get('jtc')) is not None and s.error.positions:
            self.odchylka = max(self.odchylka, *(abs(math.degrees(v)) for v in s.error.positions))
        if self.wynik.done():
            w = self.wynik.result()
            if w.status != 4 or w.result.error_code:
                raise Blad(f'regulator przerwal: {w.result.error_code} {w.result.error_string}')
            print(f'Najwieksza odchylka od trasy w ruchu {self.odchylka:.2f} st. (limit {ODCHYLKA_MAX})')
            return True
        if time.monotonic() > self.termin:
            raise Blad('przekroczony czas')
        return False

    def przerwano(self):
        if select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.readline()
            return True
        return False

    def stop(self):
        """Najpierw wszystkie polecenia, dopiero potem czekanie na odpowiedzi."""
        f = [self.k['bramka'].call_async(self.SetBool.Request(data=False)),
             self.k['trzymaj'].call_async(self.Empty.Request())]
        if self.goal is not None and self.goal.accepted:
            f.append(self.goal.cancel_goal_async())
        try:
            for x in f[:2]:
                self.odbierz(x, 2.0)
            self.czekaj(0.3)      # STOP juz dziala; ramie uspokaja sie po wiekszej predkosci
            a = self.q()
            self.czekaj(0.5)
            p = self.problem()
            if p or odleglosc(a, self.q()) > 0.1:
                raise Blad(p or 'ramie nadal sie porusza')
            print('Ramie stoi, bramka zamknieta. Napedow nie wylaczano.')
        except Exception as e:
            print(f'!!! ZATRZYMANIE NIEPOTWIERDZONE ({e}). UZYJ E-STOP, jesli ramie sie porusza.')


def pytaj(cel, aparat=False):
    if not sys.stdin.isatty():
        raise Blad('potwierdzenie tylko z terminala przy stanowisku')
    print('\nPotwierdz stan stanowiska:\n'
          ' - E-STOP jest pod reka i wiem, czy po nim ramie opadnie,\n'
          ' - w zasiegu ramienia nie ma ludzi ani przedmiotow,\n'
          + (' - aparat na J7 jest mocno dokrecony, a przewody maja luz na calej trasie,\n' if aparat else
             ' - na J7 nie ma aparatu, uchwytu ani przewodow,\n') +
          ' - panel WWW robota nie steruje i zaden inny asystent nie pracuje.')
    return input(f'Wpisz {cel}, aby wykonac: ').strip() == cel


def main(a):
    if a not in (['sprawdz'], ['wylacz'], ['aparat', 'zalozony'], ['aparat', 'zdjety']) and not (len(a) == 2 and a[0] == 'jedz' and a[1] in ('SLEEP', 'LIFT', 'TOOL', 'READY')):
        print(__doc__)
        return 2
    try:
        trasa, punkty = wczytaj()
        r = Robot()
        aparat = ZNACZNIK.exists()
        if a[0] == 'jedz':
            jedz(r, trasa, punkty, a[1], lambda c: pytaj(c, aparat), aparat)
        elif a[0] == 'aparat':
            zapisz_aparat(r, trasa, punkty, a[1], lambda c: input(f'Potwierdz stan J7, wpisz {c}: ').strip() == c)
        elif a[0] == 'wylacz':
            wylacz(r, trasa, punkty, pytaj)
        else:
            r.sprawdz_otoczenie()
            i, e = najblizszy(trasa, r.q())
            s = {v.key: v.value for v in r.dane['ramie'].status[0].values}
            print('Problem:', r.problem() or 'brak', '| aparat na J7:', 'TAK' if aparat else 'nie')
            print('Osie:', [round(v, 3) for v in r.q()], '| odleglosc od trasy', round(e, 3), 'st.')
            print('Punkt trasy', i, punkty, '| tryb', s['ctrl_mode'], '| napedy', [x.message for x in r.dane['napedy'].status])
    except (Blad, KeyboardInterrupt) as e:
        print('NIE WYKONANO:', e or 'przerwano')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
