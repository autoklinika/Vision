# Vision — stanowisko inspekcji PCB / ECU

Vision to modułowy system dokumentowania i inspekcji sterowników ECU oraz płytek PCB. Platforma stanowiskowa: VENTUNO Q / Ubuntu ARM64, sensor RGB-D Luxonis, AgileX NERO i aparat Sony; urządzenia są wymienne przez kontrakty i profile.

**Stan referencyjny: 25.11.2026, po odbiorze fundamentu Core ↔ WebGUI ([#65](https://github.com/autoklinika/Vision/pull/65), [#68](https://github.com/autoklinika/Vision/pull/68), [#70](https://github.com/autoklinika/Vision/pull/70)).** `main` jest zatwierdzonym punktem odniesienia dla kodu i dokumentacji, **nie obrazem uruchomionych usług ani wydaniem produkcyjnym**.

**Najważniejsza zasada: WebGUI jest wyłącznie klientem całego systemu Vision.** Core koordynuje scenariusze i bramki, ROS 2 integruje urządzenia, MoveIt 2 planuje ruch, a właściwe moduły dostarczają dane oraz dowody.

## Aktualny stan projektu

| Obszar | Stan i zakres |
| --- | --- |
| [Vision Guided Positioning V1](docs/baselines/VISION_GUIDED_POSITIONING_V1_2026-11-23.md) | LAB ACCEPTED 23.11: fizyczne dojazdy NERO do celów ETC3/PTM i powrót do PARK; zamrożona baza laboratoryjna |
| [NERO: cykl, kalibracja, dojazd nad cel](docs/baselines/VISION_NERO_CYKL_KALIBRACJA_CEL_2026-12-30.md) | LAB 30.12: zdjęcia ETC3 z ramienia, kalibracja Luxonis – NERO – Sony, pierwszy dojazd nad cel z błędem 3,3 mm. Kod: [`tools/nero`](tools/nero/README.md) |
| [NERO SLEEP – READY](docs/baselines/VISION_NERO_SLEEP_READY_2026-12-29.md) | LAB 29.12: pełny cykl ramienia i przejazd TOOL ↔ READY z aparatem Sony A6100, pod nadzorem operatora. Kod: [`tools/nero`](tools/nero/README.md). Bez zdjęć |
| [Vision Core](src/vision_core/README.md) | Merged: fundament, fotografia offline, powtarzalność, rozszerzenia i audyty ([#39](https://github.com/autoklinika/Vision/pull/39)–[#45](https://github.com/autoklinika/Vision/pull/45)); nie stanowią pełnego wdrożenia sprzętowego |
| [ECU Reference Profiles i biblioteka](docs/implementation/VISION_ECU_LIBRARY_BACKEND_V1.md) | Merged: katalog, model wzorcowy, wersje, walidacja, robocze profile, backend biblioteki ([#46](https://github.com/autoklinika/Vision/pull/46)–[#49](https://github.com/autoklinika/Vision/pull/49)); ETC3 DRAFT / NOT_READY |
| [Runtime V1 S01–S04](docs/implementation/VISION_RUNTIME_V1_S01_S04.md) | Merged [#50](https://github.com/autoklinika/Vision/pull/50); odczyt ROS 2 Luxonis zweryfikowany, fizyczne S03/S04 dla ETC3 nadal wymagają odbioru |
| [Inspection Planner V1 S05–S06](docs/implementation/VISION_INSPECTION_PLANNER_V1_S05_S06.md) | Merged [#52](https://github.com/autoklinika/Vision/pull/52); planowanie i testy plan-only, nie wykonanie ruchu ani zdjęć |
| [Thermal Inspection V1](docs/implementation/VISION_THERMAL_INSPECTION_V1.md) | Merged moduł offline ([#44](https://github.com/autoklinika/Vision/pull/44), [#45](https://github.com/autoklinika/Vision/pull/45)); brak odbioru metrologicznego toru sprzętowego |
| [WebGUI V1](webgui/README.md) | Wdrożony Win98 Kiosk i zdalny WebGUI z rzeczywistym logowaniem, zmianą hasła i odczytem raportów Core przez API. API-01–03 oraz prywatny Unix IPC. Core działa niezależnie; `CONNECTED / NO_ACTIVE_SESSION / UNKNOWN`. Okna urządzeń i Images pozostają placeholderami |
| [ETC3 — lokalizacja RGB-D](https://github.com/autoklinika/Vision/pull/51) | Odrębny draft LAB, nie wdrożenie ani dowód S03/S04 PASS |

## Rozpocznij tutaj

- [**Ustalenia systemowe, 30.12.2026**](docs/architecture/VISION_USTALENIA_SYSTEMOWE_2026-12-30.md) — dokąd zmierza Vision jako system analizy PCB.
- [Indeks aktualnej dokumentacji i ADR](docs/README.md) — obowiązujące decyzje, kontrakty, testy, raporty i materiały historyczne.
- [Mapa kodu](src/README.md) — odpowiedzialność istniejących modułów.
- [Testy offline](tests/README.md) i [testy WebGUI](webgui/README.md) — niezależne od sprzętu.
- [Rejestr PR — 29.12.2026](docs/operations/REPOSITORY_REGISTER_2026-12-29.md) — bieżące prace; [rejestr 25.11](docs/operations/REPOSITORY_REGISTER_2026-11-25.md) — starsze gałęzie.
- [Zasady utrzymania repozytorium](docs/process/REPOSITORY_HYGIENE_V1.md) i [proces rozwoju](docs/process/DEVELOPMENT.md).

## Kolejne pakiety

**Priorytet od 30.12.2026: Luxonis znajduje ECU, a ramię dojeżdża nad nie z aparatem.** Pierwsze zdjęcia ECU z ramienia wykonano 30.12. Sterowanie MANUAL jest odłożone. Kolejność: [rejestr 29.12](docs/operations/REPOSITORY_REGISTER_2026-12-29.md#kierunek-prac). Poniższa tabela to stan z 25.11.

Dwa równoległe tory, bez kopiowania logiki systemu do klienta:

| Tor | Najbliższe zadania |
| --- | --- |
| Backend | Odbiór absolutnej transformacji, profilu ETC3 i powiązania dowodów Runtime dla S03/S04; późniejsza integracja S07 i kolejnych etapów zgodnie z Workflow |
| WebGUI | Uzgodnić następny ograniczony pakiet raportów sprzętu. Istnieją odczyt biblioteki ECU, raporty sesji i zdarzeń, autoryzacja i Kiosk. Edycja i zatwierdzanie profili, aktywna inspekcja i podglądy urządzeń są odrębnymi zadaniami |

Szczegóły i kryteria: [Workflow V1](docs/workflows/VISION_INSPECTION_WORKFLOW_V1.md), [WebGUI V1](docs/ux/VISION_WEBGUI_V1_SPECIFICATION.md). Oryginalne prywatne zasoby marki pozostają poza Git i standardowym buildem; prawa do dystrybucji prywatnych zasobów pozostają odrębną bramką. Prywatny dostęp HTTPS działa. [Kontrakt stanowiskowy](docs/implementation/VISION_STATION_WEBGUI_V1.md) · [Runbook wdrożenia](docs/operations/VISION_WEBGUI_DEPLOYMENT.md).

## Zasady rozwoju

1. Nowy, mały PR od aktualnego `origin/main`; testy, audyt i zatwierdzenie właściciela przed merge.
2. Nie przywracamy dawnych executorów ani własnego stosu Camera Service/Perception Engine jako konkurencyjnej architektury.
3. Testy kodu nie oznaczają odbioru stanowiskowego. Operacje sprzętowe mają osobną procedurę i akceptację.
4. Publiczny GitHub: kod, syntetyczne testy, zanonimizowane decyzje. Prywatne dane, kalibracje stanowiska, obrazy, logi i zasoby o niezweryfikowanych prawach pozostają poza Git.

Historia dawnych testów i opisów: [indeks dokumentacji historycznej](docs/README.md#materiały-historyczne), [poprzedni README](https://github.com/autoklinika/Vision/blob/4bb088186eb06a40ab9fd2e96072551d318a2d90/README.md) i [snapshot #15](https://github.com/autoklinika/Vision/pull/15). Zachowujemy historię bez scalania przestarzałych eksperymentów.
