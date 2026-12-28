"""
Etap 1: codzienne zbieranie opóźnień z API PKP PLK do zwartego archiwum.

    python zbieraj_opoznienia.py

Uruchamiaj raz dziennie (najrzadziej co 2 dni - API oddaje tylko 3 ostatnie dni).
Wymaga w tym samym folderze: pobierz_api.py, scal_api.py, gtfs_na_json.py i klucz_api.txt.

Wynik:
    archiwum/RRRR-MM-DD.json.gz   kursy z danego dnia
    archiwum/stacje.json          nazwy stacji
    dane_api/surowe/              pełne odpowiedzi (kopia zapasowa, nie na GitHub)

Format kursu (klucz "scheduleId/orderId"):
    status, nr, nazwa, kat, postoje
    postój: [id stacji, plan. przyjazd, plan. odjazd, opóźn. przyjazdu, opóźn. odjazdu, flagi]
    opóźnienie w minutach (null = brak danych), flagi: 1 potwierdzony, 2 odwołany
"""
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime

from pobierz_api import ADRES, FOLDER, TU, wczytaj_klucz
from scal_api import numer_pociagu

ARCHIWUM = TU / "archiwum"
SUROWE = FOLDER / "surowe"
PROBKA = FOLDER / "probka_opoznien"


