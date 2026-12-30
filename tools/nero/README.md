# NERO: ruch, zdjęcia, kalibracja i dojazd nad cel

Programy dla operatora stanowiska. Wyniki na prawdziwym ramieniu: [29.12.2026](../../docs/baselines/VISION_NERO_SLEEP_READY_2026-12-29.md) i [30.12.2026](../../docs/baselines/VISION_NERO_CYKL_KALIBRACJA_CEL_2026-12-30.md).

**Ten kod porusza prawdziwym ramieniem.** Uruchamia go wyłącznie operator przy stanowisku, z E-STOP pod ręką. Testy i CI nie potrzebują robota.

## Kto za co odpowiada

| Element | Rola |
| --- | --- |
| Sterownik AgileX (`agx_arm_ros`, commit `747d072`) | CAN, napędy, telemetria, bramka poleceń, zatrzymanie |
| JTC z `ros2_controllers` | wykonanie trajektorii |
| MoveIt 2 | kontrola kolizji przed każdym odcinkiem |
| `nero_ruch.py` | wybór odcinka, potwierdzenie operatora, nadzór, stop |
| `foto.py` + gPhoto2 | zdjęcia A6100 przez USB, dobór czasu i kontrola jakości (OpenCV) |
| `kalibracja.py` + OpenCV | położenie Luxonis i Sony względem ramienia, plansza ChArUco |
| `cel.py` | dojazd nad cel z Luxonis i pomiar celności |
| `cykl.py` (GTK 4) | okno operatora; samo nie steruje, uruchamia programy powyżej |

Nie ma własnego wysyłania ramek CAN, planera ani wykonawcy trajektorii.

## Obsługa

```bash
./start.sh sprawdz            # tylko odczyt
./start.sh jedz LIFT          # dalej TOOL, READY i z powrotem; zawsze sąsiedni punkt
./start.sh aparat zalozony    # w TOOL, po zamocowaniu aparatu
./start.sh aparat zdjety      # w TOOL, dopiero po zdjęciu aparatu
./start.sh wylacz             # tylko w SLEEP
```

Enter lub Ctrl+C zatrzymuje ruch i utrzymuje pozycję. **To nie jest wyłącznik awaryjny.**

### Okno operatora

```bash
python3 cykl.py               # pełny cykl ze zdjęciami
python3 cykl.py kalibracja    # kalibracja kamera – ramię – aparat
python3 cykl.py cel           # dojazd nad cel i pomiar celności
```

Każdy ruch wymaga zaznaczenia potwierdzenia i kliknięcia. STOP lub Esc zatrzymuje ramię, które trzyma pozycję. Zniknięcie okna w trakcie ruchu też je zatrzymuje. Okno blokuje przejazdy z kablem USB aparatu; wyjątkiem jest seria kalibracyjna wokół READY.

## Zabezpieczenia

- `nero_ruch.py`: ruch tylko po jednej, przypiętej sumą SHA-256 trasie i tylko do sąsiedniego punktu.
- `kalibracja.py` i `cel.py`: tylko proste drogi z READY i z powrotem, z limitem obrotu osi. Kolizje sprawdzane są przed ruchem.
- Potwierdzenie z terminala albo z okna na pulpicie stanowiska. Sterowania przez sieć nie ma.
- MoveIt po starcie nie zna stołu. Program sam wczytuje scenę przed każdym odcinkiem, a bez niej odmawia.
- Z założonym aparatem dozwolone jest tylko TOOL ↔ READY. Niżej aparat uderzyłby w stół. Stan jest zapamiętany na dysku.
- Stop przy starej telemetrii (ponad 0,25 s), błędzie, odchyłce ponad 2° lub zmianie trybu sterowania.
- Napędów nie da się wyłączyć poza SLEEP, bo ramię może opaść.
- Prędkość najszybszej osi: 8°/s, z aparatem 5°/s, w serii kalibracyjnej 4°/s, przy blacie 1°/s.

## Pliki prywatne

Repozytorium jest publiczne, dlatego geometria stanowiska i trasa są tylko na VENTUNO, w `/srv/vision-data/vision-nero`. Program sprawdza sumy trzech pierwszych.

| Plik w `profil/` | SHA-256 |
| --- | --- |
| `park-exact.json` (trasa) | `6a9705e4f5e070e51e38287c9fa518ba0e1537441c0438fafc2d6a3537f1227d` |
| `scene.cdr` (stół, kamera, przeszkody) | `08807339d92c4a25ee1b76d3b9a1c9c79613918717ea7b28748f9ddc6062b82c` |
| `aparat.cdr` (bryła aparatu z zapasem) | `3bb68673d2ceeec45683044d9b93b76378a7166d8f87e701939e7e90d2ad34be` |
| `move_group.yaml` (konfiguracja MoveIt) | `0ea145f00c00addef37ea65c07585f601579571b9bf927cc7b45e0a1779e3529` |
| `rsp.yaml` (model robota) | `9e3bbd53298fbbde2756180986bad64ac35ac7f4af6fb687a1ddaa70a274fada` |

Prywatne są też `kalibracja.json`, `kalibracja-pozycje.json` i `stanowisko.json` oraz próby `proba_kalibracja` i `proba_cel`, bo zawierają dane stanowiska.

Poza Git są też katalogi `sterownik/` (pakiet `agx_arm_ctrl` producenta) i `overlay/` (interfejs sprzężenia dla `ros2_control`).

## Usługi

`systemd/` zawiera trzy usługi użytkownika: sterownik, regulator i MoveIt. Startują z systemem, ale napędy są wtedy wyłączone, a bramka zamknięta. Nie włączają napędów i nie wysyłają ruchu. Samoczynnego restartu po awarii nie ma celowo.

## Testy

```bash
python -m unittest discover -s tests/nero -v    # logika, bez ROS i sprzętu
./proba.sh                                       # na VENTUNO: prawdziwy sterownik, JTC i MoveIt z wirtualnym robotem
```

`./proba.sh proba_cykl` sprawdza tak samo całe okno operatora. `proba.sh` działa w kontenerze bez sieci i bez CAN.
