# MANUAL R5 — zakres przeglądu DEV

Zmiana opiera się na integracji DEV z #81 i #83. Nie włącza usług na stanowisku. Do przeglądu trafiają istniejące elementy Vision, ich wspólny kontrakt i testy syntetyczne. Łatka laboratoryjna AgileX, generator węzła R5, symulator, konfiguracje sprzętowe i prywatne pomiary pozostają poza zmianą.

## Granice odpowiedzialności

* WebGUI przekazuje intencję operatora. Po utracie odpowiedzi ruchu żąda zera. Jeśli operator zgłosi HOLD podczas przygotowania ENABLE, późna odpowiedź ENABLE nie powinna nadpisać wyniku HOLD.
* Core rozróżnia symulację, rozłączony DEV i oddzielnie aktywowane funkcje uruchomieniowe. Domyślna konfiguracja nie daje dostępu do ruchu. W DEV wymagane są sprawdzenia tożsamości operatora, stanu sesji, telemetrii, właściciela usług i grafu ROS.
* Przed ENABLE wykorzystywane są pauza Servo, przełączenie JTC przez controller_manager i porównanie jego stanu z pomiarem. Pierwsze świeże wejście po ENABLE służy wyłącznie do otwarcia bramki. Po udanym ENABLE WebGUI oznacza pierwsze wejście jako gateOnly. Core odrzuca tę postać przy otwartej bramce. Limit odpowiedzi HTTP na samo otwarcie wynosi 350 ms. Ważność wejścia oraz limit odpowiedzi dla prędkości pozostają na poziomie 150 ms. Dopiero następna świeża próbka może trafić do Servo.
* W DEV odpowiedź POST zawiera raport Core. WebGUI korzysta z tego potwierdzenia przy otwieraniu bramki. Podczas wejścia klawiaturowego nie wysyła równoległego GET stanu MANUAL. Wynik starszego GET nie zastępuje odpowiedzi POST. Brak potwierdzenia, utrata fokusu i zwolnienie klawisza nadal przerywają nadawanie. Przeglądarka otrzymuje wskazówkę priorytetu dla POST MANUAL. Nie gwarantuje ona terminu dostarczenia.
* HOLD rezerwuje dostęp do Core i oczekuje na trwającą operację w granicach ważności żądania. Obsługa żąda zamknięcia bramki oraz zatrzymania usługą producenta. Nie anuluje operacji już przyjętej przez sterownik. Przy nieznanym wyniku nie należy ponawiać ENABLE.
* Kod MOTION_SUPERSEDED_BY_HOLD (409) oznacza odrzucenie świeżego, niezerowego wejścia przy konflikcie z HOLD w symulacji lub DEV. Nie stanowi potwierdzenia HOLD w DEV. Oddzielnie trzeba sprawdzić wynik usługi, telemetrię i rzeczywisty stan stanowiska.

## Zakres odbioru

Wymagany przegląd zmian względem gałęzi integracyjnej. Testy jednostkowe używają atrap. Prywatny test integracyjny wykorzystuje Firefox, HTTP, IPC, Core, DevServoPublisher, MoveIt Servo, JTC, JointStateTopicSystem i węzeł AgileX z symulowanym SDK. Obserwacja diagnostyczna i geometria sceny są syntetyczne. Wynik symulacji nie rozstrzyga zachowania sprzętu przy utracie CAN, odzyskaniu telemetrii (NERO-RECOVERY-01) ani skuteczności zatrzymania mechanicznego.

Brak dopuszczenia do ruchu. Przed osobną decyzją o wdrożeniu wymagają weryfikacji m.in. niezależne zatrzymanie, kalibracja sceny i zachowanie po utracie łączności. W tym etapie wycofanie polega na pozostawieniu PR bez scalenia. Nie zmieniono konfiguracji usług ani danych użytkownika.
