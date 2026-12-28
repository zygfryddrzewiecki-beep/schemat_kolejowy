"""
Etap 2: statystyki punktualności z archiwum (działa bez internetu).

    python statystyki_opoznien.py

Czyta:  archiwum/, wyniki/linie/, wyniki/inne/IC.json, przypisania_linii.csv
Pisze:  wyniki/punktualnosc.json  oraz  wyniki/punktualnosc_bez_linii.csv (do sprawdzenia)

Zasady:
  * opóźnienie kursu = opóźnienie przyjazdu na ostatnią nieodwołaną stację,
    tylko gdy PLK potwierdziło ten przyjazd (kursy w trasie i odwołane są pomijane),
  * okres: 21 dni kalendarzowych kończących się najnowszym dniem z danymi,
  * średnia dla linii liczona jest ze wszystkich kursów (częsty pociąg waży więcej).
"""
import csv
import gzip
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

from gtfs_na_json import KOD_NAWIAS, KOD_SLOWO, NUMER, ustal_linie, wczytaj_przypisania

TU = Path(__file__).resolve().parent
ARCHIWUM = TU / "archiwum"
WYNIKI = TU / "wyniki"
OKRES_DNI = 21
# przedziały w minutach: <0, 0-5, 6-10, 11-20, 21-30, 31-40, 41-50, 51-60, ponad 60
GRANICE = [5, 10, 20, 30, 40, 50, 60]
ETYKIETY = ["<0", "0", "5", "10", "20", "30", "40", "50", "60"]


def przedzial(minuty):
    if minuty < 0:
        return 0
    return 1 + sum(minuty > g for g in GRANICE)


def warianty(numer):
    """'15120/1' -> ['15120', '15121']"""
    pierwszy, _, koncowka = numer.partition("/")
    return [pierwszy] + ([pierwszy[:-len(koncowka)] + koncowka] if koncowka else [])


def numery_z_rozkladu(pliki):
    """pliki = [(kod linii albo '', ścieżka)]. Zwraca (dokładne, wariantowe):
    {numer: (numer jak w pliku, kod linii, stacja początkowa, stacja końcowa)}"""
    dokladne, wariantowe = {}, {}
    for kod, plik in pliki:
        dane = json.loads(plik.read_text(encoding="utf-8"))
        for kurs in dane["kursy"].values():
            m = NUMER.search(kurs["p"])
            if m:
                wpis = (m.group(1), kod, kurs["t"][0][1], kurs["t"][-1][1])
                dokladne[m.group(1)] = wpis
                for w in warianty(m.group(1)):
                    wariantowe[w] = wpis
    return dokladne, wariantowe


def szukaj(numer, slowniki):
    dokladne, wariantowe = slowniki
    return dokladne.get(numer) or next((wariantowe[w] for w in warianty(numer) if w in wariantowe), None)


def linia_pociagu(numer, nazwa, z_linii, przypisania):
    """Zwraca kod linii albo ''. Ręczne przypisania mają pierwszeństwo."""
    for wariant in [numer] + warianty(numer):
        _, kod, zrodlo = ustal_linie(wariant, przypisania)
        if zrodlo == "wyjatek":
            return kod
    znaleziony = szukaj(numer, z_linii)
    return znaleziony[1] if znaleziony else ustal_linie(f"{numer} {nazwa}", [])[1]


def adres_pociagu(wpis):
    """Parametry strony pociag.html dla pociągu znalezionego w rozkładzie."""
    if not wpis:
        return ""
    numer, kod = wpis[0], wpis[1]
    skad = f"linia={quote(kod)}" if kod else "przew=IC"
    return f"{skad}&nr={quote(numer.replace('/', '-'))}"


def czysta_nazwa(nazwa):
    nazwa = KOD_SLOWO.sub(" ", KOD_NAWIAS.sub(" ", nazwa))
    nazwa = re.sub(r"\bUa\d{2}\b", " ", nazwa, flags=re.I)
    return re.sub(r"\s+", " ", nazwa).strip().upper()


def wynik_kursu(kurs):
    obslugiwane = [p for p in kurs["postoje"] if not p[5] & 2]
    if not obslugiwane:
        return None
    ostatni = obslugiwane[-1]
    return ostatni[3] if ostatni[5] & 1 else None


def statystyka(opoznienia):
    licznik = Counter(map(przedzial, opoznienia))
    return {"n": len(opoznienia), "srednia": round(sum(opoznienia) / len(opoznienia), 1),
            "k": [licznik[i] for i in range(len(ETYKIETY))]}


