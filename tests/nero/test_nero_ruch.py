"""Logika na atrapie i sztucznej trasie. Bez ROS, CAN i robota."""
import hashlib, json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/nero'))
import nero_ruch as n

def linia(a, b, k): return [[round(1000*(x+(y-x)*i/k)) for x, y in zip(a, b)] for i in range(k+1)]
A, B, C, D = [0]*7, [0, -3, 0, 1, 0, 0, 0], [10, -60, 0, -20, 0, 0, 0], [20, -40, 5, 0, 0, 0, 0]

class Atrapa:
    def __init__(s, q): s.poz, s.log, s.on, s.awaria, s.enter = list(q), [], False, None, None
    def q(s): return list(s.poz)
    stare = False
    def problem(s, ruch=False): return 'stara telemetria' if s.stare else s.awaria
    def sprawdz_otoczenie(s): s.log.append('otoczenie')
    def sprawdz_kolizje(s, p, b, aparat=False): s.log.append('kolizje+aparat' if aparat else 'kolizje')
    def bramka(s, o): s.log.append('otworz' if o else 'zamknij')
    def wlacz(s): s.log.append('wlacz'); s.on = True
    def wylacz_napedy(s): s.log.append('wylacz'); s.on = False
    def czekaj(s, t): s.stare = False
    def zgraj_regulator(s): s.log.append('zgraj')
    def wyslij(s, plan): s.log.append('ruch'); s.plan, s.i = plan, 0
    def gotowe(s):
        s.i = min(s.i+1, len(s.plan)-1); s.poz = list(s.plan[s.i][1])
        if s.i == getattr(s, 'awaria_w', -1): s.awaria = 'stara telemetria'
        return s.i == len(s.plan)-1
    def przerwano(s): return s.i == s.enter
    def stop(s): s.log.append('STOP')

