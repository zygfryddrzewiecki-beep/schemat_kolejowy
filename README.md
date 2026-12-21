# Interaktywny schemat linii PKP IC

Nieoficjalny, interaktywny schemat linii kolejowych PKP Intercity. Na schemacie można klikać stacje i linie, sprawdzać kursy pociągów, godziny odjazdów oraz podstawowe parametry przejazdu między stacjami.

Projekt nie jest powiązany z PKP Intercity ani z żadnym innym przewoźnikiem.

## Funkcje

- Wybór daty kursowania pociągów.
- Kliknięcie stacji pokazuje odjazdy z niej, posortowane chronologicznie, w dwóch grupach: „Wprzód” i „Wstecz”.
- Kliknięcie linii podświetla ją na schemacie (do 6 jednostek, bez przezroczystości) i pokazuje listę pociągów nią jeżdżących.
- Plakietki z kodami linii przy stacjach działają jak kliknięcie w linię.
- Filtry wpisywane po przecinku, np. `P01, Ex01`.
- Widok pociągu: odległości między stacjami (z geometrii przebiegu z GTFS), prędkość handlowa oraz prędkość maksymalna (największa prędkość handlowa między dwiema stacjami).
- Przewoźnicy inni niż PKP IC wczytywani są na żądanie. Domyślnie wyświetlany jest PKP IC.
- Diagnostyka schematu: `?diagnoza` w adresie strony.

## Struktura repozytorium

- `index.html` – główny schemat
- `linie.html` – spis wszystkich linii
- `linia.html?kod=P01` – strona linii
- `pociag.html?linia=P12&nr=13120-1` – strona pociągu
- `zrodla.html` – źródła danych i licencje
- `wspolne.js`, `styl.css` – wspólny kod i style
- `schemat.svg` – schemat w formacie SVG (narysowany od zera)
- `gtfs_na_json.py` – skrypt przetwarzający GTFS na pliki JSON
- `wyniki/` – wygenerowane dane
- `LICENSE` – licencja MIT (kod i grafika)
- `LICENSE-GTFS.txt` – licencja MIT autora danych GTFS

## Uruchomienie lokalnie

Strona składa się z plików statycznych. Wystarczy uruchomić lokalny serwer w katalogu projektu:

```
python -m http.server
```

## Generowanie danych

Wymagany jest Python 3.10 lub nowszy.

Skrypt przyjmuje plik GTFS (ZIP), katalog wyjściowy i opcjonalnie schemat SVG:

```
python gtfs_na_json.py pkpic.zip wyniki [schemat.svg]
```

Skrypt tworzy:

- `wyniki/linie/<KOD>.json` – dane jednej linii,
- `wyniki/inne/<przewoznik>.json` – pociągi niesystemowe, według przewoźnika,
- `wyniki/bez_linii.csv` – pociągi, którym nie przypisano linii,
- `wyniki/propozycje_przypisan.csv` – propozycje przypisania linii do pociągów.

Przypisanie linii do pociągu odbywa się w tej kolejności:

1. plik `przypisania_linii.csv`,
2. kod w nawiasie w nazwie pociągu, np. `(P12)`,
3. prefiks `Ex`, `Px` lub `P`,
4. znany kod, np. `Ua01`,
5. numer pociągu zgodny z innymi kursami.

Opcjonalny plik `tabor.csv` dodaje informacje o rodzaju taboru.

Uwaga: klucze kursów są numerowane po kolei i zmieniają się przy każdym przeliczeniu GTFS.

## Źródła danych

Pliki w katalogu `wyniki/` zostały przygotowane na podstawie danych GTFS udostępnianych przez Mikołaja Kuranowskiego na stronie [mkuran.pl](https://mkuran.pl/gtfs).

Dane rozkładowe pochodzą od przewoźników i zarządcy infrastruktury. mkuran.pl jest źródłem ich przetworzenia.

Schemat `schemat.svg` został przygotowany od zera. Wzorowano się na publicznie dostępnej wersji schematu połączeń PKP Intercity.

Planowane jest pobieranie informacji o składach z API Otwartych Danych Kolejowych PKP PLK (wymaga bezpłatnego klucza). Ta funkcja nie jest jeszcze zaimplementowana.

## Licencja

Kod źródłowy oraz schemat `schemat.svg` są udostępnione na licencji MIT (zob. `LICENSE`).

Dane GTFS i pliki wygenerowane z nich w `wyniki/` podlegają licencji MIT autora mkuran.pl (zob. `LICENSE-GTFS.txt`).
