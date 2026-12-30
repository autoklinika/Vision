# Vision jako system analizy PCB – ustalenia z 30.12.2026

**Status:** ZATWIERDZONE przez właściciela 30.12.2026. Oznaczenia mówią, skąd pochodzi punkt:

- **[W]** – decyzja lub kierunek podany przez właściciela,
- **[Z]** – propozycja wykonawcza zatwierdzona przez właściciela.

Dokument uzupełnia [fundament z 14.11](VISION_FOUNDATION_2026-11-14.md). Nie jest zgodą na ruch robota ani na wdrożenie.

## 1. Cel

- **[W]** Vision ma być rozbudowanym systemem wizyjnym do analizy PCB, a nie krótkim testem na ETC3.
- **[W]** System projektujemy równolegle z obecnymi testami.
- **[Z]** ETC3 jest pierwszą płytką testową. Wykrywanie i skan od razu działają na dowolnej PCB.
- **[Z]** Nieznana płytka też przechodzi cały skan. Profil ECU pomaga, ale nie jest warunkiem. To zmienia REQ-001 z fundamentu, gdzie operator najpierw wybierał typ ECU.

## 2. Co system ma dawać

- **[W] A – najpierw:** porównanie płytki z dobrym egzemplarzem.
- **[W] B – na przyszłość:** rozpoznanie elementów, także do porównywania różnych rewizji płytek.
- **[Z]** Później: szukanie uszkodzeń bez wzorca, termowizja, pełna dokumentacja egzemplarzy.

**[Z] Porównanie (A) w trzech krokach:**

1. Jaka to płytka i rewizja. Brak dopasowania daje wynik „nieznana rewizja”, a nie listę usterek.
2. Różnice względem wzorca tej samej rewizji: brak, zamiana, przebarwienie, spalenie, korozja.
3. Ocena operatora: usterka, normalne albo inna rewizja. Kolejne porównania ją uwzględniają.

Wzorzec powstaje z kilku sprawnych egzemplarzy, żeby było widać normalne różnice.

### Główny przypadek użycia

- **[W]** Vision ma pomóc przy ECU, które po standardowej naprawie nadal nie działa. Dziś najwięcej czasu zajmuje wtedy ręczne oglądanie płytki.
- **[W]** Przegląd ma szukać przede wszystkim **brakujących elementów** i **zimnych lutów**.
- **[W]** Jeśli ECU po standardowej naprawie działa, dalszy przegląd nie jest potrzebny.

Do omówienia: sposób wykrywania zimnych lutów (zbliżenia pod kątem, światło z różnych stron) i miejsca zmieniane przez standardową naprawę, które nie są usterką.

## 3. Mapa płytki – podstawa danych

- **[Z]** Każda płytka ma własny układ współrzędnych w mm. Zdjęcia, elementy, różnice i termowizja trafiają na tę samą mapę.
- **[Z]** Wzorzec to także lista miejsc na mapie: położenie, wymiar, wycinek zdjęcia, później oznaczenie układu. To przygotowanie pod B.
- **[Z]** Egzemplarz ma typ, rewizję, numer i historię skanów.
- **[Z]** Każda analiza jest osobnym modułem, który czyta gotowy skan. Nie potrzebuje robota.

### Skan „cm po cm”

- **[W]** Płytka jest od początku fotografowana precyzyjnie i systematycznie, cm po cm, na całej powierzchni.
- **[W]** Większą szczegółowość można uzyskać, podjeżdżając ramieniem bliżej albo zakładając obiektyw makro.
- **[W]** Skanowana jest tylko górna strona płytki.
- **[W]** Cały proces, czyli zdjęcia i ich analiza, trwa najwyżej 60 minut.

Do omówienia: siatka zapisana w mm na mapie płytki, wspólna dla wszystkich egzemplarzy i obiektywów, oraz to, czy makro obejmuje całą płytkę, czy wybrane miejsca.

## 4. Podział między komputery

- **[W]** Kierunek: VENTUNO robi zdjęcia przy pomocy NERO i wysyła zbiór na GlobalNAS, a analiza działa na mocniejszym Minisforum.

| Miejsce | Rola **[Z]** |
| --- | --- |
| VENTUNO | Luxonis, ruch, zdjęcia, szybka kontrola jakości każdego ujęcia, zapis skanu |
| GlobalNAS | archiwum skanów i wspólny magazyn |
| Minisforum | mapa płytki, porównania, później odczyt napisów i AI, biblioteka, web |

VENTUNO zachowuje wykrywanie ECU i kontrolę zdjęć, bo nieudane ujęcie trzeba powtórzyć, zanim płytka zejdzie ze stołu.

