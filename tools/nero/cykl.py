#!/usr/bin/env python3
"""Okno operatora: pelny cykl NERO ze zdjeciami, krok po kroku.

Nie steruje robotem samo. Kazdy ruch wykonuje nero_ruch.py (przez start.sh), zdjecia robi foto.py.
Okno wpisuje za operatora potwierdzenie dopiero po zaznaczeniu pola i nacisnieciu przycisku.
STOP wysyla ENTER do programu ruchu: zatrzymanie i utrzymanie pozycji. To nie jest E-STOP.
"""
import json, os, pty, re, signal, subprocess, sys, time
from collections import namedtuple
from pathlib import Path
import gi
gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk
import nero_ruch as n

T = Path(__file__).resolve().parent
SESJE = Path('/srv/vision-data/vision/sessions')
SONY = '054c:0f0d'
Krok = namedtuple('Krok', 'rodzaj arg tytul opis przycisk pole', defaults=(None,))
WOLNE = 'E-STOP mam pod ręką, w zasięgu ramienia nie ma ludzi ani przedmiotów, panel WWW robota nie steruje'
BEZ = WOLNE + ', na J7 nie ma aparatu ani przewodów'
Z = WOLNE + ', aparat jest mocno dokręcony, kabel USB odłączony'
KROKI = [
    Krok('sprawdz', '', 'Sprawdź robota', 'Tylko odczyt: pozycja, napędy, błędy. Bez ruchu.', 'Sprawdź'),
    Krok('jedz', 'LIFT', 'SLEEP → LIFT', 'Ramię włączy napędy i powoli podniesie się znad blatu.', 'Jedź do LIFT', BEZ),
    Krok('jedz', 'TOOL', 'LIFT → TOOL', 'Dojazd do miejsca zakładania aparatu.', 'Jedź do TOOL', BEZ),
    Krok('aparat', 'zalozony', 'Załóż aparat', 'Przykręć aparat do J7. Włącz go, pokrętło na M. Kabla USB jeszcze nie podłączaj.',
         'Aparat założony i dokręcony'),
    Krok('jedz', 'READY', 'TOOL → READY', 'Dojazd nad ECU, z aparatem wolniej. Kabel USB odłączony.', 'Jedź do READY', Z),
    Krok('podglad', '', 'Podłącz USB i zobacz ECU', 'Ramię stoi. Podłącz kabel USB do aparatu i pobierz podgląd. '
         'Przesuń ECU, jeśli trzeba, i pobierz podgląd ponownie.', 'Pokaż podgląd'),
    Krok('ustaw', '', 'Dobierz ostrość i ekspozycję', 'Program ustawi ostrość, zablokuje ją i dobierze czas. Trwa do minuty.', 'Dobierz ustawienia'),
    Krok('zdjecie', '', 'Zrób zdjęcie', 'Zdjęcie RAW + JPEG. Aby zrobić kolejne, wybierz ten krok jeszcze raz.', 'Zrób zdjęcie'),
    Krok('odlacz', '', 'Odłącz kabel USB', 'Odłącz kabel od aparatu. Bez tego ramię nie ruszy.', 'Kabel odłączony'),
    Krok('jedz', 'TOOL', 'READY → TOOL', 'Powrót do miejsca zdejmowania aparatu.', 'Jedź do TOOL', Z),
    Krok('aparat', 'zdjety', 'Zdejmij aparat', 'Odkręć aparat z J7 i odłóż poza zasięg ramienia.', 'Aparat zdjęty'),
    Krok('jedz', 'LIFT', 'TOOL → LIFT', 'Powrót nad blat.', 'Jedź do LIFT', BEZ),
    Krok('jedz', 'SLEEP', 'LIFT → SLEEP', 'Powolne odłożenie ramienia na blat.', 'Jedź do SLEEP', BEZ),
    Krok('wylacz', '', 'Wyłącz napędy', 'Dozwolone tylko w SLEEP. Koniec cyklu.', 'Wyłącz napędy', 'Ramię leży w SLEEP, E-STOP mam pod ręką'),
]

