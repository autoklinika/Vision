#!/usr/bin/env python3
"""Dojazd aparatem nad cel wskazany przez Luxonis i pomiar celnosci. Uruchamiac przez kalibracja.sh cel.

  znajdz KATALOG  obraz na zywo; ENTER zapisuje srodek planszy jako cel (ramie w TOOL albo SLEEP)
  nadcel KATALOG  READY -> nad cel, obiektyw pionowo w dol, na wysokosci READY
  pomiar KATALOG  zdjecie i odleglosc srodka planszy od osi obiektywu; bez ruchu
  wroc KATALOG    znad celu albo z drogi do niego prosto do READY
  ocena KATALOG   zestawienie pomiarow
"""
import json, math, select, sys, time
from pathlib import Path
import cv2, numpy as np
import kalibracja as k
import nero_ruch as n

AKTYWNA = n.PROFIL / 'kalibracja.json'
OBSZAR = ((-100, 100), (-20, 100))      # mm od punktu pod READY: w prawo, w glab
KAT_MAX = 44.0          # najwiekszy obrot osi od READY, stopnie
ZAPAS = 1.5             # stopnie; dodatkowy zapas kolizji na J1, J2, J4
PREDKOSC = 5.0          # stopnie/s
NIZEJ_MAX = 0.03        # m; o tyle nizej niz w READY moze zejsc aparat po drodze
LIMITY = np.degrees([(-2.70526, 2.70526), (-1.74, 1.74), (-2.75, 2.75), (-1.01, 2.14), (-2.75, 2.75), (-.7330, .8726), (-1.5707, 1.5707)])
SRODEK = np.r_[k.ROGI.mean(0), 1]
Blad = n.Blad


class Kalibracja:
    def __init__(self):
        if not AKTYWNA.exists():
            raise Blad('brak aktywnej kalibracji')
        d = json.loads(AKTYWNA.read_text())
        self.L, self.X, self.dq = (np.array(d[x]) for x in ('base_z_luxonis', 'link7_z_sony16', 'odchylki_osi_st'))
        self.K, self.D = np.array(d['sony16_K']), np.array(d['sony16_D'])

    def aparat(self, q):
        """Prawdziwe polozenie aparatu przy odczycie osi q."""
        return k.fk(np.array(q) + self.dq) @ self.X


def nad_punkt(kal, punkt, ready):
    """Osie, przy ktorych obiektyw patrzy pionowo na punkt z wysokosci READY, najblizej READY."""
    q0 = np.array(ready); S0 = kal.aparat(q0); dol = np.array([0, 0, -1.])
    x = S0[:3, 0] - dol * (S0[:3, 0] @ dol); x /= np.linalg.norm(x)
    R = np.c_[x, np.cross(dol, x), dol]; C = np.array([punkt[0], punkt[1], S0[2, 3]])
    def f(q):
        S = kal.aparat(q); E = S[:3, :3].T @ R
        return np.r_[(S[:3, 3] - C) * 10, np.array([E[2, 1] - E[1, 2], E[0, 2] - E[2, 0], E[1, 0] - E[0, 1]]) * 2, (q - q0) * 2e-4]
    q = q0.copy()
    for _ in range(80):
        e = f(q); J = np.array([(f(q + d) - e) / 1e-4 for d in np.eye(7) * 1e-4]).T
        q = np.clip(q - np.linalg.solve(J.T @ J + 1e-9 * np.eye(7), J.T @ e), LIMITY[:, 0] + 4, LIMITY[:, 1] - 3)
    S = kal.aparat(q)
    if np.linalg.norm(S[:3, 3] - C) > 0.001 or S[2, 2] > -math.cos(math.radians(0.3)):
        raise Blad('ramie nie dosiegnie tego miejsca z obiektywem pionowo; przesun cel blizej srodka')
    if n.odleglosc(q, q0) > KAT_MAX:
        raise Blad(f'cel wymaga obrotu osi o {n.odleglosc(q, q0):.0f} st., dozwolone {KAT_MAX:.0f}; przesun cel blizej srodka')
    droga = k.prosta(list(q0), q.tolist())
    if min(kal.aparat(p)[2, 3] for p in droga) < S0[2, 3] - NIZEJ_MAX:
        raise Blad('po drodze aparat zszedlby za nisko')
    return q.tolist()


# ---------- Luxonis ----------
def polozenie(ident, rogi):
    """O ile mm plansza lezy od punktu pod READY: (w prawo, w glab)."""
    o = k.odsuniecie(ident, rogi)
    return None if o is None else (-o[0], -o[1], o[2])


def w_obszarze(o):
    return o is not None and all(a <= v <= b for v, (a, b) in zip(o, OBSZAR))


