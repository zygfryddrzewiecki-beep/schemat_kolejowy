# Interaktywny schemat linii PKP Intercity

Nieoficjalny projekt hobbystyczny: schemat linii, odjazdy ze stacji, strony linii i pociągów oraz punktualność.

## Źródła danych

- PKP Polskie Linie Kolejowe S.A. (rozkład jazdy, także przez API).
- GTFS opracowany przez Mikołaja Kuranowskiego, https://mkuran.pl/gtfs/ (MIT, `LICENSE-GTFS.txt`).

GTFS ma pierwszeństwo; API uzupełnia dalsze daty (tylko PKP Intercity).
Dane są orientacyjne. Po zakresie GTFS część odległości liczona jest w linii prostej.

## Punktualność (`punktualnosc.html`)

Średnie opóźnienia pociągów PKP Intercity na stacji końcowej, z najwyżej 21 ostatnich dni.
Źródło: PKP Polskie Linie Kolejowe S.A. (API).

Klucz API wpisz do pliku `klucz_api.txt` obok skryptów. **Nie wysyłaj go na GitHub.**

Raz dziennie (API oddaje tylko 3 ostatnie dni, więc dłuższa przerwa zostawia lukę):

    python zbieraj_opoznienia.py
    python statystyki_opoznien.py

| Plik lub folder | Rola | Na GitHub |
|---|---|---|
| `zbieraj_opoznienia.py` | pobiera dane i dopisuje je do archiwum | tak |
| `statystyki_opoznien.py` | liczy zestawienia | tak |
| `archiwum/` | historia kursów, jeden plik na dzień | tak (bez niej historia przepadnie) |
| `wyniki/punktualnosc.json` | dane strony | tak |
| `dane_api/` | pełne odpowiedzi API | nie (`.gitignore`) |
| `klucz_api.txt` | klucz API | nie (`.gitignore`) |

Skrypty korzystają też z `pobierz_api.py`, `scal_api.py`, `gtfs_na_json.py`, `kolory_linii.py`,
`przypisania_linii.csv` i plików w `wyniki/`. Po usunięciu folderu `wyniki` uruchom ponownie
`gtfs_na_json.py`, a potem `statystyki_opoznien.py`.

### Automatyczne pobieranie

`.github/workflows/punktualnosc.yml` uruchamia oba skrypty dwa razy dziennie, zapisuje wynik
w repozytorium i odświeża stronę. Klucz API jest w sekrecie `PLK_API_KEY`
(Settings → Secrets and variables → Actions). Ręczne uruchomienie: Actions → Punktualnosc → Run workflow.
Przed własnymi zmianami pobierz z GitHuba najnowszą wersję, bo `archiwum/` zmienia się samo.

Podgląd na własnym komputerze: `python -m http.server`, potem http://localhost:8000.

## Licencja

Kod i `schemat.svg`: MIT (`LICENSE.txt`). Licencja nie obejmuje danych z API PKP PLK,
które podlegają regulaminowi PLK.
