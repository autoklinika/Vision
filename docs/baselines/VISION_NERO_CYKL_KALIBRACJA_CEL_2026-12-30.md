# NERO, Sony i Luxonis: cykl ze zdjęciami, kalibracja i dojazd nad cel, 30.12.2026

**Status:** LAB, pod nadzorem operatora. To nie jest wdrożenie produkcyjne ani zgoda na pracę bez nadzoru.
**Kod:** [`tools/nero`](../../tools/nero/README.md).
**Poprzedni etap:** [29.12.2026](VISION_NERO_SLEEP_READY_2026-12-29.md).

## Co wykonało prawdziwe stanowisko

| Próba | Wynik |
| --- | --- |
| Pełny cykl z okna operatora: SLEEP → READY, zdjęcie ETC3, powrót i wyłączenie napędów | PASS |
| Zdjęcia A6100 przez USB w READY, RAW + JPEG | PASS, kadr powtarzalny poniżej 1 piksela |
| Prędkość 8°/s bez aparatu i 5°/s z aparatem | PASS, odchyłka od trasy do 1,4° przy limicie 2° |
| Kalibracja Luxonis – NERO – Sony, dwie serie po 13 zdjęć planszy ChArUco | PASS, na zdjęciach nieużytych do dopasowania typowo 0,8 mm, najgorzej 1,6 mm w poziomie |
| Kalibracja z jednej serii sprawdzona na drugiej | typowo 1,0 mm, najgorzej 1,9 mm |
| Dojazd nad planszę wskazaną przez Luxonis, 44 mm od READY | wykonany; błąd **3,3 mm**, cel 3 mm **niespełniony** |

Przed pierwszą serią plansza przesunęła się o 3,7 mm. Zdjęcia były zrobione już po przesunięciu, więc tę serię policzono z końcowego obrazu Luxonis. W drugiej serii plansza się nie ruszyła.

## Najważniejsze ustalenia

- Listopadowe położenie kamery różniło się od rzeczywistego punktu pod obiektywem o ok. 34 mm.
- Ramię ma stałe odchyłki zer osi. Są uwzględniane tylko w obliczeniach; nastaw robota nie zmieniono. Wartości są prywatne.
- Model kolizji zakłada idealne zera osi. Dlatego nowe drogi są sprawdzane dla osi z modelu i z poprawką, z dodatkowym zapasem.
- Obiektyw skierowany w dół myli czujnik orientacji aparatu. Zdjęcia są czytane w układzie matrycy, bez obrotu z EXIF.

## Czego to nie potwierdza

- Celności poza jednym zmierzonym miejscem. Dalej od miejsca kalibracji błąd rośnie.
- Zatrzymania przyciskiem STOP na prawdziwym ramieniu przy nowych prędkościach. Na wirtualnym robocie działa.
- Ujęcia 50 mm ze zmianą zoomu przez Bluetooth: jest w `foto.py ujecie`, ale nie było próby z aparatem ani nie ma go w oknie.
- Wykrywania ECU. Dojazd działa na razie tylko do planszy ChArUco.
- Drogi hamowania i skuteczności E-STOP.

Trasy, pozycje, kalibracja, zdjęcia i dzienniki pozostają prywatnie na VENTUNO.

## Następny krok

Wykrywanie ECU przez Luxonis (środek, obrys, obrót) i dojazd nad ECU. Kolejne pomiary posłużą też do poprawy kalibracji dalej od READY.