def pokaz_zywo(im, ident, rogi, o):
    im = im.copy(); dobrze = w_obszarze(o)
    kolor = (0, 170, 0) if dobrze else (0, 90, 255)
    tekst = 'NIE WIDZE CALEJ PLANSZY' if o is None else f"{abs(o[0]):.0f} mm w {'PRAWO' if o[0] > 0 else 'LEWO'}, {abs(o[1]):.0f} mm " \
            f"{'w GLAB' if o[1] > 0 else 'do SIEBIE'}" + ('  - DOBRZE' if dobrze else '  - POZA ZASIEGIEM')
    for x, y in rogi:
        cv2.circle(im, (round(x), round(y)), 4, (0, 200, 0), -1)
    sx, sy = k.SRODEK; m = k.MM_NA_PX          # obraz: prawo = w glab, dol = w prawo
    cv2.rectangle(im, (round(sx + OBSZAR[1][0] / m), round(sy + OBSZAR[0][0] / m)), (round(sx + OBSZAR[1][1] / m), round(sy + OBSZAR[0][1] / m)), kolor, 3)
    if o is not None:
        cv2.drawMarker(im, tuple(round(v) for v in o[2]), (0, 0, 255), cv2.MARKER_CROSS, 60, 4)
    k.wyslij_zywo(im, tekst, kolor)


def znajdz(kat):
    trasa, punkty = n.wczytaj(); kal = Kalibracja(); lux = k.Luxonis()
    print('Obraz na zywo. Czerwony krzyz (srodek planszy) ma byc w ramce. ENTER zapisuje.')
    try:
        while True:
            im = lux.klatka(); ident, rogi = k.wykryj(im); o = polozenie(ident, rogi); pokaz_zywo(im, ident, rogi, o)
            if select.select([sys.stdin], [], [], 0)[0]:
                if not sys.stdin.readline():
                    raise Blad('zamknieto okno')
                if w_obszarze(o):
                    break
                print('Jeszcze nie: srodek planszy poza ramka albo plansza zaslonieta')
    finally:
        k.ZYWO.unlink(missing_ok=True)
    im, ident, rogi, ile = k.usrednij(lux)
    if len(ident) < 20:
        raise Blad('plansza zaslonieta podczas zapisu; powtorz krok')
    o = polozenie(ident, rogi)
    K = np.array(lux.k.k).reshape(3, 3)
    _, r, t = cv2.solvePnP(k.ROGI[ident], rogi, K, np.array(lux.k.d)); r, t = cv2.solvePnPRefineLM(k.ROGI[ident], rogi, K, np.array(lux.k.d), r, t)
    punkt = (kal.L @ k.mac(r, t) @ SRODEK)[:3]
    q = nad_punkt(kal, punkt, trasa[punkty['READY']])
    (kat / 'cel.json').write_text(json.dumps({'punkt': punkt.tolist(), 'q': q, 'czas': time.time(), 'prawo_glab_mm': [o[0], o[1]],
        'luxonis': {'id': list(map(int, ident)), 'rogi': rogi.tolist(), 'K': list(lux.k.k), 'D': list(lux.k.d)}}))
    k.rysuj(im, ident, rogi, kat / 'cel.jpg', tuple(round(v) for v in o[2]))
    print(json.dumps({'plik': 'cel'}))
    print(f"Cel zapisany: {o[0]:+.0f} mm w prawo, {o[1]:+.0f} mm w glab od READY. Najwiekszy obrot osi {n.odleglosc(q, trasa[punkty['READY']]):.0f} st. Nie ruszaj planszy.")


# ---------- ruch ----------
def wczytaj_cel(kat, ready):
    if not (kat / 'cel.json').exists():
        raise Blad('najpierw wskaz cel')
    c = json.loads((kat / 'cel.json').read_text())
    if len(c['q']) != 7 or n.odleglosc(c['q'], ready) > KAT_MAX:
        raise Blad('zapisany cel jest poza zasiegiem')
    return c


def potwierdz():
    if not sys.stdin.isatty():
        raise Blad('potwierdzenie tylko z terminala przy stanowisku')
    print('\n - E-STOP jest pod reka, w zasiegu ramienia nie ma ludzi ani przedmiotow,\n - aparat jest dokrecony, kabel USB odlaczony.')
    return input('Wpisz CEL, aby wykonac: ').strip() == 'CEL'


def sprawdz_droge(r, kal, droga):
    """Model kolizji zaklada idealne zera osi: droga musi byc wolna dla osi z modelu, z poprawka i z zapasem."""
    warianty = []
    for baza in (np.zeros(7), kal.dq):
        for j, z in ((0, 0), (0, ZAPAS), (0, -ZAPAS), (1, ZAPAS), (1, -ZAPAS), (3, ZAPAS), (3, -ZAPAS)):
            warianty += [(np.array(p) + baza + np.eye(7)[j] * z).tolist() for p in droga]
    r.sprawdz_kolizje(warianty, False, True)