RUCHY = ('jedz', 'seria', 'wroc', 'nadcel', 'zcelu')       # kroki, ktore poruszaja ramieniem; STOP dziala
KALIBRACJA, CEL = 'kalibracja' in sys.argv, 'cel' in sys.argv
if KALIBRACJA:
    from kalibracja import ZYWO
    kable = WOLNE + ', kabel USB ma luz ze wszystkich stron i o nic nie zaczepi'
    KROKI = [
        KROKI[0],
        Krok('luxonis', 'przed', 'Połóż planszę', 'Zdejmij ECU ze stołu. Połóż planszę płasko, środkiem na czerwonym krzyżu z obrazu. '
             'Obraz jest na żywo i pokazuje stół od przodu. Po zapisie nie ruszaj planszy do końca kalibracji.', 'Włącz obraz na żywo'),
        *KROKI[1:5],
        KROKI[5]._replace(tytul='Podłącz USB i zobacz planszę', opis='Podłącz kabel USB i zostaw mu luz z każdej strony. '
                          'Zoom na 16 mm (jest taki po włączeniu aparatu). Planszy nie ruszaj.'),
        Krok('seria', '', 'Seria kalibracyjna', 'Ramię zrobi 12 małych ruchów wokół READY i 13 zdjęć. Trwa około 5 minut. Patrz na kabel.',
             'Rozpocznij serię', kable),
        Krok('wroc', '', 'Tylko po zatrzymaniu: wróć do READY', 'Prosty powrót, gdy seria została przerwana.', 'Wróć do READY', kable),
        *KROKI[8:],
        Krok('luxonis', 'po', 'Sprawdź planszę z góry', 'Kontrola, czy plansza nie przesunęła się w trakcie.', 'Zobacz planszę z góry'),
        Krok('oblicz', '', 'Oblicz kalibrację', 'Obliczenia trwają kilka sekund.', 'Oblicz'),
    ]
if CEL:
    from kalibracja import ZYWO
    KROKI = [
        *KROKI[:4],
        Krok('znajdz', '', 'Połóż planszę i wskaż cel', 'Połóż planszę w dowolnym miejscu tak, żeby jej środek był w ramce na obrazie. '
             'Przyklej rogi taśmą, zabierz ręce i zapisz. Ramię stoi w TOOL i nie rusza się.', 'Włącz obraz na żywo'),
        KROKI[4]._replace(opis='Kabel USB odłączony. Plansza leży tam, gdzie została zapisana.'),
        Krok('nadcel', '', 'Jedź nad cel', 'Ramię ustawi obiektyw pionowo nad środkiem planszy. Droga jest za każdym razem nowa, więc patrz na ramię.', 'Jedź nad cel', Z),
        Krok('pomiar', '', 'Podłącz USB i zmierz celność', 'Podłącz kabel USB. Program zrobi zdjęcie i policzy, o ile mm aparat chybił.', 'Zmierz'),
        KROKI[8],
        Krok('zcelu', '', 'Wróć do READY', 'Powrót tą samą drogą. Działa też po zatrzymaniu w drodze do celu.', 'Wróć do READY', Z),
        KROKI[9]._replace(opis='Aby zmierzyć w kolejnym miejscu, po dojeździe wybierz z listy krok 5.'),
        *KROKI[10:],
        Krok('ocena', '', 'Podsumuj pomiary', 'Zestawienie wszystkich pomiarów z dzisiaj.', 'Podsumuj'),
    ]


def czysty(b):
    t = re.sub(r'\x1b\[[0-9;]*m', '', b.decode(errors='replace').replace('\r', ''))
    return re.sub(r'(?m)^\[WARN\].*\[rcl\]: .*\n', '', t)


