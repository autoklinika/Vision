#!/usr/bin/env python3
"""Kalibracja: polozenie kamery Luxonis i aparatu Sony wzgledem ramienia NERO.

Plansza ChArUco lezy nieruchomo pod pozycja READY. Uruchamiac przez kalibracja.sh.

  luxonis przed|po KATALOG  zdjecie planszy z gory; ramie musi byc w SLEEP. Bez ruchu.
                            przed: obraz na zywo do ustawiania planszy, ENTER zapisuje
  seria KATALOG             13 malych ruchow wokol READY i zdjecie w kazdym miejscu
  wroc                      po zatrzymaniu serii: prosto do READY
  oblicz KATALOG [po]       wynik; bez robota i bez kamer. "po": plansza ruszyla sie przed seria,
                            uzyj koncowego obrazu Luxonis

Kazda pozycja zaczyna sie i konczy w READY, wiec zatrzymane ramie zna droge powrotna.
"""
import json, math, os, select, sys, time
from pathlib import Path
import cv2, numpy as np
import nero_ruch as n

POZYCJE = n.PROFIL / 'kalibracja-pozycje.json'
KAT_MAX = 30.0          # najwiekszy obrot osi od READY, stopnie
PREDKOSC = 4.0          # stopnie/s, z kablem USB
_M = json.loads((n.PROFIL / 'stanowisko.json').read_text())       # pomiary stanowiska, plik prywatny
SRODEK = tuple(_M['ready_piksel_luxonis'])      # miejsce na blacie pod obiektywem w READY
ODSUNIECIE_MAX = 30.0   # mm od tego miejsca
MM_NA_PX = _M['mm_na_piksel_luxonis']           # na wysokosci blatu
ZYWO = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / 'nero-na-zywo.jpg'      # w pamieci, nie na dysku
AR = cv2.aruco
SLOWNIK = AR.getPredefinedDictionary(AR.DICT_5X5_50)
PLANSZA = AR.CharucoBoard_create(5, 7, 0.0295, 0.0148, SLOWNIK)
ROGI = PLANSZA.chessboardCorners.astype(np.float64)
BLAT_Z = _M['blat_z_m']                         # blat wzgledem podstawy ramienia
WAGI = (20.0, 200.0, 3.0)  # piksele za: 1 mm wysokosci blatu, 1 st. pochylenia blatu, 1 st. odchylki osi
Blad = n.Blad