def zapytaj(sciezka, klucz, parametry):
    url = f"{ADRES}{sciezka}?{urllib.parse.urlencode(parametry)}"
    z = urllib.request.Request(url, headers={"X-API-Key": klucz, "Accept": "application/json"})
    for proba in range(1, 4):
        try:
            with urllib.request.urlopen(z, timeout=300) as o:
                tresc = o.read()
                return json.loads(tresc), tresc
        except urllib.error.HTTPError as e:
            if e.code < 500 or proba == 3:
                raise RuntimeError(f"HTTP {e.code} dla {sciezka}: {e.read()[:300].decode('utf-8', 'replace')}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if proba == 3:
                raise RuntimeError(f"Brak poprawnej odpowiedzi z {sciezka}: {e}")
        time.sleep(5 * proba)


def czytaj_gz(plik):
    if not plik.exists():
        return {}
    return json.loads(gzip.decompress(plik.read_bytes()))


def zapisz_bezpiecznie(plik, bajty):
    tymczasowy = plik.with_name(plik.name + ".tmp")
    tymczasowy.write_bytes(bajty)
    tymczasowy.replace(plik)


def opoznienie(p, co):
    """API pomija pole przy zerowym opóźnieniu."""
    w = p.get(co + "DelayMinutes")
    if w is not None:
        return w
    duze = co.title()
    return 0 if p.get("actual" + duze) and p.get("planned" + duze) else None


def zwarty(kurs):
    postoje = sorted(kurs.get("stations") or [], key=lambda p: p.get("plannedSequenceNumber") or 0)
    return {"status": kurs.get("trainStatus"), "postoje": [
        [p.get("stationId"), p.get("plannedArrival"), p.get("plannedDeparture"),
         opoznienie(p, "arrival"), opoznienie(p, "departure"),
         (1 if p.get("isConfirmed") else 0) + (2 if p.get("isCancelled") else 0)]
        for p in postoje]}


def potwierdzone(kurs):
    return sum(1 for p in kurs["postoje"] if p[5] & 1)


def nazwy_stacji(slownik):
    wynik = {}
    for i, x in (slownik.items() if isinstance(slownik, dict) else []):
        nazwa = x.get("name") if isinstance(x, dict) else x
        if nazwa:
            wynik[str(i)] = nazwa
    return wynik


def scal(dni, odpowiedz):
    """Dokłada odpowiedź /operations do dni w pamięci; nowszy zapis wygrywa, o ile nie jest uboższy."""
    for t in odpowiedz.get("trains") or []:
        data = str(t["operatingDate"])[:10]
        if data not in dni:
            dni[data] = czytaj_gz(ARCHIWUM / f"{data}.json.gz")
        klucz = f"{t['scheduleId']}/{t['orderId']}"
        nowy, stary = zwarty(t), dni[data].get(klucz)
        if stary:
            if potwierdzone(nowy) < potwierdzone(stary):
                continue
            nowy = {**stary, **nowy}          # zachowuje numer i nazwę
        dni[data][klucz] = nowy


def pobierz_realizacje(klucz, dni, stacje):
    znacznik = datetime.now().strftime("%Y%m%d_%H%M")
    strona, stron, razem = 1, 1, 0
    while strona <= stron:
        dane, tresc = zapytaj("/api/v1/operations", klucz, {
            "carriersInclude": "IC", "fullRoutes": "true", "withPlanned": "true",
            "page": strona, "pageSize": 10000})
        zapisz_bezpiecznie(SUROWE / f"operations_{znacznik}_{strona}.json.gz", gzip.compress(tresc))
        stron = (dane.get("pagination") or {}).get("totalPages") or 1
        razem += len(dane.get("trains") or [])
        scal(dni, dane)
        stacje.update(nazwy_stacji(dane.get("stations")))
        strona += 1
    return razem


def uzupelnij_opisy(klucz, dni, stacje):
    """Numer, nazwa i kategoria pociągu z rozkładu dla tych samych dni."""
    dane, _ = zapytaj("/api/v1/schedules", klucz,
                      {"dateFrom": min(dni), "dateTo": max(dni), "carriersInclude": "IC"})
    stacje.update(nazwy_stacji((dane.get("dictionaries") or {}).get("stations")))
    opisy = {}
    for t in dane.get("routes") or []:
        opis = {"nr": numer_pociagu(t), "nazwa": t.get("name") or "",
                "kat": t.get("commercialCategorySymbol") or ""}
        for d in t.get("operatingDates") or []:
            opisy[(f"{t['scheduleId']}/{t['orderId']}", d[:10])] = opis
    for data, kursy in dni.items():
        for klucz_kursu, kurs in kursy.items():
            if (klucz_kursu, data) in opisy:
                kurs.update(opisy[(klucz_kursu, data)])


def main():
    klucz = wczytaj_klucz()
    ARCHIWUM.mkdir(exist_ok=True)
    SUROWE.mkdir(parents=True, exist_ok=True)
    plik_stacji = ARCHIWUM / "stacje.json"
    stacje = json.loads(plik_stacji.read_text(encoding="utf-8")) if plik_stacji.exists() else {}
    dni = {}

    if not any(ARCHIWUM.glob("*.json.gz")):          # pierwsze uruchomienie: weź próbkę z etapu 0
        for plik in sorted(PROBKA.glob("operations_*.json")):
            dane = json.loads(plik.read_text(encoding="utf-8-sig"))
            scal(dni, dane)
            stacje.update(nazwy_stacji(dane.get("stations")))
            print(f"  zaimportowano próbkę {plik.name}")

    blad = None
    try:
        print(f"  pobrano kursów: {pobierz_realizacje(klucz, dni, stacje)}")
        if dni:
            uzupelnij_opisy(klucz, dni, stacje)
    except RuntimeError as e:
        blad = str(e)          # to, co już jest w pamięci, i tak zapisujemy

    for data, kursy in sorted(dni.items()):
        tresc = json.dumps(kursy, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
        zapisz_bezpiecznie(ARCHIWUM / f"{data}.json.gz", gzip.compress(tresc, mtime=0))
        bez = sum(1 for k in kursy.values() if not k.get("nr"))
        statusy = dict(Counter(k["status"] for k in kursy.values()))
        print(f"  {data}: {len(kursy)} kursów, bez numeru: {bez}, statusy: {statusy}")
    zapisz_bezpiecznie(plik_stacji, json.dumps(stacje, ensure_ascii=False, sort_keys=True).encode())

    print(f"Stacji z nazwą: {len(stacje)}. Dni w archiwum: {len(list(ARCHIWUM.glob('*.json.gz')))}")
    if blad:
        sys.exit(f"UWAGA, pobieranie niepełne: {blad}")


if __name__ == "__main__":
    main()