def nadcel(kat):
    r, ready = k.przygotuj(); c = wczytaj_cel(kat, ready); kal = Kalibracja()
    if n.odleglosc(r.q(), ready) > n.CEL_MAX:
        raise Blad('dojazd nad cel zaczyna sie w READY')
    # Osie liczone ze wskazanego punktu, a nie brane na slepo z pliku.
    q = nad_punkt(kal, c['punkt'], ready)
    if n.odleglosc(q, c['q']) > 0.01:
        raise Blad('cel policzono inna kalibracja; wskaz go ponownie')
    print('Sprawdzam droge z zapasem'); sprawdz_droge(r, kal, k.prosta(ready, q))
    if not potwierdz():
        raise Blad('anulowano, nic nie wyslano')
    jedz(r, q, 'cel')


def jedz(r, q, nazwa):
    r.czekaj(0.5)
    if r.przerwano():
        raise Blad('zatrzymal operator')
    n.wykonaj(r, [r.q(), *k.prosta(r.q(), q)[1:]], PREDKOSC, nazwa, lambda _c: True, aparat=True)


def wroc(kat):
    r, ready = k.przygotuj(); c = wczytaj_cel(kat, ready); q = r.q()
    odl = min(n.odleglosc(q, p) for p in k.prosta(ready, c['q']))
    if odl > 1.0:
        raise Blad(f'ramie jest {odl:.1f} st. od drogi do celu; nie wracam sam')
    sprawdz_droge(r, Kalibracja(), k.prosta(q, ready))
    if not potwierdz():
        raise Blad('anulowano, nic nie wyslano')
    jedz(r, ready, 'READY')


# ---------- pomiar ----------
def pomiar(kat):
    import foto
    r, ready = k.przygotuj(); c = wczytaj_cel(kat, ready); kal = Kalibracja()
    if n.odleglosc(r.q(), c['q']) > n.CEL_MAX:
        raise Blad('ramie nie stoi nad celem')
    foto.ustaw(mm=16)
    r.czekaj(0.5); q = r.q(); nazwa = 'cel-' + time.strftime('%H%M%S', time.gmtime())
    im, e = foto.zrob(kat, nazwa); foto.sprawdz_zoom(e, 16)
    ident, rogi = k.wykryj(im); h, w = im.shape[:2]
    k.rysuj(im, ident, rogi, kat / f'podglad-{nazwa}.jpg', (round(kal.K[0, 2]), round(kal.K[1, 2])))
    print(json.dumps({'plik': f'podglad-{nazwa}'}))
    if len(ident) < 16:
        raise Blad(f'aparat widzi tylko {len(ident)} z 24 naroznikow')
    _, rv, t = cv2.solvePnP(k.ROGI[ident], rogi, kal.K, kal.D)
    s = (k.mac(rv, t) @ SRODEK)[:3]                       # srodek planszy w ukladzie aparatu
    v = kal.aparat(q)[:3, :3] @ np.array([s[0], s[1], 0])  # od osi obiektywu do srodka planszy
    glab, prawo = -v[0] * 1000, v[1] * 1000; blad = math.hypot(s[0], s[1]) * 1000
    plik = kat / 'pomiary.json'; p = json.loads(plik.read_text()) if plik.exists() else []
    p.append({'nazwa': nazwa, 'q': q, 'id': ident.tolist(), 'rogi': rogi.tolist(), 'cel': c, 'blad_mm': blad, 'chybienie_prawo_glab_mm': [-prawo, -glab],
              'wysokosc_mm': s[2] * 1000})
    plik.write_text(json.dumps(p))
    print(f"CELNOSC: {blad:.1f} mm od srodka planszy (aparat za daleko o {-prawo:+.1f} mm w prawo i {-glab:+.1f} mm w glab), odleglosc {s[2] * 1000:.0f} mm")


def ocena(kat):
    if not (kat / 'pomiary.json').exists():
        raise Blad('nie ma jeszcze pomiarow')
    p = json.loads((kat / 'pomiary.json').read_text())
    for x in p:
        print(f"  cel {x['cel']['prawo_glab_mm'][0]:+4.0f} mm w prawo, {x['cel']['prawo_glab_mm'][1]:+4.0f} mm w glab: blad {x['blad_mm']:.1f} mm")
    b = [x['blad_mm'] for x in p]
    print(f"POMIARY: {len(p)}, najgorszy {max(b):.1f} mm. " + ('Ponizej 3 mm.' if max(b) < 3 else 'Powyzej 3 mm, kalibracja do poprawy.'))


def main(a):
    kroki = {'znajdz': znajdz, 'nadcel': nadcel, 'wroc': wroc, 'pomiar': pomiar, 'ocena': ocena}
    if len(a) != 2 or a[0] not in kroki:
        print(__doc__)
        return 2
    try:
        kat = Path(a[1]); kat.mkdir(parents=True, exist_ok=True); kroki[a[0]](kat)
    except KeyboardInterrupt:
        print('NIE WYKONANO: przerwano'); return 1
    except RuntimeError as e:
        print('NIE WYKONANO:', e); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
