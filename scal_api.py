"""
Łączy GTFS z danymi z API (folder dane_api/) w jeden plik polaczony.zip w formacie GTFS.
GTFS ma pierwszeństwo: z API brane są tylko dni po ostatnim dniu GTFS. Działa bez internetu.

Użycie:
    python scal_api.py pkpic.zip
    python gtfs_na_json.py polaczony.zip wyniki schemat.svg

Opcja do testów:  --od 2027-01-12   (od tego dnia bierz API zamiast GTFS)
"""
import argparse
import csv
import heapq
import io
import json
import re
import shutil
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from gtfs_na_json import Ksztalt, haversine_m, wczytaj_ksztalty

TU = Path(__file__).resolve().parent
# strefy o godzinę przed Polską (ten sam termin zmiany czasu), API podaje tam czas lokalny
STREFY_PLUS_1 = {"Europe/Kyiv", "Europe/Kiev", "Europe/Vilnius", "Europe/Riga", "Europe/Tallinn"}
ZMIENIANE = {"agency.txt", "routes.txt", "stops.txt", "trips.txt", "stop_times.txt",
             "calendar.txt", "calendar_dates.txt"}


def ymd(d):
    return d.strftime("%Y%m%d")


def czytaj(zf, nazwa):
    if nazwa not in zf.namelist():
        return [], []
    with zf.open(nazwa) as f:
        r = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))
        return list(r), list(r.fieldnames or [])


def zapisz(zf, nazwa, wiersze, pola):
    with zf.open(nazwa, "w") as f:
        t = io.TextIOWrapper(f, encoding="utf-8", newline="")
        w = csv.DictWriter(t, pola, restval="", extrasaction="ignore")
        w.writeheader()
        w.writerows(wiersze)
        t.flush()
        t.detach()


def wczytaj_api():
    """{(scheduleId, orderId, data): trasa}; przy powtórkach wygrywa nowsze pobranie."""
    pliki = [json.loads(p.read_text(encoding="utf-8-sig"))
             for p in (TU / "dane_api").glob("rozklad_*.json")]
    if not pliki:
        sys.exit("Brak plików rozklad_*.json w folderze dane_api/")
    kursy, stacje = {}, {}
    for dane in sorted(pliki, key=lambda d: d.get("generatedAt", "")):
        stacje.update(dane.get("dictionaries", {}).get("stations", {}))
        for t in dane["routes"]:
            for d in t["operatingDates"]:
                kursy[(t["scheduleId"], t["orderId"], date.fromisoformat(d[:10]))] = t
    return kursy, stacje


