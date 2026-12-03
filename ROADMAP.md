# EEG Neurolyze: roadmapa aplikacji

**Wersja przeglądu:** 1.0.0 · **Data:** 2026-12-03

## Zakres i stan

EEG Neurolyze odpowiada za lokalną, niekliniczną akwizycję, integralność archiwum `.eegz`, kontrolę jakości i raport sygnału. [Roadmapa architektury M01–M07](docs/architecture/ROADMAP.md) pozostaje kanoniczna dla kamieni milowych i ich bramek. [Indeks dowodów](PROJECT_STATE.yaml) opisuje zakres zebranej weryfikacji, a [TODO](TODO.md) szczegóły implementacji.

Syntetyczny EO/EC, archiwum SHA-256, analiza alfa i raport HTML działają w zakresie opisanym w indeksie. Eksport BrainVision EEG-BIDS przyjmuje dane syntetyczne. Zgodność potwierdza się dla konkretnego zbioru, nie dla nazwy formatu. Adapter Muse S Athena i testy offline istnieją. Nie potwierdzają jakości pomiaru, zegara sprzętowego ani gotowości do zbierania danych uczestników.

## Najbliższe decyzje i kryteria odbioru

| Priorytet | Wynik | Warunek odbioru |
| --- | --- | --- |
| P0, ochrona danych | Rozstrzygnąć [#81](https://github.com/MatPomGit/app-eeg-neurolyze/issues/81) przed dalszym udostępnianiem artefaktów pomiarowych. | Decyzja właściciela obejmuje uprawnienia, zakres udostępnienia i bezpieczną obsługę plików. Nie kopiować pomiarów do publicznego CI ani PR. |
| P0, M03 | Zakwalifikować ścieżkę Athena na Windows 11 według [procedury sprzętowej](docs/research/2026-10-16-athena-hardware-validation-runbook.md), po uzyskaniu dostępu i zgody. | Udokumentować wersje, mapowanie kanałów, jednostki, źródło czasu, luki, jakość sygnału i bezpieczne zatrzymanie. Czasy hosta nie mogą zastępować zegara urządzenia bez oznaczenia. Śledzić [#40](https://github.com/MatPomGit/app-eeg-neurolyze/issues/40) i [#48](https://github.com/MatPomGit/app-eeg-neurolyze/issues/48). |
| P1, M02 | Powtórzyć odbiór istniejącego eksportu na deterministycznym zbiorze syntetycznym. Oddzielić późniejsze dopuszczenie danych pomiarowych. | Oficjalny walidator bez błędów blokujących, odczyt MNE i porównanie próbek, kanałów, zdarzeń oraz metadanych z archiwum. Śledzić [#29](https://github.com/MatPomGit/app-eeg-neurolyze/issues/29); nie budować drugiego eksportera. |
| P1, M04 | Sprawdzić synchronizację znaczników w neutralnym replay przed wdrożeniem sprzętowym. | Jawne domeny zegarów oraz błąd synchronizacji na fixture z kontrolowanym przesunięciem, dryfem i lukami. Wynik syntetyczny nie potwierdza opóźnień na urządzeniu. |

## Związek z badaniami i pozostałymi aplikacjami

[MSC-ADHD-P05](https://github.com/MatPomGit/arc-neuro/blob/2790be3d7d254c5fd06ee091e832c5c8a564a08a/manuscripts/MSC-ADHD-P05/ROADMAP.md) wyznacza przypadek weryfikacji czasu. [lib-sync](https://github.com/MatPomGit/lib-sync/blob/main/ROADMAP.md) i [lib-events](https://github.com/MatPomGit/lib-events/blob/main/ROADMAP.md) to kandydaci do współdzielonego replay, nie potwierdzone zależności wykonawcze. [app-eeg-mne](https://github.com/MatPomGit/app-eeg-mne) odpowiada za osobne analizy dydaktyczne na publicznych zbiorach. Wspólny import wymaga kolejnej decyzji po odbiorze konkretnego eksportu. Badanie z ludźmi, użycie danych pomiarowych w analizie i wysłanie publikacji są odrębnymi bramkami.