def wykryj(im):
    """Narozniki planszy: identyfikatory i piksele."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im
    zn, ident, _ = AR.detectMarkers(g, SLOWNIK)
    if ident is None:
        return np.zeros(0, int), np.zeros((0, 2))
    _, r, i = AR.interpolateCornersCharuco(zn, ident, g, PLANSZA)
    return (np.zeros(0, int), np.zeros((0, 2))) if i is None else (i.ravel(), r.reshape(-1, 2).astype(np.float64))


def rysuj(im, ident, rogi, plik, cel=None):
    im = im.copy(); g = max(1, im.shape[1] // 960)
    for (x, y) in rogi:
        cv2.circle(im, (round(x), round(y)), 4 * g, (0, 200, 0), -1)
    if cel:
        cv2.drawMarker(im, cel, (0, 0, 255), cv2.MARKER_CROSS, 60 * g, 3 * g)
    cv2.imwrite(str(plik), im if g == 1 else cv2.resize(im, None, fx=1 / g, fy=1 / g, interpolation=cv2.INTER_AREA))


# ---------- Luxonis ----------
class Luxonis:
    def __init__(self):
        import rclpy
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import CameraInfo, Image
        rclpy.init(); self.w = rclpy.create_node('vision_kalibracja_luxonis')
        self.spin, self.im, self.k, self.t = rclpy.spin_once, None, None, time.monotonic()
        self.w.create_subscription(Image, '/oak/rgb/image_raw', lambda m: setattr(self, 'im', m), qos_profile_sensor_data)
        self.w.create_subscription(CameraInfo, '/oak/rgb/camera_info', lambda m: setattr(self, 'k', m), qos_profile_sensor_data)

    def klatka(self):
        """Nastepny obraz z kamery."""
        self.im, t = None, time.monotonic()
        while self.im is None or self.k is None:
            self.spin(self.w, timeout_sec=0.1)
            if time.monotonic() - t > 15:
                raise Blad('brak obrazu z kamery Luxonis')
        m = self.im
        a = np.frombuffer(m.data, np.uint8).reshape(m.height, m.step)[:, :3 * m.width].reshape(m.height, m.width, 3)
        return np.ascontiguousarray(a[:, :, ::-1] if m.encoding == 'rgb8' else a)


def odsuniecie(ident, rogi):
    """O ile mm przesunac plansze: (w prawo, w glab). Obraz Luxonis: prawo = w glab stolu, dol = w prawo."""
    if len(ident) < 20:
        return None
    # srodek z dopasowania, bo przy zaslonietych rogach srednia by klamala
    H, _ = cv2.findHomography(ROGI[ident][:, :2], rogi)
    s = cv2.perspectiveTransform(ROGI[:, :2].mean(0).reshape(1, 1, 2), H).ravel()
    return (SRODEK[1] - s[1]) * MM_NA_PX, (SRODEK[0] - s[0]) * MM_NA_PX, s


def opis(o):
    if o is None:
        return 'NIE WIDZE CALEJ PLANSZY', (0, 0, 255)
    if math.hypot(o[0], o[1]) <= ODSUNIECIE_MAX:
        return 'DOBRZE - mozna zapisac', (0, 170, 0)
    t = [f"{abs(v):.0f} mm {p if v > 0 else m}" for v, p, m in ((o[0], 'w PRAWO', 'w LEWO'), (o[1], 'w GLAB', 'do SIEBIE')) if abs(v) >= 5]
    return 'PRZESUN ' + ', '.join(t), (0, 90, 255)


def pokaz_zywo(im, ident, rogi, o):
    """Wycinek wokol krzyza, obrocony jak stol widziany od przodu."""
    im = im.copy(); tekst, kolor = opis(o)
    for x, y in rogi:
        cv2.circle(im, (round(x), round(y)), 4, (0, 200, 0), -1)
    if o is not None and math.hypot(o[0], o[1]) > ODSUNIECIE_MAX:
        cv2.arrowedLine(im, tuple(int(v) for v in o[2]), SRODEK, kolor, 5, tipLength=0.15)
    cv2.circle(im, SRODEK, round(ODSUNIECIE_MAX / MM_NA_PX), kolor, 3)
    cv2.drawMarker(im, SRODEK, (0, 0, 255), cv2.MARKER_CROSS, 70, 3)
    wyslij_zywo(im, tekst, kolor)


def wyslij_zywo(im, tekst, kolor):
    im = cv2.rotate(im[max(0, SRODEK[1] - 430):SRODEK[1] + 430, max(0, SRODEK[0] - 380):SRODEK[0] + 480], cv2.ROTATE_90_COUNTERCLOCKWISE)
    cv2.rectangle(im, (0, 0), (im.shape[1], 62), (255, 255, 255), -1)
    cv2.putText(im, tekst, (14, 43), cv2.FONT_HERSHEY_SIMPLEX, 1.05, kolor, 3, cv2.LINE_AA)
    nowy = ZYWO.with_suffix('.nowy.jpg'); cv2.imwrite(str(nowy), im, [cv2.IMWRITE_JPEG_QUALITY, 85]); os.replace(nowy, ZYWO)


def usrednij(lux):
    """15 klatek; plansza musi lezec nieruchomo."""
    zbior, t, ile = {}, time.monotonic(), 0
    while time.monotonic() - t < 20 and ile < 15:
        im = lux.klatka(); ident, rogi = wykryj(im); ile += len(ident) >= 20
        for i, p in zip(ident, rogi):
            zbior.setdefault(int(i), []).append(p)
    ident = sorted(i for i, p in zbior.items() if len(p) >= 10)
    rogi = np.array([np.median(zbior[i], 0) for i in ident]).reshape(-1, 2)
    drgania = max([float(np.linalg.norm(np.array(zbior[i]) - np.median(zbior[i], 0), axis=1).max()) for i in ident] or [0]) * MM_NA_PX
    if drgania > 1.5:
        raise Blad(f'plansza ruszala sie podczas zapisu ({drgania:.1f} mm); powtorz krok')
    return im, ident, rogi, ile


def luxonis(etap, kat):
    lux = Luxonis()
    if etap == 'przed':
        print('Obraz na zywo. Zapis po ENTER, gdy plansza lezy dobrze.')
        try:
            while True:
                im = lux.klatka(); ident, rogi = wykryj(im); o = odsuniecie(ident, rogi)
                pokaz_zywo(im, ident, rogi, o)
                if select.select([sys.stdin], [], [], 0)[0]:
                    if not sys.stdin.readline():
                        raise Blad('zamknieto okno')
                    if o is not None and math.hypot(o[0], o[1]) <= ODSUNIECIE_MAX:
                        break
                    print('Jeszcze nie:', opis(o)[0])
        finally:
            ZYWO.unlink(missing_ok=True)
    im, ident, rogi, ile = usrednij(lux)
    nazwa = f'luxonis-{etap}'
    rysuj(im, ident, rogi, kat / (nazwa + '.jpg'), SRODEK)
    cv2.imwrite(str(kat / (nazwa + '.png')), im)
    print(json.dumps({'plik': nazwa}))
    if len(ident) < 20:
        raise Blad(f'Luxonis widzi {len(ident)} z 24 naroznikow planszy; odslon ja i powtorz krok')
    (kat / (nazwa + '.json')).write_text(json.dumps({'id': ident, 'rogi': rogi.tolist(), 'K': list(lux.k.k), 'D': list(lux.k.d), 'klatki': ile}))
    print(f'Zapisane: {len(ident)} z 24 naroznikow.' + (' Od teraz nie ruszaj planszy.' if etap == 'przed' else ''))


# ---------- ruch i zdjecia ----------
def prosta(a, b):
    k = max(1, math.ceil(n.odleglosc(a, b) / 0.4))
    return [[x + (y - x) * i / k for x, y in zip(a, b)] for i in range(k + 1)]


def wczytaj_pozycje(ready):
    p = json.loads(POZYCJE.read_text())
    for q in p:
        if len(q) != 7 or n.odleglosc(q, ready) > KAT_MAX:
            raise Blad('pozycja kalibracyjna zbyt daleko od READY')
    return p


def link7(r, q):
    from moveit_msgs.msg import RobotState
    from moveit_msgs.srv import GetPositionFK
    from sensor_msgs.msg import JointState
    z = GetPositionFK.Request(fk_link_names=['link7'], robot_state=RobotState(is_diff=True, joint_state=JointState(
        name=n.OSIE, position=[math.radians(v) for v in q])))
    z.header.frame_id = 'base_link'
    w = r.usluga(GetPositionFK, 'compute_fk', z, 5.0)
    if w.error_code.val != 1:
        raise Blad('MoveIt nie policzyl polozenia ramienia')
    p = w.pose_stamped[0].pose
    return [p.position.x, p.position.y, p.position.z, p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w]


def potwierdz():
    if not sys.stdin.isatty():
        raise Blad('potwierdzenie tylko z terminala przy stanowisku')
    print('\n - E-STOP jest pod reka, w zasiegu ramienia nie ma ludzi ani przedmiotow,\n'
          ' - kabel USB ma luz z kazdej strony i o nic nie zaczepi, plansza lezy plasko.')
    return input('Wpisz KALIBRACJA, aby wykonac: ').strip() == 'KALIBRACJA'


def przygotuj():
    trasa, punkty = n.wczytaj()
    if not n.ZNACZNIK.exists():
        raise Blad('aparat nie jest zapisany jako zalozony')
    r = n.Robot(); r.sprawdz_otoczenie()
    if (p := r.problem()):
        raise Blad(p)
    return r, trasa[punkty['READY']]


def ruch(r, cel, nazwa):
    r.czekaj(0.5)                       # podczas zdjecia telemetria nie byla odbierana
    if r.przerwano():
        raise Blad('zatrzymal operator')
    n.wykonaj(r, [r.q(), *prosta(r.q(), cel)[1:]], PREDKOSC, nazwa, lambda _c: True, aparat=True)


def odloz(kat):
    """Poprzednia seria idzie do podkatalogu; nic nie jest nadpisywane ani mieszane."""
    pliki = [p for w in ('sony-*', 'podglad-??.jpg', 'seria.json', 'luxonis-po.*', 'kalibracja.json') for p in kat.glob(w)]
    if pliki:
        cel = kat / time.strftime('poprzednia-%H%M%S', time.gmtime()); cel.mkdir()
        for p in pliki:
            p.rename(cel / p.name)
        print(f'Poprzednia seria odlozona do {cel.name}')


def seria(kat):
    import foto
    r, ready = przygotuj()
    if n.odleglosc(r.q(), ready) > n.CEL_MAX:
        raise Blad('kalibracja zaczyna sie w READY')
    pozycje = wczytaj_pozycje(ready)
    if not (kat / 'luxonis-przed.json').exists():
        raise Blad('najpierw zdjecie planszy z Luxonis, w SLEEP')
    print('Sprawdzam kolizje wszystkich ruchow')
    for q in pozycje:
        r.sprawdz_kolizje(prosta(ready, q), False, True)
    print('Ostrosc i czas migawki'); foto.ustaw(mm=16)
    nastawy = json.loads(foto.STAN.read_text())
    if not potwierdz():
        raise Blad('anulowano, nic nie wyslano')
    wynik = []
    odloz(kat)
    for i, q in enumerate(pozycje, 1):
        print(f'POZYCJA {i} z {len(pozycje)}')
        if n.odleglosc(q, ready) > n.CEL_MAX:
            ruch(r, q, f'pozycja {i}')
        r.czekaj(1.5)                   # drgania po zatrzymaniu
        a = r.q()
        im, e = foto.zrob(kat, f'sony-{i:02d}')
        r.czekaj(0.5)
        if r.przerwano():
            raise Blad('zatrzymal operator')
        if (ruszyl := n.odleglosc(a, r.q())) > 0.03:
            raise Blad(f'ramie poruszylo sie podczas zdjecia o {ruszyl:.3f} st.')
        foto.sprawdz_zoom(e, 16)
        ident, rogi = wykryj(im)
        rysuj(im, ident, rogi, kat / f'podglad-{i:02d}.jpg')
        print(json.dumps({'plik': f'podglad-{i:02d}'}), f'narozniki {len(ident)} z 24')
        if len(ident) >= 16:
            wynik.append({'q': a, 'link7': link7(r, a), 'id': ident.tolist(), 'rogi': rogi.tolist()})
        if n.odleglosc(q, ready) > n.CEL_MAX:
            ruch(r, ready, 'READY')
    if len(wynik) < 9:
        raise Blad(f'plansza dobrze widoczna tylko na {len(wynik)} zdjeciach; potrzeba 9')
    (kat / 'seria.json').write_text(json.dumps({'nastawy': nastawy, 'zdjecia': wynik}))
    print(f'Seria gotowa: {len(wynik)} dobrych zdjec, ramie w READY.')


def wroc():
    r, ready = przygotuj()
    q = r.q()
    odl = min(min(n.odleglosc(q, p) for p in prosta(ready, c)) for c in wczytaj_pozycje(ready))
    if odl > 1.0:
        raise Blad(f'ramie jest {odl:.1f} st. od drog kalibracji; nie wracam sam')
    if not potwierdz():
        raise Blad('anulowano, nic nie wyslano')
    ruch(r, ready, 'READY')


# ---------- obliczenia ----------
def mac(rv, t):
    M = np.eye(4); M[:3, :3] = cv2.Rodrigues(np.asarray(rv, float).reshape(3, 1))[0]; M[:3, 3] = np.ravel(t)
    return M


def wek(M):
    return np.r_[cv2.Rodrigues(M[:3, :3])[0].ravel(), M[:3, 3]]


def z_kwaternionu(p):
    x, y, z, w = np.array(p[3:]) / np.linalg.norm(p[3:]); M = np.eye(4); M[:3, 3] = p[:3]
    M[:3, :3] = [[1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)], [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
                 [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)]]
    return M


def dopasuj(f, x, prog=4.0):
    """Levenberg-Marquardt z waga Hubera (px), pochodne numeryczne."""
    def koszt(r):
        a = np.abs(r); return np.where(a < prog, a * a / 2, prog * (a - prog / 2)).sum()
    mu, r = 1e-3, f(x)
    for _ in range(100):
        J = np.array([(f(x + d) - r) / 1e-6 for d in np.eye(len(x)) * 1e-6]).T
        w = np.minimum(1, prog / np.maximum(np.abs(r), 1e-9))[:, None]
        H, g = J.T @ (w * J), J.T @ (w[:, 0] * r)
        while mu < 1e9:
            nx = x - np.linalg.solve(H + mu * np.diag(np.diag(H)), g); nr = f(nx)
            if koszt(nr) < koszt(r):
                break
            mu *= 5
        else:
            return x
        koniec = koszt(r) - koszt(nr) < 1e-9 * koszt(r)
        x, r, mu = nx, nr, mu / 5
        if koniec:
            return x
    return x


def _obrot(r):
    (a, b, c), (d, e, f) = np.cos(r), np.sin(r)
    return np.array([[c, -f, 0], [f, c, 0], [0, 0, 1]]) @ np.array([[b, 0, e], [0, 1, 0], [-e, 0, b]]) @ np.array([[1, 0, 0], [0, a, -d], [0, d, a]])


P = math.pi / 2         # fabryczny URDF NERO: obrot i przesuniecie kolejnych osi
PRZEGUBY = [mac([0, 0, 0], t) for t in ((0, 0, .138), (0, 0, 0), (0, -.31, 0), (0, 0, 0), (0, -.27001, 0), (0, 0, 0), (0, -.0235, 0))]
for _m, _r in zip(PRZEGUBY, ((0, 0, 0), (P, 2 * P, 0), (-P, 0, 2 * P), (-P, 0, 2 * P), (P, -P, 0), (P, -P, 0), (P, 0, 0))):
    _m[:3, :3] = _obrot(np.array(_r))


def fk(q):
    """Polozenie link7 w ukladzie ramienia; osie w stopniach."""
    T = np.eye(4)
    for a, m in zip(np.radians(q), PRZEGUBY):
        c, s = math.cos(a), math.sin(a)
        T = T @ m @ np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])
    return T


def policz(zdjecia, lux, rozmiar=(6000, 4000), kontrola=True):
    """Reka-oko (OpenCV), potem wspolne dopasowanie zdjec i stalych odchylek zer J2-J6. Metry.

    J1 i J7 nie da sie odroznic od obrotu planszy i mocowania aparatu. Nastaw robota nie zmieniamy.
    """
    Q = np.array([z['q'] for z in zdjecia]); A = [fk(q) for q in Q]
    if max(np.linalg.norm(a[:3, 3] - z['link7'][:3]) for a, z in zip(A, zdjecia)) > 1e-5:
        raise Blad('model ramienia niezgodny z MoveIt')
    ob = [ROGI[z['id']] for z in zdjecia]; px = [np.array(z['rogi']) for z in zdjecia]
    K0 = np.array([[4085., 0, rozmiar[0] / 2 - .5], [0, 4085., rozmiar[1] / 2 - .5], [0, 0, 1]])
    _, K, D, rv, tv = cv2.calibrateCamera([o.astype('float32') for o in ob], [p.astype('float32') for p in px], rozmiar, K0, None,
        flags=cv2.CALIB_USE_INTRINSIC_GUESS | cv2.CALIB_FIX_K3 | cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_ASPECT_RATIO)
    R, t = cv2.calibrateHandEye([a[:3, :3] for a in A], [a[:3, 3] for a in A], [cv2.Rodrigues(x)[0] for x in rv], list(tv),
                                method=cv2.CALIB_HAND_EYE_PARK)
    X = np.eye(4); X[:3, :3] = R; X[:3, 3] = t.ravel()
    B = A[0] @ X @ mac(rv[0], tv[0])
    sr = np.r_[ROGI.mean(0), 1]
    def reszty(p):
        X, B = mac(p[:3], p[3:6]), mac(p[6:9], p[9:12]); dq = np.r_[0, p[17:22], 0]; k = np.array([[p[12] * 4000, 0, p[13] * 3000], [0, p[12] * 4000, p[14] * 2000], [0, 0, 1]])
        return np.concatenate([(cv2.projectPoints(o, *(lambda S: (cv2.Rodrigues(S[:3, :3])[0], S[:3, 3]))(np.linalg.inv(fk(q + dq) @ X) @ B), k,
                                np.array([p[15], p[16], 0, 0]))[0].reshape(-1, 2) - u).ravel() for q, o, u in zip(Q, ob, px)] 
                              + [[((B @ sr)[2] - BLAT_Z) * 1000 * WAGI[0]], np.degrees(B[:2, 2]) * WAGI[1], p[17:22] * WAGI[2]])
    p0 = np.r_[wek(X), wek(B), K[0, 0] / 4000, K[0, 2] / 3000, K[1, 2] / 2000, D.ravel()[:2], np.zeros(5)]
    x = dopasuj(reszty, p0); r = reszty(x)[:-8]; dq = np.r_[0, x[17:22], 0]; A = [fk(q + dq) for q in Q]
    X, B = mac(x[:3], x[3:6]), mac(x[6:9], x[9:12])
    K = np.array([[x[12] * 4000, 0, x[13] * 3000], [0, x[12] * 4000, x[14] * 2000], [0, 0, 1]]); D = np.array([x[15], x[16], 0, 0.])
    # Blad w mm: gdzie kazde zdjecie osobno widzi srodek planszy w ukladzie ramienia.
    s = np.r_[ROGI.mean(0), 1]
    def blad(z, w):
        _, r1, t1 = cv2.solvePnP(ROGI[z['id']], np.array(z['rogi']), w['K'], w['D'])
        return (fk(np.array(z['q']) + w['dq']) @ w['X'] @ mac(r1, t1) @ s - w['B'] @ s)[:3] * 1000
    w = {'X': X, 'B': B, 'K': K, 'D': D, 'dq': dq}
    if not kontrola:
        return w
    # Kazde zdjecie sprawdzone kalibracja policzona bez niego: uczciwa miara celnosci.
    bledy = [blad(z, policz([y for y in zdjecia if y is not z], lux, rozmiar, False)) for z in zdjecia]
    KL = np.array(lux['K']).reshape(3, 3); ol, ul = ROGI[lux['id']], np.array(lux['rogi'])
    _, r1, t1 = cv2.solvePnP(ol, ul, KL, np.array(lux['D'], float)); r1, t1 = cv2.solvePnPRefineLM(ol, ul, KL, np.array(lux['D'], float), r1, t1)
    L = B @ np.linalg.inv(mac(r1, t1))
    lu = cv2.projectPoints(ol, r1, t1, KL, np.array(lux['D'], float))[0].reshape(-1, 2) - ul
    return {**w, 'L': L, 'bledy': np.array(bledy), 'px': float(np.sqrt(np.mean(np.sum(r.reshape(-1, 2)**2, 1)))),
            'px_lux': float(np.sqrt(np.mean(np.sum(lu**2, 1))))}


def oblicz(kat, koncowy=False):
    brak = [p for p in ('luxonis-przed.json', 'seria.json', 'luxonis-po.json') if not (kat / p).exists()]
    if brak:
        raise Blad(f'brakuje: {brak}')
    przed, po, ser = (json.loads((kat / p).read_text()) for p in ('luxonis-przed.json', 'luxonis-po.json', 'seria.json'))
    a, b = (dict(zip(x['id'], map(np.array, x['rogi']))) for x in (przed, po)); wsp = a.keys() & b.keys()
    ruszona = float(np.median([np.linalg.norm(a[i] - b[i]) for i in wsp])) * MM_NA_PX
    print(f'Plansza miedzy pierwszym a ostatnim zdjeciem Luxonis: {ruszona:.2f} mm')
    if ruszona > 0.5 and not koncowy:
        raise Blad('plansza zostala poruszona; powtorz kalibracje')
    w = policz(ser['zdjecia'], po if koncowy else przed)
    poz = np.linalg.norm(w['bledy'][:, :2], axis=1); wys = np.abs(w['bledy'][:, 2])
    print(f"Zdjecia {len(poz)}, dopasowanie Sony {w['px']:.1f} px, Luxonis {w['px_lux']:.2f} px, ogniskowa {w['K'][0, 0] * 23.5 / 6000:.1f} mm")
    print('Odchylki zer J2-J6 [st.]:', w['dq'][1:6].round(2).tolist(), '(tylko w obliczeniach)')
    print(f'Na zdjeciach nieuzytych do dopasowania: mediana {np.median(poz):.1f} mm, najgorzej {poz.max():.1f} mm; wysokosc najgorzej {wys.max():.1f} mm')
    stan = 'DOBRA' if np.median(poz) < 2 and poz.max() < 4 and wys.max() < 4 and w['px_lux'] < 1 else 'DO SPRAWDZENIA'
    (kat / 'kalibracja.json').write_text(json.dumps({
        'data': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'stan': stan, 'jednostka': 'm', 'base_z_luxonis': w['L'].tolist(),
        'link7_z_sony16': w['X'].tolist(), 'base_z_planszy': w['B'].tolist(), 'odchylki_osi_st': w['dq'].tolist(), 'luxonis': 'po' if koncowy else 'przed', 'sony16_K': w['K'].tolist(), 'sony16_D': w['D'].tolist(),
        'bledy_mm': w['bledy'].round(2).tolist(), 'sony_px': w['px'], 'luxonis_px': w['px_lux']}, indent=1))
    print(f'KALIBRACJA {stan}. Potrzebny jeszcze sprawdzian z plansza w innym miejscu.')


def main(a):
    try:
        koncowy = len(a) == 3 and a[0] == 'oblicz' and a[2] == 'po'
        a = a[:2] if koncowy else a
        kat = Path(a[-1])
        if len(a) == 3 and a[0] == 'luxonis' and a[1] in ('przed', 'po') or len(a) == 2 and a[0] in ('seria', 'oblicz'):
            kat.mkdir(parents=True, exist_ok=True)
            luxonis(a[1], kat) if a[0] == 'luxonis' else seria(kat) if a[0] == 'seria' else oblicz(kat, koncowy)
        elif a == ['wroc']:
            wroc()
        else:
            print(__doc__); return 2
    except KeyboardInterrupt:
        print('NIE WYKONANO: przerwano'); return 1
    except RuntimeError as e:           # nero_ruch.Blad i foto.Blad
        print('NIE WYKONANO:', e); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
