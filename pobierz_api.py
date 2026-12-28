"""
Pobiera dane z API PKP PLK i zapisuje surowe odpowiedzi w folderze dane_api/.
Dalsza praca (dopasowanie, scalanie z GTFS) korzysta już tylko z tych plików.

Klucz API: wpisz go do pliku klucz_api.txt obok skryptu (sam klucz, jedna linia)
albo ustaw zmienną środowiskową PLK_API_KEY. NIE wrzucaj klucza na GitHub.

Użycie:
    python pobierz_api.py probka                          (słowniki + rozkład na 2027-01-12)
    python pobierz_api.py probka 2027-01-13               (próbka z innego dnia)
    python pobierz_api.py pelne 2027-01-15 2027-03-15     (rozkład w paczkach po 31 dni)
    python pobierz_api.py sklady                          (próbka składów pociągów, ok. 7 zapytań)
    python pobierz_api.py sklady 2027-01-13
Opcje:
    --odswiez               pobierz ponownie, nawet jeśli plik już jest
    --przewoznicy IC,KM     domyślnie IC
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ADRES = "https://pdp-api.plk-sa.pl"
TU = Path(__file__).resolve().parent
FOLDER = TU / "dane_api"


def wczytaj_klucz():
    klucz = os.environ.get("PLK_API_KEY", "").strip()
    plik = TU / "klucz_api.txt"
    if not klucz and plik.exists():
        klucz = plik.read_text(encoding="utf-8-sig").strip()
    if not klucz:
        sys.exit("Brak klucza: utwórz plik klucz_api.txt albo ustaw PLK_API_KEY.")
    return klucz


def pobierz(sciezka, nazwa_pliku, klucz, odswiez, parametry=None):
    plik = FOLDER / nazwa_pliku
    if plik.exists() and not odswiez:
        print(f"  jest już {nazwa_pliku} - pomijam")
        return
    url = ADRES + sciezka
    if parametry:
        url += "?" + urllib.parse.urlencode(parametry)
    zapytanie = urllib.request.Request(url, headers={"X-API-Key": klucz, "Accept": "application/json"})
    for proba in range(1, 4):
        try:
            with urllib.request.urlopen(zapytanie, timeout=300) as odp:
                tresc = odp.read()
                zostalo = odp.headers.get("X-RateLimit-Daily-Remaining", "?")
            break
        except urllib.error.HTTPError as e:
            if e.code == 429:
                sys.exit("Przekroczony limit zapytań (429). Uruchom później - pobrane pliki zostają.")
            if e.code < 500 or proba == 3:
                opis = e.read().decode("utf-8", "replace")[:500]
                sys.exit(f"Błąd HTTP {e.code} dla {sciezka}\n{opis}")
        except (urllib.error.URLError, TimeoutError) as e:
            if proba == 3:
                sys.exit(f"Brak połączenia z API: {e}")
        time.sleep(5 * proba)

    json.loads(tresc)  # nie zapisuj uszkodzonej odpowiedzi
    tymczasowy = plik.with_suffix(".tmp")
    tymczasowy.write_bytes(tresc)
    tymczasowy.replace(plik)
    print(f"  zapisano {nazwa_pliku} ({len(tresc) / 1024:.0f} KB), pozostało dziś zapytań: {zostalo}")


def znajdz_trasy(dane):
    """Wszystkie słowniki w odpowiedzi, które mają scheduleId i orderId."""
    if isinstance(dane, dict):
        if "scheduleId" in dane and "orderId" in dane:
            yield dane
        else:
            for wartosc in dane.values():
                yield from znajdz_trasy(wartosc)
    elif isinstance(dane, list):
        for element in dane:
            yield from znajdz_trasy(element)


def czytaj(nazwa):
    return json.loads((FOLDER / nazwa).read_text(encoding="utf-8-sig"))


def probka_skladow(dzien, przewoznicy, klucz, odswiez):
    """Sprawdzenie: co API mówi o składach. Wynik w jednym pliku do wysłania."""
    pobierz("/api/v1/dictionaries/wagon-types", "typy_wagonow.json", klucz, odswiez)
    pobierz("/api/v1/dictionaries/services", "uslugi.json", klucz, odswiez)
    pobierz("/swagger/v1/swagger.json", "swagger.json", klucz, odswiez)

    # nazwa bez przedrostka "rozklad_", żeby nie mieszać się z właściwym rozkładem
    nazwa = f"sklady_{dzien}.json"
    pobierz("/api/v1/schedules", nazwa, klucz, odswiez,
            {"dateFrom": dzien, "dateTo": dzien, "carriersInclude": przewoznicy,
             "withCompositions": "true"})
    rozklad = czytaj(nazwa)
    trasy = list(znajdz_trasy(rozklad))

    # po jednym pociągu EIP, IC i TLK
    wybrane = []
    for kategoria in ("EIP", "IC", "TLK"):
        for t in trasy:
            if str(t.get("commercialCategorySymbol", "")).strip().upper() == kategoria:
                wybrane.append(t)
                break
    if not wybrane:
        wybrane = trasy[:3]

    szczegoly = []
    for t in wybrane:
        sid, oid = t["scheduleId"], t["orderId"]
        plik = f"trasa_{sid}_{oid}.json"
        pobierz(f"/api/v1/schedules/route/{sid}/{oid}", plik, klucz, odswiez)
        szczegoly.append(czytaj(plik))

    swagger = czytaj("swagger.json")
    schematy = swagger.get("components", {}).get("schemas", {})
    wynik = {
        "dzien": str(dzien),
        "liczba_tras": len(trasy),
        "klucze_rozkladu": list(rozklad) if isinstance(rozklad, dict) else "lista",
        "compositions_fragment": skroc(rozklad.get("compositions") if isinstance(rozklad, dict) else None),
        "trasy_z_rozkladu": wybrane,
        "trasy_szczegolowe": szczegoly,
        "typy_wagonow": czytaj("typy_wagonow.json"),
        "uslugi": czytaj("uslugi.json"),
        "schematy_swagger": {n: v for n, v in schematy.items()
                             if any(x in n.lower() for x in ("composition", "wagon", "vehicle", "coach", "route", "service"))},
    }
    cel = FOLDER / "probka_skladow.json"
    cel.write_text(json.dumps(wynik, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Gotowe. Wyślij plik: {cel} ({cel.stat().st_size / 1024:.0f} KB)")


def skroc(dane, ile=5):
    """Zostawia po kilka elementów z każdej listy i dużego słownika."""
    if isinstance(dane, list):
        return [skroc(x, ile) for x in dane[:ile]]
    if isinstance(dane, dict):
        pozycje = list(dane.items())
        if len(pozycje) > 30:
            pozycje = pozycje[:ile]
        return {k: skroc(v, ile) for k, v in pozycje}
    return dane


def main():
    p = argparse.ArgumentParser(description="Pobieranie danych z API PKP PLK")
    p.add_argument("tryb", choices=["probka", "pelne", "sklady"])
    p.add_argument("daty", nargs="*", type=date.fromisoformat, help="RRRR-MM-DD")
    p.add_argument("--odswiez", action="store_true")
    p.add_argument("--przewoznicy", default="IC")
    a = p.parse_args()

    if a.tryb == "sklady":
        dzien = a.daty[0] if a.daty else date(2027, 1, 12)
        klucz = wczytaj_klucz()
        FOLDER.mkdir(exist_ok=True)
        probka_skladow(dzien, a.przewoznicy, klucz, a.odswiez)
        return

    if a.tryb == "probka":
        od = do = a.daty[0] if a.daty else date(2027, 1, 12)
    else:
        if len(a.daty) != 2 or a.daty[1] < a.daty[0]:
            sys.exit("Podaj dwie daty: od i do, np. pelne 2027-01-15 2027-03-15")
        od, do = a.daty

    klucz = wczytaj_klucz()
    FOLDER.mkdir(exist_ok=True)

    pobierz("/api/v1/dictionaries/stations", "stacje.json", klucz, a.odswiez, {"pageSize": 10000})
    pobierz("/api/v1/dictionaries/carriers", "przewoznicy.json", klucz, a.odswiez)
    pobierz("/api/v1/dictionaries/commercial-categories", "kategorie.json", klucz, a.odswiez)
    if a.tryb == "probka":
        pobierz("/swagger/v1/swagger.json", "swagger.json", klucz, a.odswiez)

    start = od
    while start <= do:
        koniec = min(start + timedelta(days=30), do)
        nazwa = f"rozklad_{a.przewoznicy.replace(',', '-')}_{start}_{koniec}.json"
        pobierz("/api/v1/schedules", nazwa, klucz, a.odswiez,
                {"dateFrom": start, "dateTo": koniec, "carriersInclude": a.przewoznicy})
        start = koniec + timedelta(days=1)
    print(f"Gotowe. Pliki są w folderze: {FOLDER}")


if __name__ == "__main__":
    main()