**[Z] Zasady przekazywania skanów:**

1. Najpierw zapis na dysku VENTUNO, potem wysyłka. Brak sieci nie przerywa skanu.
2. Skan jest gotowy dopiero po znaczniku „kompletny” z listą plików i sumami SHA-256.
3. Oryginałów (RAW i JPEG) nikt nie zmienia. Wyniki są w osobnym katalogu, z wersją analizy.
4. NAS to jedna kopia, nie backup. VENTUNO usuwa skan dopiero po sprawdzeniu kopii i ustalonym czasie.
5. Skany są oddzielone od kopii repozytorium Git.

Osobne udziały na skany i wyniki są podłączone do VENTUNO od 30.12: skany do zapisu, wyniki tylko do odczytu. Zmierzona wysyłka po Wi-Fi: ok. 18 MB/s.

Szacunek: ok. 42 MB na ujęcie RAW + JPEG, ok. 0,5 GB na skan ETC3. Mapa i porównanie A nie powinny wymagać karty graficznej; to trzeba potwierdzić.

### AI w trakcie skanu

- **[W]** Kierunek: VENTUNO porównuje każde pole z dobrą płytką zaraz po zdjęciu. Gdy coś odbiega, ramię od razu robi tam zbliżenia, póki ECU leży na stole.
- Metoda uczy się na dobrych płytkach. AI wskazuje miejsce do obejrzenia; drogę ramienia zawsze liczy i sprawdza MoveIt.
- Do zatwierdzenia: Minisforum uczy modele i robi dokładną analizę z raportem, VENTUNO uruchamia gotowe modele. Luxonis: głębia, położenie płytki, wykrywanie rąk i przedmiotów jako dodatkowa kontrola, nie zabezpieczenie.
- Do sprawdzenia: działanie układu AI w VENTUNO na własnym modelu, sterowanie światłem przez wbudowany mikrokontroler.

Kandydaci na modele, do sprawdzenia na własnych zdjęciach:

| Zadanie | Gdzie | Kandydat |
| --- | --- | --- |
| Nałożenie zdjęcia na wzorzec | VENTUNO | OpenCV, bez AI |
| Różnice względem dobrych płytek | VENTUNO | PatchCore z ResNet; AnomalyDINO z DINOv2 (działa na NPU, próba niżej) |
| Elementy i luty | VENTUNO | mały detektor, np. YOLOX, uczony na naszych płytkach |
| Ręce na stole | Luxonis | MediaPipe Palm Detection, tylko jako dodatkowa kontrola |
| Porównywanie i uczenie modeli | Minisforum | anomalib |

### Próba AnomalyDINO na VENTUNO (31.12.2026)

Zmierzone, bez ruchu ramienia i bez instalacji w systemie:

- DINOv2-small (ONNX, kafelek 448×448) działa w całości na NPU przez `onnxruntime-qnn` 2.9.0. Potrzebne było dowiązanie `libcdsprpc.so` do `libcdsprpc.so.1`.
- Czas na kafelek: 26 ms na NPU, 1243 ms na CPU. Zgodność cech z CPU: średnio 0,9997, najgorzej 0,9976.
- Cała płytka ETC3 z jednego zdjęcia w podwójnym powiększeniu (143 kafelki): około 7 s z porównaniem.
- Cyfrowo usunięte elementy, zdjęcie 16 mm, próg powyżej najwyższego fałszywego sygnału w polu elementów: duże 4/4, drobne najwyżej 11/30 (zależnie od powiększenia i wygładzania 2–11). Prosty OpenCV: duże 4/4, drobne 6/30.

Ograniczenia: ta sama sztuka ETC3, to samo miejsce i światło, próg dobrany na tym samym zdjęciu, usterki udawane, a część „drobnych” wybrana automatycznie. Próba nie mówi nic o zimnych lutach ani o różnicach między sztukami.

Wniosek: szybkość NPU nie jest przeszkodą. Dla drobnych elementów zdjęcie 16 mm nie wystarcza; do sprawdzenia 50 mm i docelowe światło.

## 5. Interfejs użytkownika

**[Z]** Podział interfejsu:

- **Silnik Vision** ma całą logikę. Interfejsy tylko pokazują dane i przekazują decyzje.
- **Panel stanowiska** (obecne okno GTK): położenie ECU, zatwierdzenie celu, skan, STOP, kalibracja. Docelowo jedno okno zamiast trzech.
- **Web:** mapa z powiększaniem, porównanie, oznaczanie różnic, biblioteka, raporty. Nie porusza ramieniem.
- Z obecnego WebGUI zostają logowanie, bezpieczny dostęp i wdrożenie. Ekrany powstają od nowa, gdy będzie pierwsza mapa.