def main():
    pliki = sorted(ARCHIWUM.glob("????-??-??.json.gz"))
    if not pliki:
        raise SystemExit("Brak archiwum - najpierw uruchom zbieraj_opoznienia.py")
    koniec = date.fromisoformat(pliki[-1].name[:10])
    poczatek = koniec - timedelta(days=OKRES_DNI - 1)
    pliki = [p for p in pliki if date.fromisoformat(p.name[:10]) >= poczatek]

    import os
    os.chdir(TU)
    przypisania = wczytaj_przypisania()
    z_linii = numery_z_rozkladu([(json.loads(p.read_text(encoding="utf-8"))["kod"], p)
                                 for p in sorted((WYNIKI / "linie").glob("*.json"))])
    inne = WYNIKI / "inne" / "IC.json"
    bez_linii_rozklad = numery_z_rozkladu([("", inne)] if inne.exists() else [])
    if not z_linii[0]:
        raise SystemExit("Brak plików wyniki/linie/*.json - najpierw uruchom gtfs_na_json.py")
    stacje = json.loads((ARCHIWUM / "stacje.json").read_text(encoding="utf-8"))

    opoznienia, opisy, dni, pominiete = defaultdict(list), {}, set(), 0
    for plik in pliki:                                    # od najstarszego: opis z najnowszego dnia
        for kurs in json.loads(gzip.decompress(plik.read_bytes())).values():
            numer, minuty = kurs.get("nr"), wynik_kursu(kurs)
            if not numer or minuty is None:
                pominiete += 1
                continue
            opoznienia[numer].append(minuty)
            dni.add(plik.name[:10])
            opisy[numer] = (kurs.get("kat", ""), kurs.get("nazwa", ""),
                            kurs["postoje"][0][0], kurs["postoje"][-1][0])
    if not opoznienia:
        raise SystemExit("W archiwum nie ma jeszcze zakończonych kursów")

    pociagi, wg_linii, pociagi_linii, bez_linii = [], defaultdict(list), Counter(), []
    for numer, lista in opoznienia.items():
        kat, nazwa, od, do = opisy[numer]
        kod = linia_pociagu(numer, nazwa, z_linii, przypisania)
        wpis = szukaj(numer, z_linii) or szukaj(numer, bez_linii_rozklad)
        url = adres_pociagu(wpis)
        relacja = []                                     # brak nazwy stacji w API: weź z rozkładu
        for i, id_stacji in enumerate((od, do)):
            relacja.append(stacje.get(str(id_stacji)) or (wpis[2 + i] if wpis else str(id_stacji)))
        pociagi.append({"nr": numer, "kat": kat, "nazwa": czysta_nazwa(nazwa), "linia": kod, "url": url,
                        "od": relacja[0], "do": relacja[1], **statystyka(lista)})
        if kod:
            wg_linii[kod] += lista
            pociagi_linii[kod] += 1
        if not kod or not url:
            bez_linii.append([numer, kat, nazwa, kod, "tak" if url else "nie"])
    pociagi.sort(key=lambda p: (p["srednia"], p["nr"]))
    linie = sorted(({"linia": kod, "pociagow": pociagi_linii[kod], **statystyka(lista)}
                    for kod, lista in wg_linii.items()), key=lambda x: (x["srednia"], x["linia"]))

    wynik = {"od": min(dni), "do": max(dni), "dni": len(dni), "przedzialy": ETYKIETY,
             "pociagi": pociagi, "linie": linie}
    (WYNIKI / "punktualnosc.json").write_text(
        json.dumps(wynik, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    with open(WYNIKI / "punktualnosc_bez_linii.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["numer", "kategoria", "nazwa", "linia", "ma stronę pociągu"])
        w.writerows(sorted(bez_linii))

    kursow = sum(p["n"] for p in pociagi)
    print(f"Okres {wynik['od']} – {wynik['do']} ({wynik['dni']} dni z danymi)")
    print(f"Kursy policzone: {kursow}, pominięte (w trasie, odwołane, bez danych): {pominiete}")
    print(f"Pociągi: {len(pociagi)}, linie: {len(linie)}, "
          f"bez linii: {sum(not p['linia'] for p in pociagi)}, bez strony pociągu: {sum(not p['url'] for p in pociagi)}")
    print("Zapisano wyniki/punktualnosc.json")


if __name__ == "__main__":
    main()