def sony_na_usb():
    return subprocess.run(['lsusb', '-d', SONY], capture_output=True).returncode == 0


class Okno(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Kalibracja NERO' if KALIBRACJA else 'Nad cel' if CEL else 'Cykl NERO', default_width=1180, default_height=780)
        self.trasa, self.punkty = n.wczytaj()
        self.q, self.klopot, self.proces, self.i, self.zrobione = None, 'najpierw sprawdź robota', None, 0, set()
        self.katalog = SESJE / time.strftime('nero-cykl-%Y%m%d')
        if CEL:
            self.katalog = SESJE / time.strftime('nero-cel-%Y%m%d')
        if KALIBRACJA:
            self.katalog = SESJE.parent.parent / 'calibration/sessions' / time.strftime('nero-%Y%m%d')

        self.lista = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=['navigation-sidebar'])
        self.znaki = []
        for k, x in enumerate(KROKI):
            w = Gtk.Box(spacing=10, margin_top=5, margin_bottom=5)
            z = Gtk.Label(label=str(k + 1), width_chars=3)
            w.append(z); w.append(Gtk.Label(label=x.tytul, xalign=0))
            self.znaki.append(z); self.lista.append(w)
        self.lista.connect('row-activated', lambda _l, r: self.wybierz(r.get_index()))

        self.tytul = Gtk.Label(xalign=0, css_classes=['title-1'], wrap=True)
        self.opis = Gtk.Label(xalign=0, wrap=True)
        self.pole = Gtk.CheckButton()
        self.pole_tekst = Gtk.Label(xalign=0, wrap=True)
        self.pole.set_child(self.pole_tekst)
        self.pole.connect('toggled', lambda _b: self.odswiez())
        self.guzik = Gtk.Button(css_classes=['suggested-action', 'pill'], halign=Gtk.Align.START)
        self.guzik.connect('clicked', lambda _b: self.wykonaj())
        self.stan = Gtk.Label(xalign=0, wrap=True, css_classes=['heading'])
        self.pasek = Gtk.ProgressBar()
        self.obraz = Gtk.Picture(vexpand=True, content_fit=Gtk.ContentFit.CONTAIN)
        self.log = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        przewijak = Gtk.ScrolledWindow(child=self.log, min_content_height=130)
        self.stop_b = Gtk.Button(label='STOP – zatrzymaj i trzymaj pozycję (Esc)', css_classes=['destructive-action'], height_request=64)
        self.stop_b.connect('clicked', lambda _b: self.stop())
        prawa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True,
                        margin_top=14, margin_bottom=14, margin_start=18, margin_end=18)
        for w in (self.tytul, self.opis, self.pole, self.guzik, self.stan, self.pasek, self.obraz, przewijak, self.stop_b,
                  Gtk.Label(label='STOP w oknie nie zastępuje E-STOP. W razie zagrożenia użyj E-STOP.', css_classes=['dim-label'], wrap=True)):
            prawa.append(w)
        srodek = Gtk.Box()
        srodek.append(Gtk.ScrolledWindow(child=self.lista, width_request=310, vexpand=True))
        srodek.append(Gtk.Separator()); srodek.append(prawa)
        calosc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        calosc.append(Adw.HeaderBar()); calosc.append(srodek)
        self.set_content(calosc)

        kl = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        kl.connect('key-pressed', lambda _c, v, *_a: v == Gdk.KEY_Escape and (self.stop() or True))
        self.add_controller(kl)
        self.connect('close-request', self.zamykanie)
        self.wybierz(0)
        GLib.timeout_add(100, self.tyk)
        self.wykonaj()                              # na starcie tylko odczyt

    # ---------- co wolno ----------
    def w_punkcie(self, p):
        return self.q is not None and n.odleglosc(self.q, self.trasa[self.punkty[p]]) <= n.CEL_MAX

    def nad_celem(self):
        try:
            return self.q is not None and n.odleglosc(self.q, json.loads((self.katalog / 'cel.json').read_text())['q']) <= n.CEL_MAX
        except (OSError, ValueError, KeyError):
            return False

    def powod(self, k):
        """Dlaczego kroku nie mozna wykonac. Program ruchu sprawdza to samo jeszcze raz."""
        aparat = (T / 'APARAT_ZALOZONY').exists()
        if k.rodzaj in ('sprawdz', 'oblicz', 'ocena'):
            return None
        if self.q is None or self.klopot:
            return self.klopot or 'najpierw sprawdź robota'
        if k.rodzaj == 'jedz':
            if sony_na_usb():
                return 'aparat jest podłączony kablem USB; odłącz kabel'
            if aparat and k.arg not in ('TOOL', 'READY'):
                return 'na J7 jest aparat; najpierw zdejmij go w TOOL'
            if k.pole == Z and not aparat:
                return 'aparat nie jest założony'
            try:
                n.odcinek(self.trasa, self.punkty, self.q, k.arg)
            except n.Blad as e:
                return str(e)
        elif k.rodzaj == 'aparat':
            if not self.w_punkcie('TOOL'):
                return 'aparat zakłada się i zdejmuje tylko w TOOL'
            if aparat == (k.arg == 'zalozony'):
                return 'już zapisane'
        elif k.rodzaj == 'luxonis':
            return None if self.w_punkcie('SLEEP') else 'ramię musi być w SLEEP, inaczej zasłania planszę'
        elif k.rodzaj == 'znajdz':
            return None if self.w_punkcie('TOOL') or self.w_punkcie('SLEEP') else 'ramię musi być w TOOL, inaczej zasłania stół'
        elif k.rodzaj in ('nadcel', 'zcelu'):
            if not aparat:
                return 'aparat nie jest założony'
            if sony_na_usb():
                return 'aparat jest podłączony kablem USB; odłącz kabel'
            if k.rodzaj == 'nadcel':
                return None if self.w_punkcie('READY') else 'dojazd nad cel zaczyna się w READY'
            return 'ramię już jest w READY' if self.w_punkcie('READY') else None
        elif k.rodzaj == 'wroc':
            return 'aparat nie jest założony' if not aparat else 'ramię już jest w READY' if self.w_punkcie('READY') else None
        elif k.rodzaj == 'wylacz':
            return None if self.w_punkcie('SLEEP') else 'tylko w SLEEP; gdzie indziej ramię opadnie'
        else:
            if CEL and not (aparat and self.nad_celem()):
                return 'tylko nad celem, z aparatem na J7'
            if not CEL and (not self.w_punkcie('READY') or not aparat):
                return 'tylko w READY, z aparatem na J7'
            if k.rodzaj == 'odlacz':
                return 'aparat nadal widoczny na USB' if sony_na_usb() else None
            if not sony_na_usb():
                return 'nie widzę aparatu na USB; podłącz kabel i włącz aparat'
        return None

    # ---------- obsluga krokow ----------
    def wybierz(self, i):
        if self.proces:
            return
        self.i = i
        k = KROKI[i]
        self.lista.select_row(self.lista.get_row_at_index(i))
        self.tytul.set_label(f'{i + 1}. {k.tytul}'); self.opis.set_label(k.opis); self.guzik.set_label(k.przycisk)
        self.pole.set_active(False); self.pole.set_visible(bool(k.pole)); self.pole_tekst.set_label(k.pole or '')
        self.odswiez()

    def odswiez(self):
        k = KROKI[self.i]
        w_ruchu = bool(self.proces) and self.proces['krok'].rodzaj in RUCHY
        self.stop_b.set_sensitive(w_ruchu)
        self.lista.set_sensitive(not self.proces); self.pole.set_sensitive(not self.proces)
        if self.proces:
            zywo = self.proces['zywo']
            self.guzik.set_sensitive(zywo)
            if zywo:
                self.guzik.set_label('Zapisz położenie planszy')
            return
        p = self.powod(k)
        self.guzik.set_sensitive(not p and (not k.pole or self.pole.get_active()))
        if k.rodzaj == 'sprawdz' and self.klopot and 'najpierw' not in self.klopot:
            self.stan.set_label(f'Uwaga: {self.klopot}')
            return
        self.stan.set_label(f'Zablokowane: {p}' if p else 'Zaznacz potwierdzenie.' if k.pole and not self.pole.get_active() else 'Gotowe do wykonania.')

    def wykonaj(self):
        k = KROKI[self.i]
        if self.proces and self.proces['zywo']:
            os.write(self.proces['fd'], b'\n')
            return
        if self.proces or self.powod(k) or (k.pole and not self.pole.get_active()):
            self.odswiez()
            return
        if k.rodzaj == 'odlacz':
            self.sukces()
            return
        foto = ['/usr/bin/python3', '-Bu', str(T / 'foto.py')]
        kal = str(T / 'kalibracja.sh')
        a = {**{r: [kal, 'cel', p, str(self.katalog)] for r, p in (('znajdz', 'znajdz'), ('nadcel', 'nadcel'), ('zcelu', 'wroc'), ('pomiar', 'pomiar'), ('ocena', 'ocena'))},
             'luxonis': [kal, 'luxonis', k.arg, str(self.katalog)], 'seria': [kal, 'seria', str(self.katalog)], 'wroc': [kal, 'wroc'],
             'oblicz': [kal, 'oblicz', str(self.katalog)], 'sprawdz': [str(T / 'start.sh'), 'sprawdz'], 'jedz': [str(T / 'start.sh'), 'jedz', k.arg],
             'aparat': [str(T / 'start.sh'), 'aparat', k.arg], 'wylacz': [str(T / 'start.sh'), 'wylacz'],
             'podglad': [*foto, 'podglad', str(self.katalog)], 'ustaw': [*foto, 'ustaw'],
             'zdjecie': [*foto, 'zdjecie', str(self.katalog)]}[k.rodzaj]
        self.uruchom(k, a)

    def uruchom(self, k, a):
        m, s = pty.openpty()
        # SIGHUP pominiety: gdy okno zniknie, program ruchu odczyta koniec wejscia i sam zatrzyma ramie.
        p = subprocess.Popen(a, stdin=s, stdout=s, stderr=s, start_new_session=True, close_fds=True,
                             preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
        os.close(s); os.set_blocking(m, False)
        slowo = {'jedz': k.arg, 'aparat': k.arg.upper(), 'wylacz': 'WYLACZ', 'seria': 'KALIBRACJA', 'wroc': 'KALIBRACJA', 'nadcel': 'CEL', 'zcelu': 'CEL'}.get(k.rodzaj)
        self.proces = {'krok': k, 'p': p, 'fd': m, 'out': '', 'slowo': slowo, 'stop': False, 'ruch': None, 'czas': 0,
                       'zywo': k.rodzaj == 'znajdz' or (k.rodzaj == 'luxonis' and k.arg == 'przed'), 'obraz': None}
        self.pisz(f'\n--- {k.tytul}\n'); self.pasek.set_fraction(0)
        self.stan.set_label('Przygotowanie…')
        self.odswiez()
        if k.rodzaj in RUCHY:
            self.stop_b.grab_focus()

    def tyk(self):
        x = self.proces
        if not x:
            if KROKI[self.i].rodzaj in ('jedz', 'podglad', 'odlacz', 'nadcel', 'zcelu', 'pomiar'):       # kabel USB mogl sie zmienic
                self.licznik = getattr(self, 'licznik', 0) + 1
                if self.licznik % 10 == 0:
                    self.odswiez()
            return True
        try:
            while b := os.read(x['fd'], 65536):
                t = czysty(b)
                x['out'] += t; self.pisz(t)
        except BlockingIOError:
            pass
        except OSError:                             # koniec programu
            pass
        if x['slowo'] and ('aby wykonac:' in x['out'] or 'Potwierdz stan J7' in x['out']):
            if not x['stop']:
                os.write(x['fd'], (x['slowo'] + '\n').encode())
            x['slowo'] = None
        if m := re.search(r'czas (\d+) s', x['out']):
            x['czas'] = int(m[1]) + 1
        if x['ruch'] is None and 'RUCH. ENTER' in x['out']:
            x['ruch'] = time.monotonic()
        if x['stop']:
            self.stan.set_label('Zatrzymuję…')
        elif x['krok'].rodzaj == 'seria' and (m := re.findall(r'POZYCJA (\d+) z (\d+)', x['out'])):
            self.pasek.set_fraction(int(m[-1][0]) / int(m[-1][1])); self.stan.set_label(f'KALIBRACJA: pozycja {m[-1][0]} z {m[-1][1]}')
            if (o := re.findall(r'"plik": "([^"]+)"', x['out'])) and o[-1] != x.get('obraz'):
                x['obraz'] = o[-1]; self.pokaz(self.katalog / (o[-1] + '.jpg'))
        elif x['ruch']:
            t = time.monotonic() - x['ruch']
            self.pasek.set_fraction(min(1, t / x['czas'])); self.stan.set_label(f"RUCH: {t:.0f} z {x['czas']} s")
        elif x['zywo']:
            self.stan.set_label('Obraz na żywo: ustaw planszę ' + ('w ramce' if CEL else 'na krzyżu') + ', puść ją i zapisz.')
            try:
                if (t := ZYWO.stat().st_mtime_ns) != x['obraz']:
                    x['obraz'] = t; self.pokaz(ZYWO)
            except FileNotFoundError:                       # program juz zapisuje
                if x['obraz']:
                    x['zywo'] = False; self.odswiez()
        elif x['krok'].rodzaj not in RUCHY:
            self.stan.set_label('Pracuję…'); self.pasek.pulse()
        if x['p'].poll() is not None:
            self.koniec(x)
        return True

    def stop(self):
        x = self.proces
        if x and x['krok'].rodzaj in RUCHY and not x['stop']:
            x['stop'] = True
            try:
                os.write(x['fd'], b'\n')
            except OSError:
                pass

    def koniec(self, x):
        try:
            while b := os.read(x['fd'], 65536):
                t = czysty(b); x['out'] += t; self.pisz(t)
        except OSError:
            pass
        os.close(x['fd']); self.proces = None
        k, kod, out = x['krok'], x['p'].returncode, x['out']
        self.pasek.set_fraction(0)
        if m := re.findall(r'"plik": "([^"]+)"', out):
            self.pokaz(self.katalog / (m[-1] + '.jpg'))
        if k.rodzaj == 'sprawdz':
            self.po_sprawdzeniu(kod, out)
        elif kod == 0 or (k.rodzaj == 'zdjecie' and kod == 3):
            if k.rodzaj == 'jedz':
                self.q = list(self.trasa[self.punkty[k.arg]])
            elif k.rodzaj == 'nadcel':
                self.q = json.loads((self.katalog / 'cel.json').read_text())['q']
            elif k.rodzaj in RUCHY:
                self.q = list(self.trasa[self.punkty['READY']])
            self.sukces()
            if kod == 3:
                self.stan.set_label('Zdjęcie zapisane z uwagami, zobacz dziennik poniżej.')
        else:
            self.zrobione.discard(self.i)
            powod = (re.findall(r'NIE WYKONANO: (.*)', out) or [f'program zakończył się kodem {kod}'])[-1]
            alarm = re.findall(r'!!! .*', out)
            if k.rodzaj in (*RUCHY, 'aparat', 'wylacz'):      # gdzie jest teraz ramie
                self.q, self.klopot = None, 'sprawdzam robota'
                self.wybierz(self.i)
                self.uruchom(KROKI[0], [str(T / 'start.sh'), 'sprawdz'])
            else:
                self.wybierz(self.i)
            self.okienko('UŻYJ E-STOP, jeśli ramię się porusza' if alarm else 'Krok nie został wykonany', '\n'.join(alarm + [powod]))

    def po_sprawdzeniu(self, kod, out):
        m, p = re.search(r'^Osie: \[(.*?)\]', out, re.M), re.search(r'^Problem: (.*?) \|', out, re.M)
        if kod or not m or not p:
            self.q = None
            self.klopot = 'brak odczytu robota: ' + (re.findall(r'NIE WYKONANO: (.*)', out) or ['zobacz dziennik'])[-1]
            if 'brak telemetrii' in self.klopot:
                self.klopot = 'robot nie wysyła danych. Włącz zasilanie ramienia, odczekaj ok. 30 s i naciśnij Sprawdź'
        else:
            self.q = [float(v) for v in m[1].split(',')]
            self.klopot = None if p[1] == 'brak' else p[1]
        if self.i or self.klopot:
            self.wybierz(self.i)
            return
        self.zrobione.add(0)
        self.oznacz()
        kolejne = [i for i, k in enumerate(KROKI) if i and k.rodzaj in ('jedz', 'aparat', 'podglad', 'luxonis') and
                   (k.rodzaj == 'podglad' and self.w_punkcie('READY') and (T / 'APARAT_ZALOZONY').exists() or not self.powod(k)
                    or (k.rodzaj == 'jedz' and 'USB' in self.powod(k)))]
        self.wybierz(kolejne[0] if kolejne else 0)

    def sukces(self):
        self.zrobione.add(self.i); self.oznacz()
        nast = self.i + 1
        while nast < len(KROKI) and KROKI[nast].rodzaj == 'wroc':       # potrzebny tylko po zatrzymaniu
            nast += 1
        if nast < len(KROKI):
            self.wybierz(nast)
        else:
            self.wybierz(self.i); self.stan.set_label('Kalibracja policzona, wynik w dzienniku.' if KALIBRACJA else 'Podsumowanie w dzienniku.' if CEL else 'Cykl zakończony. Napędy wyłączone.')

    def oznacz(self):
        for i, z in enumerate(self.znaki):
            z.set_label('✓' if i in self.zrobione else str(i + 1))

    # ---------- widok ----------
    def pisz(self, t):
        b = self.log.get_buffer(); b.insert(b.get_end_iter(), t)
        self.log.scroll_to_mark(b.create_mark(None, b.get_end_iter(), False), 0, False, 0, 0)
        with open(T / 'cykl.log', 'a') as f:
            f.write(t)

    def pokaz(self, plik):
        try:
            self.obraz.set_paintable(Gdk.Texture.new_for_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(plik), 1600, 1200, True)))
        except GLib.Error as e:
            self.pisz(f'nie moge pokazac {plik}: {e.message}\n')

    def okienko(self, naglowek, tresc):
        d = Adw.MessageDialog(transient_for=self, modal=False, heading=naglowek, body=tresc)
        d.add_response('ok', 'OK'); d.present()
        self.ostatni_blad = tresc

    def zamykanie(self, _w):
        if self.proces and self.proces['zywo']:
            self.proces['p'].terminate()
            return False
        if self.proces:
            self.stop()
            self.pisz('Okno zamkniesz po zakończeniu kroku.\n')
            return True
        return False


class Aplikacja(Adw.Application):
    def __init__(self, **k):
        super().__init__(application_id='pl.autoklinika.KalibracjaNero' if KALIBRACJA else 'pl.autoklinika.CelNero' if CEL else 'pl.autoklinika.CyklNero', **k)

    def do_activate(self):
        (self.get_active_window() or Okno(self)).present()


if __name__ == '__main__':
    Aplikacja().run()
