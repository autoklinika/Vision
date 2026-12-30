#!/usr/bin/env python3
"""Zdjecie z A6100 przez USB. Pokretlo na M; reszte ustawia program.

  foto.py ustaw            autofokus i blokada ostrosci, potem dobor czasu migawki (OpenCV)
  foto.py podglad KATALOG  maly obraz na zywo, do ustawienia ECU w kadrze
  foto.py ujecie MM KATALOG  calosc: zoom 16 albo 50 mm przez Bluetooth, ostrosc, czas, zdjecie
  foto.py zdjecie KATALOG  zdjecie RAW+JPEG z ustalonymi nastawami i kontrola plikow

ISO, przyslona i balans bieli sa stale. Zmienia sie tylko czas, bo aparat i plytka stoja.
Nie porusza ramieniem.
"""
import json, os, re, subprocess, sys, tempfile, time
from fractions import Fraction
from pathlib import Path
import cv2, numpy as np
from PIL import Image

GP = Path(__file__).resolve().parent / 'gphoto2.sh'
ZOOM = '/srv/vision-data/tools/sony-af-prototype/scripts/audit'       # sprawdzony modul zoomu BLE
STAN = Path(__file__).resolve().parent / 'foto-stan.log'      # *.log nie trafia do Git
USTAW, OBRAZ = '/main/capturesettings/', '/main/imgsettings/'
ISO, PRZYSLONA, BALANS = '100', 'f/8', 'Daylight'
JASNOSC = 0.55          # 99. percentyl jasnosci liniowej: jasne elementy bez przepalenia
CZAS_MIN, CZAS_MAX = 1 / 500, 2.0
PRZEPALONE = 0.005      # najwyzej 0,5 % pikseli


class Blad(RuntimeError):
    pass


