# Vision — rejestr repozytorium, 29.12.2026

Punkt odniesienia: `main` [`ac5319b`](https://github.com/autoklinika/Vision/commit/ac5319b). Pełna lista starszych gałęzi: [rejestr 25.11](REPOSITORY_REGISTER_2026-11-25.md).

## Kierunek prac

Właściciel odłożył sterowanie MANUAL. Priorytetem jest pierwsze zdjęcie ECU wykonane ramieniem:

1. stabilna baza ruchu NERO — wykonane, [odbiór 29.12](../baselines/VISION_NERO_SLEEP_READY_2026-12-29.md);
2. przejazd z aparatem Sony — wykonany;
3. zdjęcie wyzwalane z komputera, potem w READY;
4. zdjęcia w miejscu, gdzie leży ECU: kalibracja kamera – stół, profil ETC3, planowanie w MoveIt;
5. pełna sesja z WebGUI;
6. oświetlenie, termowizja, AI, docelowy stół.

## Otwarte PR przed porządkowaniem

| PR | Zakres | Propozycja |
| --- | --- | --- |
| [#85](https://github.com/autoklinika/Vision/pull/85) | MANUAL R5 | zamknąć bez merge, gałąź zostaje; zawiera też #81 i #83 |
| [#83](https://github.com/autoklinika/Vision/pull/83) | MANUAL, symulacja | zamknąć bez merge, gałąź zostaje |
| [#84](https://github.com/autoklinika/Vision/pull/84) | instrukcje ROS 2 dla agentów, oznaczony BLOCKED | zamknąć bez merge, gałąź zostaje |
| [#81](https://github.com/autoklinika/Vision/pull/81) | stan stanowiska, biblioteka ECU V2, Luxonis | zostawić; potrzebny w kroku 5 |
| [#76](https://github.com/autoklinika/Vision/pull/76) | zatwierdzanie profili ECU | zostawić; potrzebny w kroku 4, ma konflikt z `main` |
| [#51](https://github.com/autoklinika/Vision/pull/51) | lokalizacja ETC3 z Luxonis | zostawić; potrzebny w kroku 4, ma konflikt z `main` |

Zamknięcie PR nie usuwa kodu. Gałęzi nie kasujemy.

## Gałęzie tylko na VENTUNO

Nie ma ich na GitHubie i wymagają przeglądu pod kątem danych prywatnych przed publikacją:
`lab/nero-guided-positioning-v2-20261222`, `docs/vision-sk1.3-native-codex-20261214`, `review/vision-manual-core-20261205`, `review/vision-manual-dev-20261205`, `review/vision-manual-native-lifecycle-20261205`.

Siedem lokalnych katalogów roboczych ma niezapisane zmiany z prac nad MANUAL. Pozostają bez zmian.
