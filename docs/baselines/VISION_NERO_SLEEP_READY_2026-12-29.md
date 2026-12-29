# NERO SLEEP – READY: odbiór laboratoryjny, 29.12.2026

**Status:** LAB, pod nadzorem operatora. To nie jest wdrożenie produkcyjne ani zgoda na pracę bez nadzoru.
**Kod:** [`tools/nero`](../../tools/nero/README.md).

## Co wykonało prawdziwe ramię

| Przejazd | Wynik |
| --- | --- |
| SLEEP → LIFT → TOOL → READY i z powrotem, pusty kołnierz | PASS, dwa pełne cykle |
| Zatrzymanie w trakcie ruchu i dokończenie trasy | PASS, bez opadnięcia |
| TOOL ↔ READY z aparatem Sony A6100 i PZ 16–50 OSS II | PASS, jeden cykl |
| Trzymanie aparatu w TOOL i READY | odchyłka osi do 0,005° |
| Wyłączenie napędów w SLEEP | PASS, 7/7 |

W pierwszym cyklu program raz sam zatrzymał ramię z powodu opóźnionej telemetrii. Po odciążeniu komputera to się nie powtórzyło.

Masa narzędzia to około 0,5 kg: aparat i obiektyw według danych Sony, uchwyt zmierzony. Całości nie zważono.

## Co zmieniono po pierwszym cyklu

- `pub_rate` sterownika z 200 na 50 Hz. Typowy wiek telemetrii spadł ze 100 do 7 ms, największy z 358 do 87 ms (pomiar 5 minut).
- `cmd_timeout` regulatora z 0,2 na 0. Przy 0,2 s JTC 4.43 potrafi porzucić świeżo przyjętą trasę i zgłosić sukces.
- Sterownik AgileX w wersji `747d072`. Po niepotwierdzonym wyłączeniu nie włącza już sam napędów.
- Program wczytuje scenę kolizyjną przed każdym odcinkiem.
- Blokada zjazdu poniżej TOOL z założonym aparatem.

## Kontrola kolizji z aparatem

W MoveIt, na scenie stanowiska, odcinek TOOL – READY ma co najmniej 20 mm zapasu do samego ramienia i co najmniej 50 mm do otoczenia, licząc z obiektywem wysuniętym o 40 mm. To obliczenie na modelu, nie pomiar.

## Czego to nie potwierdza

- Dokładności położenia obiektywu ani kalibracji kamera – stół – robot.
- Drogi i czasu hamowania ani skuteczności E-STOP.
- Zachowania ramienia, gdy komputer zgaśnie w trakcie ruchu. 29.12 VENTUNO wyłączyło się samo podczas postoju; przyczyna nie jest znana.
- Wykonywania zdjęć i ruchu z podłączonymi przewodami.
- Obsługi obiektów innych niż w zapisanej scenie.

Trasa, scena i logi pozostają prywatnie na VENTUNO.

## Następny krok

Zdjęcie wyzwalane z komputera, najpierw z aparatem na stole, potem w READY.