def gp(*a, limit=60):
    # Bez wejscia: gphoto2 nie moze o nic pytac ani przejac ENTER, ktory zatrzymuje ramie.
    try:
        r = subprocess.run([str(GP), *a], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise Blad(f'aparat nie odpowiedzial przez {limit} s') from None
    if r.returncode or '*** Error' in r.stdout + r.stderr or 'ERROR' in r.stderr:
        raise Blad('aparat: ' + ((r.stderr + r.stdout).strip().splitlines() or ['brak odpowiedzi'])[0])
    return r.stdout


def czytaj(*nazwy):
    out = gp(*[x for n in nazwy for x in ('--get-config', n)])
    return re.findall(r'^Current: (.*)$', out, re.M), re.findall(r'^Choice: \d+ (.*)$', out, re.M)


def sekundy(s):
    try:
        return float(Fraction(s))
    except (ValueError, ZeroDivisionError):
        return None


def nastaw(**k):
    """Ustawia i sprawdza odczytem; samo przyjecie polecenia nie wystarcza."""
    sciezki = {n: (OBRAZ if n in ('iso', 'whitebalance') else USTAW) + n.replace('_', '-') for n in k}
    gp(*[x for n, v in k.items() for x in ('--set-config', f'{sciezki[n]}={v}')])
    for _ in range(4):
        time.sleep(0.5)
        jest, _w = czytaj(*sciezki.values())
        zle = {n: j for (n, v), j in zip(k.items(), jest) if j != v and (sekundy(j) is None or sekundy(j) != sekundy(v))}
        if not zle:
            return
    raise Blad(f'aparat nie przyjal: {zle}')


def zrob(katalog, nazwa):
    katalog = Path(katalog)
    if list(katalog.glob(nazwa + '.*')):
        raise Blad(f'zdjecie {nazwa} juz istnieje')
    gp('--keep', '--filename', str(katalog / (nazwa + '.%C')), '--capture-image-and-download', '--wait-event-and-download=1s')
    j, a = katalog / (nazwa + '.jpg'), katalog / (nazwa + '.arw')
    if not j.is_file() or not a.is_file() or a.stat().st_size < 10**7 or a.read_bytes()[:4] != b'II*\0':
        raise Blad('niepelna para RAW+JPEG')
    # Obiektyw w dol: aparat zgaduje orientacje w EXIF. Zawsze uklad matrycy, jak RAW.
    im = cv2.imread(str(j), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    if im is None or im.shape[:2] != (4000, 6000):
        raise Blad('uszkodzony JPEG')
    return im, Image.open(j)._getexif()


def ocena(im):
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    lin = ((g / 255.0 + 0.055) / 1.055) ** 2.4
    return {'jasnosc': float(np.percentile(lin, 99)), 'przepalone': float((im.max(axis=2) >= 254).mean()),
            'ostrosc': float(cv2.Laplacian(g, cv2.CV_64F).var())}


def tryb_m():
    (t,), _ = czytaj(USTAW + 'expprogram')
    if t != 'M':
        raise Blad(f'pokretlo aparatu jest na {t}; ustaw M')


def autofokus(pole='Center'):
    """Jeden autofokus na srodku, potem blokada: kolejne zdjecia maja te sama ostrosc."""
    nastaw(focusmode='Automatic', focusarea=pole)
    odczyt = ['--wait-event=500ms', '--get-config', '/main/other/d213'] * 5
    for _ in range(3):                  # pojedyncze chybienie zdarza sie przy dobrej scenie
        out = gp('--set-config', '/main/actions/autofocus=1', *odczyt, '--set-config', '/main/actions/autofocus=0')
        stan = (re.findall(r'^Current: (\d+)$', out, re.M) or ['?'])[-1]
        if stan == '2':
            break
    if stan == '3':
        raise Blad('autofokus nie ma na czym zlapac ostrosci: za maly kontrast w srodku kadru, za ciemno albo za blisko (min. 25-30 cm)')
    if stan != '2':
        raise Blad(f'autofokus nie potwierdzil ostrosci (stan {stan})')
    nastaw(focusmode='Manual')


def zoom(mm):
    """Zoom do konca zakresu. Tylko 16 i 50 mm sa powtarzalne; wynik sprawdza EXIF zdjecia."""
    kierunek = {16: 'WIDE', 50: 'TELE'}[mm]
    adresy = re.findall(r'Device (\S+) ILCE-6100A', subprocess.run(['bluetoothctl', 'devices'], capture_output=True, text=True, timeout=10).stdout)
    if len(adresy) != 1:
        raise Blad('aparat nie jest sparowany przez Bluetooth')
    sys.path.insert(0, ZOOM)
    import sony_zoom_af_test as ble
    b, powod = None, ''
    for _ in range(3):
        try:
            subprocess.run(['bluetoothctl', '--timeout', '12', 'connect', adresy[0]], capture_output=True, timeout=20)
            time.sleep(1)
            b = ble.BLE()
            break
        except Exception as e:          # polaczenie bywa gotowe dopiero po chwili
            powod = str(e) or type(e).__name__
    if b is None:
        raise Blad(f'brak polaczenia Bluetooth z aparatem ({powod}); sprawdz, czy aparat jest wlaczony')
    try:
        for _ in range(5):
            if (w := ble.pulse(b.write, kierunek, 1, b.pause))['status'] != 'PASS':
                raise Blad(f"zoom przerwany: {w.get('error') or w.get('release_error')}")
            b.pause(0.25)
        b.pause(1)
    finally:
        b.close()


def sprawdz_zoom(e, mm):
    if mm and abs(float(e[37386]) - mm) > 0.5:
        raise Blad(f'zoom jest na {float(e[37386]):.0f} mm, a mial byc {mm} mm')


def ustaw(pole='Center', mm=None):
    tryb_m()
    nastaw(iso=ISO, f_number=PRZYSLONA, whitebalance=BALANS)
    _, w = czytaj(USTAW + 'shutterspeed')
    czasy = sorted({sekundy(x): x for x in w if sekundy(x) and CZAS_MIN <= sekundy(x) <= CZAS_MAX}.items())
    czas = min(czasy, key=lambda c: abs(c[0] - 1 / 8))
    nastaw(shutterspeed=czas[1])        # podglad w M pokazuje jasnosc nastaw; po ciemku autofokus nie trafia
    try:
        autofokus(pole)
    except Blad as e:                   # gladka obudowa w srodku kadru
        if pole != 'Center':
            raise
        print(f'{e}; probuje na calym kadrze')
        autofokus('Wide')
    with tempfile.TemporaryDirectory() as d:
        for i in range(6):
            nastaw(shutterspeed=czas[1])
            im, e = zrob(d, f'p{i}')
            sprawdz_zoom(e, mm)
            o = ocena(im)
            print(f"  proba {i + 1}: {czas[1]} s, jasnosc {o['jasnosc']:.2f}, przepalone {o['przepalone']:.2%}")
            cel = czas[0] * (0.4 if o['przepalone'] > 5 * PRZEPALONE else min(8, JASNOSC / max(o['jasnosc'], 1e-3)))
            if o['przepalone'] > PRZEPALONE:
                cel = min(cel, czas[0] * 0.75)
            nowy = min(czasy, key=lambda c: abs(np.log(c[0] / cel)))
            if nowy == czas:
                if o['jasnosc'] < JASNOSC / 2:
                    raise Blad('za ciemno nawet przy najdluzszym czasie; wlacz lampe')
                stan = {'czas': czas[1], 'iso': ISO, 'przyslona': PRZYSLONA, 'balans': BALANS, **o}
                STAN.write_text(json.dumps(stan))
                print('USTAWIONE:', stan)
                return
            czas = nowy
    raise Blad('nie udalo sie dobrac czasu; swiatlo sie zmienia?')


def podglad(katalog):
    tryb_m()
    nastaw(iso=ISO, f_number=PRZYSLONA, whitebalance=BALANS, shutterspeed='1/8')
    Path(katalog).mkdir(parents=True, exist_ok=True)
    nazwa = 'podglad-' + time.strftime('%H%M%S', time.gmtime())
    with tempfile.TemporaryDirectory() as d:
        gp('--filename', f'{d}/p.jpg', '--capture-preview')
        plik, = Path(d).glob('*.jpg')
        (Path(katalog) / (nazwa + '.jpg')).write_bytes(plik.read_bytes())
    print(json.dumps({'plik': nazwa}))


def zdjecie(katalog, mm=None):
    if not STAN.exists():
        raise Blad('najpierw: foto.py ustaw')
    s = json.loads(STAN.read_text())
    tryb_m()
    nastaw(iso=s['iso'], f_number=s['przyslona'], whitebalance=s['balans'], shutterspeed=s['czas'])
    if czytaj(USTAW + 'focusmode')[0] != ['Manual']:
        raise Blad('ostrosc nie jest zablokowana; powtorz: foto.py ustaw')
    Path(katalog).mkdir(parents=True, exist_ok=True)
    nazwa = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + (f'-{mm}mm' if mm else '')
    im, e = zrob(katalog, nazwa)
    sprawdz_zoom(e, mm)
    o = ocena(im)
    uwagi = [t for t, w in (('przepalone', o['przepalone'] > 2 * PRZEPALONE), ('zmienilo sie swiatlo', not 0.7 < o['jasnosc'] / s['jasnosc'] < 1.4),
                            ('nieostre', o['ostrosc'] < 0.6 * s['ostrosc'])) if w]
    print(json.dumps({'plik': nazwa, 'ogniskowa_mm': float(e[37386]), **o, 'uwagi': uwagi}, ensure_ascii=False))
    return 0 if not uwagi else 3


def ujecie(mm, katalog):
    tryb_m()
    print(f'Zoom {mm} mm przez Bluetooth')
    zoom(mm)
    try:
        ustaw(mm=mm)
        return zdjecie(katalog, mm)
    finally:
        if mm != 16:                    # obiektyw schowany, zanim ramie ruszy
            print('Zoom wraca na 16 mm')
            zoom(16)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['ustaw']:
            ustaw()
        elif len(sys.argv) == 4 and sys.argv[1] == 'ujecie' and sys.argv[2] in ('16', '50'):
            sys.exit(ujecie(int(sys.argv[2]), sys.argv[3]))
        elif len(sys.argv) == 3 and sys.argv[1] == 'podglad':
            podglad(sys.argv[2])
        elif len(sys.argv) == 3 and sys.argv[1] == 'zdjecie':
            sys.exit(zdjecie(sys.argv[2]))
        else:
            print(__doc__); sys.exit(2)
    except (Blad, subprocess.TimeoutExpired) as e:
        print('NIE WYKONANO:', e); sys.exit(1)