class Testy(unittest.TestCase):
    def setUp(s):
        d = {'lift': {'q': linia(A, B, 75)}, 'toolPath': {'q': linia(B, C, 600)}, 'readyPath': {'q': linia(C, D, 300)}}
        s.p = Path(tempfile.mkdtemp())/'t.json'; s.p.write_text(json.dumps(d))
        s.t, s.k = n.wczytaj(s.p, hashlib.sha256(s.p.read_bytes()).hexdigest())
    def jedz(s, r, cel, ok=True): n.jedz(r, s.t, s.k, cel, lambda _: ok)
    def test_zmieniony_plik(s):
        with s.assertRaises(n.Blad): n.wczytaj(s.p, '0'*64)
    def test_pelny_cykl_i_wylaczenie(s):
        r = Atrapa(A)
        for c in ('LIFT', 'TOOL', 'READY', 'TOOL', 'LIFT', 'SLEEP'): s.jedz(r, c)
        s.assertLess(n.odleglosc(r.q(), A), .01); s.assertNotIn('STOP', r.log); s.assertTrue(r.on)
        s.assertEqual(r.log[:7], ['otoczenie', 'kolizje', 'zamknij', 'wlacz', 'zgraj', 'otworz', 'ruch'])
        n.wylacz(r, s.t, s.k, lambda _: True); s.assertFalse(r.on)
    def test_nie_pomija_punktow(s):
        for cel in ('TOOL', 'READY'):
            r = Atrapa(A)
            with s.assertRaises(n.Blad): s.jedz(r, cel)
            s.assertNotIn('wlacz', r.log)
    def test_poza_trasa_i_brak_zgody(s):
        for r, ok in ((Atrapa([5]*7), True), (Atrapa(A), False)):
            with s.assertRaises(n.Blad): s.jedz(r, 'LIFT', ok)
            s.assertFalse({'wlacz', 'otworz', 'ruch'} & set(r.log))
    def test_zatrzymanie_i_wznowienie_bez_wylaczania(s):
        r = Atrapa(B); r.enter = 60
        with s.assertRaisesRegex(n.Blad, 'operator'): s.jedz(r, 'TOOL')
        s.assertEqual(r.log[-1], 'STOP'); s.assertNotIn('wylacz', r.log)
        r.enter = None; s.jedz(r, 'LIFT'); s.assertLess(n.odleglosc(r.q(), B), .01)
    def test_blad_w_lift_nie_zmienia_odcinka(s):
        q = list(B); q[1] += .06
        s.assertEqual(n.odcinek(s.t, s.k, q, 'TOOL')[0], s.k['LIFT'])
        s.assertEqual(n.odcinek(s.t, s.k, q, 'SLEEP')[0], s.k['LIFT'])
    def test_dlugie_potwierdzanie(s):
        r = Atrapa(A)
        def namysl(_): r.stare = True; return True
        n.jedz(r, s.t, s.k, 'LIFT', namysl); s.assertNotIn('STOP', r.log)
        r = Atrapa(A); n.wylacz(r, s.t, s.k, namysl); s.assertIn('wylacz', r.log)
    def test_falszywy_sukces_regulatora(s):
        r = Atrapa(B); r.gotowe = lambda: True
        with s.assertRaisesRegex(n.Blad, 'nie podjal trasy'): s.jedz(r, 'TOOL')
        s.assertEqual(r.log[-1], 'STOP'); s.assertNotIn('wylacz', r.log)
    def test_aparat_tylko_tool_ready(s):
        r = Atrapa(C)
        n.jedz(r, s.t, s.k, 'READY', lambda _: True, True); n.jedz(r, s.t, s.k, 'TOOL', lambda _: True, True)
        s.assertEqual(r.log.count('kolizje+aparat'), 2); ile = r.log.count('ruch')
        for c in ('LIFT', 'SLEEP'):
            with s.assertRaisesRegex(n.Blad, 'stol'): n.jedz(r, s.t, s.k, c, lambda _: True, True)
        s.assertEqual(r.log.count('ruch'), ile)
        nisko = Atrapa(s.t[s.k['TOOL'] - 100])
        with s.assertRaisesRegex(n.Blad, 'ponizej TOOL'): n.jedz(nisko, s.t, s.k, 'TOOL', lambda _: True, True)
        s.assertNotIn('wlacz', nisko.log)
    def test_zapis_aparatu_tylko_w_tool(s):
        zn = s.p.parent/'Z'
        with s.assertRaises(n.Blad): n.zapisz_aparat(Atrapa(D), s.t, s.k, 'zalozony', lambda _: True, zn)
        s.assertFalse(zn.exists()); r = Atrapa(C); n.zapisz_aparat(r, s.t, s.k, 'zalozony', lambda _: True, zn)
        s.assertTrue(zn.exists()); s.assertEqual(r.log, [])
        with s.assertRaises(n.Blad): n.zapisz_aparat(Atrapa(D), s.t, s.k, 'zdjety', lambda _: True, zn)
        s.assertTrue(zn.exists()); n.zapisz_aparat(r, s.t, s.k, 'zdjety', lambda _: True, zn); s.assertFalse(zn.exists())
    def test_awaria_telemetrii(s):
        r = Atrapa(B); r.awaria_w = 40
        with s.assertRaisesRegex(n.Blad, 'telemetria'): s.jedz(r, 'TOOL')
        s.assertEqual(r.log[-1], 'STOP')
    def test_wylaczenie_tylko_w_sleep(s):
        with s.assertRaises(n.Blad): n.wylacz(Atrapa(C), s.t, s.k, lambda _: True)
    def test_predkosc_i_przyspieszenie(s):
        for v in (1., 5.):
            p = n.rozklad(s.t[75:676], v)
            w = [n.odleglosc(a[1], b[1])/(b[0]-a[0]) for a, b in zip(p, p[1:]) if b[0]-a[0] > .04]
            s.assertLessEqual(max(w), v*1.01); s.assertLess(w[0], .3)
            s.assertLess(max(abs(a-b)/.05 for a, b in zip(w, w[1:])), n.PRZYSPIESZENIE*1.1)
            s.assertEqual(p[-1][1], s.t[675])
if __name__ == '__main__': unittest.main()
