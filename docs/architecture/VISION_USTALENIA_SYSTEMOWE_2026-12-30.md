# Vision jako system analizy PCB – ustalenia z 30.12.2026

**Status:** zapis rozmowy z właścicielem. Każdy punkt ma oznaczenie:

- **[W]** – decyzja lub kierunek podany przez właściciela,
- **[P]** – propozycja wykonawcza, jeszcze bez osobnego zatwierdzenia.

Dokument uzupełnia [fundament z 14.11](VISION_FOUNDATION_2026-11-14.md). Nie jest zgodą na ruch robota ani na wdrożenie.

## 1. Cel

- **[W]** Vision ma być rozbudowanym systemem wizyjnym do analizy PCB, a nie krótkim testem na ETC3.
- **[W]** System projektujemy równolegle z obecnymi testami.
- **[P]** ETC3 jest pierwszą płytką testową. Wykrywanie i skan od razu działają na dowolnej PCB.
- **[P]** Nieznana płytka też przechodzi cały skan. Profil ECU pomaga, ale nie jest warunkiem. To zmiana względem REQ-001 z fundamentu, gdzie operator najpierw wybiera typ ECU; wymaga zatwierdzenia.

## 2. Co system ma dawać

- **[W] A – najpierw:** porównanie płytki z dobrym egzemplarzem.
- **[W] B – na przyszłość:** rozpoznanie elementów, także do porównywania różnych rewizji płytek.
- **[P]** Później: szukanie uszkodzeń bez wzorca, termowizja, pełna dokumentacja egzemplarzy.

**[P] Porównanie (A) w trzech krokach:**

1. Jaka to płytka i rewizja. Brak dopasowania daje wynik „nieznana rewizja”, a nie listę usterek.
2. Różnice względem wzorca tej samej rewizji: brak, zamiana, przebarwienie, spalenie, korozja.
3. Ocena operatora: usterka, normalne albo inna rewizja. Kolejne porównania ją uwzględniają.

Wzorzec powstaje z kilku sprawnych egzemplarzy, żeby było widać normalne różnice.

## 3. Mapa płytki – podstawa danych

- **[P]** Każda płytka ma własny układ współrzędnych w mm. Zdjęcia, elementy, różnice i termowizja trafiają na tę samą mapę.
- **[P]** Wzorzec to także lista miejsc na mapie: położenie, wymiar, wycinek zdjęcia, później oznaczenie układu. To przygotowanie pod B.
- **[P]** Egzemplarz ma typ, rewizję, numer i historię skanów.
- **[P]** Każda analiza jest osobnym modułem, który czyta gotowy skan. Nie potrzebuje robota.

## 4. Podział między komputery

- **[W]** Kierunek: VENTUNO robi zdjęcia przy pomocy NERO i wysyła zbiór na GlobalNAS, a analiza działa na mocniejszym Minisforum.

| Miejsce | Rola **[P]** |
| --- | --- |
| VENTUNO | Luxonis, ruch, zdjęcia, szybka kontrola jakości każdego ujęcia, zapis skanu |
| GlobalNAS | archiwum skanów i wspólny magazyn |
| Minisforum | mapa płytki, porównania, później odczyt napisów i AI, biblioteka, web |

VENTUNO zachowuje wykrywanie ECU i kontrolę zdjęć, bo nieudane ujęcie trzeba powtórzyć, zanim płytka zejdzie ze stołu.

**[P] Zasady przekazywania skanów:**

1. Najpierw zapis na dysku VENTUNO, potem wysyłka. Brak sieci nie przerywa skanu.
2. Skan jest gotowy dopiero po znaczniku „kompletny” z listą plików i sumami SHA-256.
3. Oryginałów (RAW i JPEG) nikt nie zmienia. Wyniki są w osobnym katalogu, z wersją analizy.
4. NAS to jedna kopia, nie backup. VENTUNO usuwa skan dopiero po sprawdzeniu kopii i ustalonym czasie.
5. Skany są oddzielone od kopii repozytorium Git.

Szacunek: ok. 42 MB na ujęcie RAW + JPEG, ok. 0,5 GB na skan ETC3. Mapa i porównanie A nie powinny wymagać karty graficznej; to trzeba potwierdzić.

## 5. Interfejs użytkownika

**[P]** Właściciel poprosił o ocenę WebGUI. Rekomendacja, jeszcze niezatwierdzona:

- **Silnik Vision** ma całą logikę. Interfejsy tylko pokazują dane i przekazują decyzje.
- **Panel stanowiska** (obecne okno GTK): położenie ECU, zatwierdzenie celu, skan, STOP, kalibracja. Docelowo jedno okno zamiast trzech.
- **Web:** mapa z powiększaniem, porównanie, oznaczanie różnic, biblioteka, raporty. Nie porusza ramieniem.
- Z obecnego WebGUI zostają logowanie, bezpieczny dostęp i wdrożenie. Ekrany powstają od nowa, gdy będzie pierwsza mapa.

Obecne WebGUI i jego autostart na VENTUNO są od 30.12 wyłączone na polecenie właściciela.

## 6. Zasady rozwoju

- **[P]** Każdy nowy kawałek jest od razu częścią systemu i od razu działa na prawdziwej płytce. Bez kolejnych osobnych okien i bez budowania na zapas.
- **[P]** Z kodu Core z listopada bierzemy to, co się przyda (sesje, archiwum, biblioteka). Nie przenosimy wszystkiego.
- **[W]** Native first: najpierw rozwiązania producentów i standardowe biblioteki.
- **[P]** AI nie steruje ramieniem (zgodnie z REQ-006).
- **[P]** Stałe, rozproszone oświetlenie jest częścią systemu. Bez niego porównania będą zawodne.

## 7. Etapy i odbiór

Kolejność i kryteria są propozycją **[P]**.

| Etap | Odbiór |
| --- | --- |
| 1. Luxonis znajduje ECU, ramię dojeżdża, zdjęcie całości, zapis skanu i wysyłka na NAS | 3 różne ułożenia ETC3 i jedno inne ECU |
| 2. Skan zbliżeń 50 mm i mapa płytki | ostre zdjęcie całej PCB ze skalą w mm |
| 3. Porównanie z dobrym egzemplarzem | wskazane wszystkie celowo zasłonięte elementy, mało fałszywych różnic |
| 4. Web, odczyt napisów (B), termowizja | do ustalenia po etapie 3 |

## 8. Otwarte sprawy

- Zatwierdzenie punktów **[P]**, zwłaszcza podziału interfejsu i skanu bez wybranego profilu.
- Osobny katalog na skany i drugi na wyniki na NAS.
- Oświetlenie stanowiska.
- VENTUNO po kablu zamiast Wi-Fi.
- Odłożenie i ponumerowanie kilku sprawnych ETC3 tej samej rewizji oraz 2–3 uszkodzonych. Właściciel ma wiele ETC3.
- Próba STOP na prawdziwym ramieniu przy nowych prędkościach i celność dojazdu poza jednym miejscem ([stan z 30.12](../baselines/VISION_NERO_CYKL_KALIBRACJA_CEL_2026-12-30.md)).