def przystanki_api(trasa, strefy):
    """Zwraca ([(id stacji, przyjazd, odjazd) w minutach czasu polskiego], przesunięcie daty w dniach)."""
    wynik = []
    for s in sorted(trasa["stations"], key=lambda s: s["orderNumber"]):
        sid = str(s["stationId"])

        def minuty(co, inne):
            t = s.get(co + "Time")
            if not t:
                return None
            dzien = s.get(co + "Day")
            if dzien is None:
                dzien = s.get(inne + "Day") or 0
            h, m = t.split(":")[:2]
            return dzien * 1440 + int(h) * 60 + int(m) - (60 if strefy.get(sid) in STREFY_PLUS_1 else 0)

        przyj, odj = minuty("arrival", "departure"), minuty("departure", "arrival")
        if przyj is None and odj is None:
            continue
        wynik.append((sid, przyj if przyj is not None else odj, odj if odj is not None else przyj))
    if not wynik:
        return [], 0
    doby = min(0, wynik[0][1] // 1440)          # pociąg zaczyna poprzedniego dnia
    return [(s, a - doby * 1440, o - doby * 1440) for s, a, o in wynik], doby


def numer_pociagu(t):
    """Numer jak w GTFS: międzynarodowy albo krajowy, np. 33170/1."""
    miedzy = t.get("internationalDepartureNumber") or t.get("internationalArrivalNumber")
    if miedzy:
        return str(miedzy)
    nr = str(t.get("nationalNumber") or "")
    for s in t["stations"]:
        for pole in ("arrivalTrainNumber", "departureTrainNumber"):
            inny = str(s.get(pole) or "").lstrip("0")
            if inny != nr and len(inny) == len(nr) and inny[:-1] == nr[:-1] and inny.isdigit():
                a, b = sorted([nr, inny])
                return f"{a}/{b[-1]}"
    return nr


def ladna_nazwa(nazwa):
    def slowo(m):
        s = m.group()
        if any(c.isdigit() for c in s):                     # kod linii: PX04 -> Px04
            return s[0].upper() + s[1:].lower()
        return s.capitalize()
    return re.sub(r"\w+", slowo, nazwa or "")


def zawiera(dluga, krotka):
    it = iter(dluga)
    return all(x in it for x in krotka)


class Siec:
    """Odcinki torów między sąsiednimi postojami, wycięte z tras GTFS; z nich składane są nowe trasy."""

    def __init__(self, plik_zip, przebiegi, wsp):
        self.wsp, self.krawedzie, self.pamiec = wsp, defaultdict(dict), {}
        ksztalty = wczytaj_ksztalty(plik_zip, {sh for sh, _ in przebiegi})
        for sh, seq in przebiegi:
            k = ksztalty.get(sh)
            if not k or len(seq) < 2 or not all(s in wsp for s in seq):
                continue
            a, b = k.rzut(*wsp[seq[0]]), k.rzut(*wsp[seq[-1]])
            if a and b and a[0] > b[0]:
                k = k.odwrocony()
            poprz, odcinek = None, 0
            for s in seq:
                r = k.rzut(*wsp[s], odcinek)
                if r is None:
                    poprz = None
                    continue
                odcinek = r[1]
                if poprz:
                    self.dodaj(poprz[0], s, k.p[poprz[1] + 1:r[1] + 1], r[0] - poprz[2])
                poprz = (s, r[1], r[0])

    def prosto(self, a, b):
        return haversine_m(*self.wsp[a], *self.wsp[b])

    def dodaj(self, a, b, srodek, dlugosc):
        prosta = self.prosto(a, b)
        # odrzuca błędne wycinki (np. pętle na trasie)
        if a == b or not prosta * 0.95 - 100 <= dlugosc <= prosta * 2 + 3000:
            return
        punkty = [self.wsp[a], *srodek, self.wsp[b]]
        for x, y, p in ((a, b, punkty), (b, a, punkty[::-1])):
            if y not in self.krawedzie[x] or dlugosc < self.krawedzie[x][y][0]:
                self.krawedzie[x][y] = (dlugosc, p)

    def droga(self, a, b):
        """Punkty trasy a-b: bezpośredni odcinek albo najkrótsza droga przez znane; None, gdy brak."""
        if (a, b) in self.pamiec:
            return self.pamiec[(a, b)]
        wynik = None
        if a not in self.krawedzie or b not in self.krawedzie:
            wynik = self.dojazd(a, b)
        elif b in self.krawedzie[a]:
            wynik = self.krawedzie[a][b][1]
        else:
            limit = self.prosto(a, b) * 1.4 + 5000        # dłuższe drogi to raczej nie ta trasa
            kolejka, najlepsze = [(0.0, a, [a])], {a: 0.0}
            while kolejka:
                d, x, sciezka = heapq.heappop(kolejka)
                if x == b:
                    wynik = [p for u, v in zip(sciezka, sciezka[1:]) for p in self.krawedzie[u][v][1]]
                    break
                for y, (dl, _) in self.krawedzie.get(x, {}).items():
                    nowa = d + dl
                    if nowa <= limit and nowa < najlepsze.get(y, limit + 1):
                        najlepsze[y] = nowa
                        heapq.heappush(kolejka, (nowa, y, sciezka + [y]))
        self.pamiec[(a, b)] = wynik
        return wynik

    def dojazd(self, a, b):
        """Stacja spoza sieci (np. na objeździe): krótka prosta do pobliskiej stacji, dalej po torach."""
        if a not in self.krawedzie and b not in self.krawedzie:
            return None
        if a not in self.krawedzie:
            obca, znana = a, b
        else:
            obca, znana = b, a
        warianty = []
        for n in list(self.krawedzie):
            prosta = self.prosto(obca, n)
            if prosta > 6000:
                continue
            reszta = [self.wsp[n]] if n == znana else self.droga(n, znana)
            if reszta:
                punkty = [self.wsp[obca], *reszta]
                warianty.append((Ksztalt(punkty).cum[-1], punkty))
        if not warianty:
            return None
        punkty = min(warianty)[1]
        return punkty if obca == a else punkty[::-1]

    def zloz(self, ids):
        """Punkty trasy przez kolejne stacje albo None, gdy nie da się jej wiarygodnie ułożyć."""
        if not all(i in self.wsp for i in ids):
            return None
        # najpierw bez stacji spoza sieci (o ile trasa przechodzi obok nich), potem przez nie
        wezly = [i for n, i in enumerate(ids) if i in self.krawedzie or n in (0, len(ids) - 1)]
        return self.przez(ids, wezly) or (self.przez(ids, ids) if len(wezly) < len(ids) else None)

    def przez(self, ids, wezly):
        punkty = []
        for a, b in zip(wezly, wezly[1:]):
            odcinek = self.droga(a, b)
            if odcinek is None:
                if self.prosto(a, b) > 5000:              # tylko krótkie luki łączymy prostą
                    return None
                odcinek = [self.wsp[a], self.wsp[b]]
            punkty += odcinek
        if len(punkty) < 2 or Ksztalt(punkty).dystanse([self.wsp[i] for i in ids]) is None:
            return None
        return punkty


def godz(m):
    return f"{m // 60:02d}:{m % 60:02d}:00"


def dopisz_ksztalty(zr, zw, zlozone):
    """Kopiuje shapes.txt i dopisuje na końcu trasy złożone z odcinków."""
    with zr.open("shapes.txt") as we, zw.open("shapes.txt", "w", force_zip64=True) as wy:
        naglowek = we.readline()
        pola = naglowek.decode("utf-8-sig").strip().split(",")
        wy.write(naglowek)
        ostatni = b"\n"
        while blok := we.read(1 << 20):
            wy.write(blok)
            ostatni = blok
        t = io.TextIOWrapper(wy, encoding="utf-8", newline="")
        if not ostatni.endswith(b"\n"):
            t.write("\r\n")
        w = csv.DictWriter(t, pola, restval="", extrasaction="ignore")
        for sid, punkty in zlozone.values():
            for nr, (lat, lon) in enumerate(punkty or []):
                w.writerow({"shape_id": sid, "shape_pt_sequence": nr, "shape_pt_lat": lat, "shape_pt_lon": lon})
        t.flush()
        t.detach()


def main():
    p = argparse.ArgumentParser(description="Scalanie GTFS z API")
    p.add_argument("gtfs")
    p.add_argument("--od", type=date.fromisoformat, help="pierwszy dzień brany z API")
    p.add_argument("--wynik", default="polaczony.zip")
    a = p.parse_args()

    api, stacje_api = wczytaj_api()
    with zipfile.ZipFile(a.gtfs) as zf:
        tab = {n: czytaj(zf, n) for n in ZMIENIANE}
        info, _ = czytaj(zf, "feed_info.txt")
    trips, stop_times = tab["trips.txt"][0], tab["stop_times.txt"][0]
    routes, stops = tab["routes.txt"][0], tab["stops.txt"][0]
    cal, cal_daty = tab["calendar.txt"][0], tab["calendar_dates.txt"][0]

    if a.od:
        od = a.od
    else:
        koniec = (info[0].get("feed_end_date") if info else "") or max(
            [c["date"] for c in cal_daty] + [c["end_date"] for c in cal])
        od = datetime.strptime(koniec, "%Y%m%d").date() + timedelta(days=1)

    # GTFS tylko do dnia przed "od" (normalnie nic nie obcina)
    cal_daty = [c for c in cal_daty if c["date"] < ymd(od)]
    for c in cal:
        c["end_date"] = min(c["end_date"], ymd(od - timedelta(days=1)))

    # --- wiedza z GTFS: nazwy, kategorie, przebiegi tras ---
    sekwencje = defaultdict(list)
    for st in stop_times:
        if st["trip_id"].startswith("PLK_"):
            sekwencje[st["trip_id"]].append((int(st["stop_sequence"]), st["stop_id"].split("_")[0]))
    po_id, po_nazwie, ksztalty, kategorie = {}, {}, {}, defaultdict(Counter)
    przebiegi = set()
    for t in trips:
        m = re.match(r"PLK_[A-Z]+_(\d+)_(\d+)", t["trip_id"])
        if not m:
            continue
        klucz = (int(m.group(1)), int(m.group(2)))
        po_id[klucz] = t
        if t.get("plk_train_name"):
            nazwa = re.sub(r"^\S+\s+", "", t["trip_short_name"])
            po_nazwie[t["plk_train_name"].upper()] = nazwa
        seq = tuple(s for _, s in sorted(sekwencje.get(t["trip_id"], [])))
        if t.get("shape_id") and "_BUS" not in t["route_id"]:
            ksztalty.setdefault(seq, t["shape_id"])
            przebiegi.add((t["shape_id"], seq))
    for (s, o, _), t in api.items():
        g = po_id.get((s, o))
        if g and "_BUS" not in g["route_id"]:
            kategorie[(t["carrierCode"], t.get("commercialCategorySymbol"))][g["route_id"]] += 1

    strefy = {s["stop_id"]: s.get("stop_timezone", "") for s in stops}
    znane_stacje = set(strefy)
    znane_trasy = {r["route_id"] for r in routes}
    przewoznicy = {x["agency_id"] for x in tab["agency.txt"][0]}

    # --- kursy z API, pogrupowane po identycznym przebiegu i godzinach ---
    grupy = {}
    for (s, o, dzien), t in api.items():
        lista, doby = przystanki_api(t, strefy)
        data = dzien + timedelta(days=doby)
        if len(lista) < 2 or data < od:
            continue
        g = grupy.setdefault((s, o, tuple(lista)), {"trasa": t, "daty": set()})
        g["daty"].add(data)

    wsp = {x["stop_id"].split("_")[0]: (float(x["stop_lat"]), float(x["stop_lon"]))
           for x in stops if x.get("stop_lat") and x.get("stop_lon")}
    for x in stops:                                 # współrzędne samej stacji mają pierwszeństwo
        if "_" not in x["stop_id"] and x.get("stop_lat") and x.get("stop_lon"):
            wsp[x["stop_id"]] = (float(x["stop_lat"]), float(x["stop_lon"]))
    for i, x in stacje_api.items():
        if i not in wsp and x.get("latitude") and x.get("longitude"):
            wsp[i] = (float(x["latitude"]), float(x["longitude"]))
    siec, zlozone = None, {}                        # przebieg -> (shape_id, punkty)
    z_odcinkow = 0
    bez_ksztaltu, warianty, daty_api = 0, Counter(), set()
    for (s, o, lista), g in sorted(grupy.items(), key=lambda x: x[0][:2]):
        t = g["trasa"]
        warianty[(s, o)] += 1
        tid = f"PLK_API_{s}_{o}_{warianty[(s, o)]}"
        sluzba = f"API_{s}_{o}_{warianty[(s, o)]}"
        ids = tuple(x[0] for x in lista)

        for i in ids:
            if i not in znane_stacje:
                x = stacje_api.get(i, {})
                stops.append({"stop_id": i, "stop_name": x.get("name", i),
                              "stop_lat": x.get("latitude", ""), "stop_lon": x.get("longitude", "")})
                znane_stacje.add(i)

        przew, kat = t["carrierCode"], t.get("commercialCategorySymbol") or ""
        licznik = kategorie.get((przew, kat))
        trasa_id = licznik.most_common(1)[0][0] if licznik else f"{przew}_{kat}".replace("/", "-")
        if trasa_id not in znane_trasy:
            routes.append({"route_id": trasa_id, "agency_id": przew, "route_short_name": kat,
                           "route_type": "2"})
            znane_trasy.add(trasa_id)
        if przew not in przewoznicy:
            tab["agency.txt"][0].append({"agency_id": przew, "agency_name": przew,
                                         "agency_timezone": "Europe/Warsaw"})
            przewoznicy.add(przew)

        stary = po_id.get((s, o))
        if stary:
            krotka = stary["trip_short_name"]
        else:
            nazwa = t.get("name") or ""
            krotka = f"{numer_pociagu(t)} {po_nazwie.get(nazwa.upper()) or ladna_nazwa(nazwa)}".strip()

        ksztalt = ksztalty.get(ids) or next((v for k, v in ksztalty.items() if zawiera(k, ids)), "")
        if not ksztalt:
            if siec is None:
                siec = Siec(a.gtfs, przebiegi, wsp)
            if ids not in zlozone:
                punkty = siec.zloz(ids)
                zlozone[ids] = (f"API_{len(zlozone)}" if punkty else "", punkty)
            ksztalt = zlozone[ids][0]
            z_odcinkow += bool(ksztalt)
        bez_ksztaltu += not ksztalt
        ostatnia = ids[-1]
        cel = next((x["stop_name"] for x in stops if x["stop_id"] == ostatnia), ostatnia)

        trips.append({"trip_id": tid, "route_id": trasa_id, "service_id": sluzba,
                      "shape_id": ksztalt, "trip_short_name": krotka, "trip_headsign": cel})
        for nr, (sid, przyj, odj) in enumerate(lista):
            stop_times.append({"trip_id": tid, "stop_sequence": nr, "stop_id": sid,
                               "arrival_time": godz(przyj), "departure_time": godz(odj)})
        for d in sorted(g["daty"]):
            cal_daty.append({"date": ymd(d), "service_id": sluzba, "exception_type": "1"})
        daty_api |= g["daty"]

    if not daty_api:
        sys.exit(f"W dane_api/ nie ma kursów od {od}. Pobierz je: "
                 f"python pobierz_api.py pelne {od} {od + timedelta(days=60)}")

    tab["calendar_dates.txt"] = (cal_daty, tab["calendar_dates.txt"][1]
                                 or ["date", "service_id", "exception_type"])
    with zipfile.ZipFile(a.gtfs) as zr, zipfile.ZipFile(a.wynik, "w", zipfile.ZIP_DEFLATED) as zw:
        for n in zr.namelist():
            if n == "shapes.txt":
                dopisz_ksztalty(zr, zw, zlozone)
            elif n not in ZMIENIANE:
                with zr.open(n) as we, zw.open(n, "w") as wy:
                    shutil.copyfileobj(we, wy)
        for n, (wiersze, pola) in tab.items():
            if pola:
                zapisz(zw, n, wiersze, pola)

    koniec = max(daty_api)
    luki = [od + timedelta(days=i) for i in range((koniec - od).days + 1)]
    luki = [d for d in luki if d not in daty_api]
    print(f"GTFS do {od - timedelta(days=1)}, z API: {od} – {koniec} ({len(grupy)} wariantów kursów)")
    print(f"Kursy z trasą złożoną z odcinków GTFS: {z_odcinkow}")
    print(f"Kursy bez przebiegu trasy z GTFS (odległości w linii prostej): {bez_ksztaltu}")
    if luki:
        print(f"UWAGA: brak danych dla {len(luki)} dni, pierwsze: {', '.join(map(str, luki[:5]))}")
    print("Zapisano", a.wynik)


if __name__ == "__main__":
    main()