Obecne WebGUI i jego autostart na VENTUNO są od 30.12 wyłączone na polecenie właściciela.

## 6. Zasady rozwoju

- **[Z]** Każdy nowy kawałek jest od razu częścią systemu i od razu działa na prawdziwej płytce. Bez kolejnych osobnych okien i bez budowania na zapas.
- **[Z]** Z kodu Core z listopada bierzemy to, co się przyda (sesje, archiwum, biblioteka). Nie przenosimy wszystkiego.
- **[W]** Native first: najpierw rozwiązania producentów i standardowe biblioteki.
- **[Z]** AI nie steruje ramieniem (zgodnie z REQ-006).
- **[Z]** Stałe, rozproszone oświetlenie jest częścią systemu. Bez niego porównania będą zawodne.

### Nadzór nad ramieniem

- **[W]** Docelowo operator jest w warsztacie, ale podczas skanu może robić coś innego.
- To wymaga niezależnego zabezpieczenia, które zatrzyma ramię, gdy ktoś wejdzie w jego zasięg. Luxonis, program ani STOP w oknie nim nie są.
- **[W]** Zabezpieczenie wdrożymy później. Najpierw próby zdjęć z oświetleniem.
- Do czasu odbioru takiego zabezpieczenia operator jest przy ramieniu przez cały ruch, z E-STOP pod ręką.

## 7. Etapy i odbiór

**[Z]** Kolejność i kryteria:

| Etap | Odbiór |
| --- | --- |
| 1. Luxonis znajduje ECU, ramię dojeżdża, zdjęcie całości, zapis skanu i wysyłka na NAS | 3 różne ułożenia ETC3 i jedno inne ECU |
| 2. Skan zbliżeń 50 mm i mapa płytki | ostre zdjęcie całej PCB ze skalą w mm |
| 3. Porównanie z dobrym egzemplarzem | wskazane wszystkie celowo zasłonięte elementy, mało fałszywych różnic |
| 4. Web, odczyt napisów (B), termowizja | do ustalenia po etapie 3 |

## 8. Otwarte sprawy

- **[W]** Oświetlenie trzeba dobrać i kupić: małe, sterowane przez system, z pewnym połączeniem z VENTUNO. Zakup dopiero po próbie światła.
- **[W]** Następny krok na stanowisku: próba światła sprzętem, który już jest (opis niżej).
- **[W]** Lakier lub żel na płytce: rozważymy podczas prób fotografowania.
- Do rozstrzygnięcia w tych samych próbach: oświetlenie, zdjęcia pod kątem, widoczność znanego zimnego lutu i potrzeba obiektywu makro.
- Dobór zabezpieczenia: osłona z wyłącznikiem albo skaner bezpieczeństwa, i sposób zatrzymania NERO.
- Stałe zasilanie aparatu.
- VENTUNO po kablu zamiast Wi-Fi.
- Odłożenie i ponumerowanie kilku sprawnych ETC3 tej samej rewizji oraz 2–3 uszkodzonych. Właściciel ma wiele ETC3.
- Próba STOP na prawdziwym ramieniu przy nowych prędkościach i celność dojazdu poza jednym miejscem ([stan z 30.12](../baselines/VISION_NERO_CYKL_KALIBRACJA_CEL_2026-12-30.md)).

## 9. Próba światła – plan

Cel: ustalić kierunek i rodzaj światła przed zakupem lamp. Ramię stoi nieruchomo w READY.

1. ETC3 ze znanym zimnym lutem i brakującym elementem; te miejsca zapisane przed próbą.
2. Ustawienia: obecne światło, lampka przy obiektywie z lewej, z prawej i z obu stron, lampka nisko na stole, światło ostre i przez papier.
3. Przy każdym ustawieniu zdjęcie 16 mm i 50 mm.
4. Porównanie: odblaski, cienie przy złączach, napisy, wygląd lutów, wpływ lakieru.

Pomysły do oceny po próbie: dwie małe lampy po bokach obiektywu, włączane osobno, do całego skanu; osobna niska lampa do lutów; podwójna lampa błyskowa makro; filtr polaryzacyjny; obiektyw makro.

Sprawdzone na papierze, nie na sprzęcie: Elgato Key Light Neo ma lokalne sterowanie przez Wi-Fi i USB, ale jest za duża na ramię. Dla Ulanzi EC65 nie znaleziono potwierdzenia sterowania z Linuksa.
