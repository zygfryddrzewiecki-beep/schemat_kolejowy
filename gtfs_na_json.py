"""
Zamienia plik GTFS (zip) na pliki JSON dla strony.

Użycie:
    python gtfs_na_json.py pkpic.zip wyniki
    python gtfs_na_json.py pkpic.zip wyniki schemat.svg   (sprawdza zgodność z SVG)

Przed uruchomieniem usuń stary folder "wyniki" (struktura plików się zmieniła).

Co powstaje w folderze wyników:
  przewoznicy.json          lista przewoźników (z agency.txt)
  stacje.json               nazwy stacji
  services.json             zasady kursowania (wybór daty)
  <przewoznik>/<stacja>.json   odjazdy ze stacji danego przewoźnika
  linie/<KOD>.json          kursy linii (tylko przewoźnik domyślny, czyli PKP Intercity)
  linie.json                spis linii (kod, liczba kursów i pociągów, relacja i stacje końcowe odnóg) dla strony linie.html;
                            gdy podasz schemat.svg, każda linia ma też "kolor" i "tekst" (kolor plakietki i jej napisu ze schematu)
  inne/<przewoznik>.json    pociągi bez linii danego przewoźnika (wczytywane na żądanie)
  bez_linii.csv             pociągi PKP IC bez linii (do uzupełnienia przypisań)

Linie (P12, Ex04...) są rozpoznawane tylko dla przewoźnika domyślnego.
Dla kursów przewoźnika domyślnego skrypt liczy też odległości: z dokładnej geometrii
(shapes.txt: współrzędne stacji są rzutowane na przebieg trasy), a gdy kurs nie ma kształtu,
w linii prostej między stacjami (oznaczone jako przybliżone).
Kierunek pociągu na linii (dwa przeciwne kierunki) jest wyznaczany z samych danych.

Pliki pomocnicze (opcjonalne, w folderze, z którego uruchamiasz skrypt):

zamienniki.csv - ręczne dopasowanie stacji, gdy nazwa w GTFS różni się od id w SVG.
    Kolumny oddzielone średnikiem, bez nagłówka:
        nazwa dokładnie jak w GTFS ; id w SVG ; [nazwa wyświetlana, opcjonalnie]
        Kielce;Kielce_Glowne
        Łódź Fabryczna;Lodz;Łódź
    Kilka stacji GTFS może wskazywać to samo id w SVG (odjazdy zostaną połączone).

tabor.csv - opis taboru (składu) wyświetlany przy kursie, np. gdy masz takie dane z innego źródła.
    Dwie kolumny oddzielone średnikiem, bez nagłówka (numer może zawierać *):
        5300/1;ED250 Pendolino
        18*;EP07 + wagony 111A

przypisania_linii.csv - ręczne przypisanie pociągu do linii (ma pierwszeństwo).
    Dwie kolumny oddzielone średnikiem, bez nagłówka:
        numer pociągu (może zawierać * jako wieloznacznik) ; kod linii
        8106/7;Ex11
        81*;Ex11
        28170/1;-          (myślnik = pociąg niesystemowy, bez linii)

powiazane.csv - ręczne pary dla pociągów powiązanych, gdy nie mają wspólnej nazwy
    (pary o tej samej nazwie są wykrywane same). Dwie kolumny oddzielone średnikiem, bez nagłówka:
        numer pociągu głównego ; numer części odłączanej albo dołączanej (może zawierać *)
        460;16171
"""
import csv
import difflib
import fnmatch
import io
import json
import math
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from kolory_linii import dodaj_kolory      # kolory linii ze schematu (plik kolory_linii.py obok tego skryptu)

POLSKIE = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
DNI_TYG = ["monday", "tuesday", "wednesday", "thursday",
           "friday", "saturday", "sunday"]

# kod w dowolnych nawiasach (także źle zamkniętych, np. "(Ua01}"), np. (P92), [Px93]
KOD_NAWIAS = re.compile(r"[\(\[\{]\s*([A-Za-z]{1,3}\d{1,3})\s*[\)\]\}]")
# kod jako osobne słowo z typowym przedrostkiem, np. Ex04, P12, Px93
KOD_SLOWO = re.compile(r"(?<![A-Za-z0-9])((?:Ex|Px|P)\d{1,3})(?![A-Za-z0-9])", re.I)
# dowolny kod "litery+cyfry" jako osobne słowo, np. Ua01 (używany tylko dla kodów już znanych z innych kursów)
KOD_OGOLNY = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,2}\d{2,3})(?![A-Za-z0-9])")
NUMER = re.compile(r"(?<!\d)(\d{2,6}(?:/\d{1,6})?)(?!\d)")
KATEGORIE = {"IC", "EIC", "EIP", "TLK", "EC", "EN", "IR", "D", "KM", "PR", "MP"}


def slug(nazwa):
    nazwa = nazwa.strip().translate(POLSKIE)
    nazwa = re.sub(r"\s+", "_", nazwa)
    return re.sub(r"[^A-Za-z0-9_-]", "", nazwa)


def norm_kod(k):
    return k[0].upper() + k[1:].lower()


def wczytaj_csv(nazwa_pliku):
    plik = Path(nazwa_pliku)
    wiersze = []
    if plik.exists():
        with open(plik, encoding="utf-8-sig", newline="") as f:
            for w in csv.reader(f, delimiter=";"):
                if w and w[0].strip():
                    wiersze.append([x.strip() for x in w])
    return wiersze


def wczytaj_zamienniki():
    wynik, wyswietlane = {}, {}
    for w in wczytaj_csv("zamienniki.csv"):
        if len(w) >= 2 and w[1]:
            wynik[w[0]] = w[1]
            if len(w) >= 3 and w[2]:
                wyswietlane[w[1]] = w[2]
    if wynik:
        print(f"Wczytano {len(wynik)} zamienników z zamienniki.csv")
    return wynik, wyswietlane


def wczytaj_przypisania():
    wynik = [(w[0], w[1]) for w in wczytaj_csv("przypisania_linii.csv") if len(w) >= 2 and w[1]]
    if wynik:
        print(f"Wczytano {len(wynik)} przypisań z przypisania_linii.csv")
    return wynik


def czy_kategoria(kod):
    return re.match(r"[A-Za-z]+", kod).group().upper() in KATEGORIE


def kody_pewne(tekst):
    """Kody linii rozpoznane jednoznacznie (w nawiasach albo z przedrostkiem Ex/Px/P)."""
    wynik = set()
    for rx in (KOD_NAWIAS, KOD_SLOWO):
        for m in rx.finditer(tekst):
            if not czy_kategoria(m.group(1)):
                wynik.add(norm_kod(m.group(1)))
    return wynik


def ustal_linie(tekst, przypisania, znane=()):
    """
    Zwraca (numer pociągu, kod linii lub '', źródło: 'wyjatek' / 'nazwa' / '').
    Wyjątki z pliku mają pierwszeństwo. Dalej: kod w nawiasie, kod z przedrostkiem Ex/Px/P,
    a na końcu dowolny kod, który występuje (pewnie) w nazwach innych kursów (np. Ua01).
    """
    m = NUMER.search(tekst)
    numer = m.group(1) if m else ""
    for wzorzec, kod in przypisania:
        if numer and fnmatch.fnmatchcase(numer, wzorzec):
            return numer, ("" if kod == "-" else kod), "wyjatek"
    for rx in (KOD_NAWIAS, KOD_SLOWO):
        for m in rx.finditer(tekst):
            if not czy_kategoria(m.group(1)):
                return numer, norm_kod(m.group(1)), "nazwa"
    for m in KOD_OGOLNY.finditer(tekst):
        kod = norm_kod(m.group(1))
        if kod in znane and not czy_kategoria(kod):
            return numer, kod, "nazwa"
    return numer, "", ""


def czytaj(zf, nazwa):
    """Zwraca listę słowników z pliku w zipie (lub pustą listę, jeśli pliku brak)."""
    if nazwa not in zf.namelist():
        return []
    with zf.open(nazwa) as f:
        tekst = io.TextIOWrapper(f, encoding="utf-8-sig")
        return list(csv.DictReader(tekst))


def godzina(t):
    h, m = t.strip().split(":")[:2]
    return f"{int(h) % 24:02d}:{m}"


def czas(t):
    """Czas do tabeli kursu; godziny >= 24 zostają (strona zamieni je na 'następnego dnia')."""
    if not t or not t.strip():
        return ""
    h, m = t.strip().split(":")[:2]
    return f"{int(h):02d}:{m}"


def nastepna_doba(t):
    return int(t.strip().split(":")[0]) >= 24


def data_iso(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if d else ""


def haversine_m(lat1, lon1, lat2, lon2):
    """Odległość w metrach między dwoma punktami na kuli ziemskiej."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371000.0 * math.asin(math.sqrt(a))


M_NA_STOPIEN = 6371000.0 * math.pi / 180      # metrów na stopień szerokości geograficznej
DLA, DLO = 0.02, 0.03                          # rozmiar komórki siatki (stopnie)
MAKS_ODLEGLOSC_OD_TRASY = 1500.0               # dalej niż tyle metrów stacja nie jest dopasowywana do trasy


class Ksztalt:
    """Przebieg trasy (shapes.txt) z siatką do szybkiego szukania najbliższego odcinka."""

    def __init__(self, punkty):
        self.p = punkty
        self.cum = [0.0]
        for a, b in zip(punkty, punkty[1:]):
            self.cum.append(self.cum[-1] + haversine_m(a[0], a[1], b[0], b[1]))
        self.siatka = defaultdict(list)
        for i in range(len(punkty) - 1):
            (la1, lo1), (la2, lo2) = punkty[i], punkty[i + 1]
            for cy in range(math.floor(min(la1, la2) / DLA), math.floor(max(la1, la2) / DLA) + 1):
                for cx in range(math.floor(min(lo1, lo2) / DLO), math.floor(max(lo1, lo2) / DLO) + 1):
                    self.siatka[(cy, cx)].append(i)
        self._odwrocony = None

    def odwrocony(self):
        if self._odwrocony is None:
            self._odwrocony = Ksztalt(self.p[::-1])
        return self._odwrocony

    def rzut(self, lat, lon, od_odcinka=0):
        """Zwraca (położenie wzdłuż trasy w metrach, numer odcinka) albo None, gdy punkt jest za daleko."""
        cy, cx = math.floor(lat / DLA), math.floor(lon / DLO)
        kandydaci = set()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                kandydaci.update(self.siatka.get((cy + dy, cx + dx), ()))
        kx = M_NA_STOPIEN * math.cos(math.radians(lat))
        najlepszy = None
        for i in sorted(k for k in kandydaci if k >= od_odcinka):
            (la1, lo1), (la2, lo2) = self.p[i], self.p[i + 1]
            ax, ay = (lo1 - lon) * kx, (la1 - lat) * M_NA_STOPIEN
            bx, by = (lo2 - lon) * kx, (la2 - lat) * M_NA_STOPIEN
            dx_, dy_ = bx - ax, by - ay
            dl2 = dx_ * dx_ + dy_ * dy_
            t = 0.0 if dl2 == 0 else max(0.0, min(1.0, -(ax * dx_ + ay * dy_) / dl2))
            odl = math.hypot(ax + t * dx_, ay + t * dy_)
            if najlepszy is None or odl < najlepszy[0] - 1e-9:
                najlepszy = (odl, i, t)
        if najlepszy is None or najlepszy[0] > MAKS_ODLEGLOSC_OD_TRASY:
            return None
        _, i, t = najlepszy
        return self.cum[i] + t * (self.cum[i + 1] - self.cum[i]), i

    def dystanse(self, punkty):
        """Odległości (km od pierwszej stacji) wzdłuż trasy dla kolejnych stacji albo None."""
        pierwszy, ostatni = self.rzut(*punkty[0]), self.rzut(*punkty[-1])
        if pierwszy is None or ostatni is None:
            return None
        k = self.odwrocony() if pierwszy[0] > ostatni[0] else self    # trasa narysowana w przeciwnym kierunku
        wynik, odcinek, poprzednia = [], 0, 0.0
        for lat, lon in punkty:
            r = k.rzut(lat, lon, odcinek)
            if r is None:
                return None
            poz, odcinek = r
            poz = max(poz, poprzednia)
            poprzednia = poz
            wynik.append(poz)
        return [(x - wynik[0]) / 1000.0 for x in wynik]


def wczytaj_ksztalty(plik_zip, potrzebne):
    """Wczytuje z shapes.txt tylko kształty, które są potrzebne (oszczędza pamięć)."""
    if not potrzebne:
        return {}
    punkty = defaultdict(list)
    with zipfile.ZipFile(plik_zip) as zf:
        if "shapes.txt" not in zf.namelist():
            return {}
        with zf.open("shapes.txt") as f:
            for w in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                sid = w.get("shape_id")
                if sid in potrzebne:
                    try:
                        punkty[sid].append((int(float(w["shape_pt_sequence"])),
                                            float(w["shape_pt_lat"]), float(w["shape_pt_lon"])))
                    except (KeyError, ValueError):
                        continue
    wynik = {}
    for sid, lista in punkty.items():
        lista.sort(key=lambda x: x[0])
        pts = [(a, b) for _, a, b in lista]
        if len(pts) >= 2:
            wynik[sid] = Ksztalt(pts)
    return wynik


def odleglosc_prosta(punkty):
    """Odległości w linii prostej (km od pierwszej stacji); None dla stacji bez współrzędnych."""
    wynik, suma, poprz = [], 0.0, None
    for pkt in punkty:
        if pkt is None:
            wynik.append(None)
            continue
        if poprz is not None:
            suma += haversine_m(poprz[0], poprz[1], pkt[0], pkt[1])
        poprz = pkt
        wynik.append(suma / 1000.0)
    return wynik


def znak(x):
    return (x > 0) - (x < 0)


def kierunki_linii(kursy_linii):
    """
    Dzieli pociągi jednej linii na dwa przeciwne kierunki (+1 / -1), 0 = nie da się ustalić.
    Który kierunek jest +1, a który -1, jest dowolne; liczy się tylko, że przeciwne
    pociągi trafiają do różnych grup.

    Metoda: najdłuższy kurs wyznacza kolejność stacji (pozycje 0, 1, 2...). Kolejne kursy
    są porównywane z tą kolejnością; stacje spoza niej (odnogi, przedłużenia za węzłem)
    dostają pozycje przed początkiem lub za końcem, więc działa to także dla linii
    rozwidlonych na obu końcach.
    """
    sekw = {}
    for nr, r in kursy_linii.items():
        s = []
        for p in r["t"]:
            if p[0] and (not s or s[-1] != p[0]):
                s.append(p[0])
        sekw[nr] = s

    kolejnosc = sorted(sekw, key=lambda nr: (-len(set(sekw[nr])), int(nr)))
    poz = {}
    wynik = {}

    def przetworz(nr):
        s = sekw[nr]
        if not s:
            return 0
        if not poz:
            for i, st in enumerate(s):
                poz.setdefault(st, float(i))
            return 1
        znane = [i for i, st in enumerate(s) if st in poz]
        d = 0
        if len(znane) >= 2:
            suma = sum(znak(poz[s[b]] - poz[s[a]]) for a, b in zip(znane, znane[1:]))
            d = znak(suma)
        elif len(znane) == 1:
            i0 = znane[0]
            p0 = poz[s[i0]]
            lo, hi = min(poz.values()), max(poz.values())
            wysoko = p0 >= (lo + hi) / 2
            po, przed = i0 < len(s) - 1, i0 > 0
            if po and not przed:        # pociąg odjeżdża od znanej stacji poza znaną część
                d = 1 if wysoko else -1
            elif przed and not po:      # pociąg wjeżdża na znaną część
                d = -1 if wysoko else 1
        if d != 0:                      # zapamiętujemy pozycje nowych stacji
            for i, st in enumerate(s):
                if st in poz:
                    continue
                przed_k = max((k for k in znane if k < i), default=None)
                po_k = min((k for k in znane if k > i), default=None)
                if przed_k is not None and po_k is not None:
                    pa, pb = poz[s[przed_k]], poz[s[po_k]]
                    poz[st] = pa + (pb - pa) * (i - przed_k) / (po_k - przed_k)
                elif przed_k is not None:
                    poz[st] = poz[s[przed_k]] + d * (i - przed_k)
                elif po_k is not None:
                    poz[st] = poz[s[po_k]] - d * (po_k - i)
        return d

    for nr in kolejnosc:
        wynik[nr] = przetworz(nr)
    for _ in range(2):                  # kursy, które wcześniej nie miały punktu zaczepienia
        for nr in kolejnosc:
            if wynik[nr] == 0:
                wynik[nr] = przetworz(nr)
    return wynik


# ===== pociągi powiązane (część wagonów odłącza się albo dołącza po drodze) =====
NIEDZIELONE = {"Ex03"}          # linie, których pociągi nigdy nie są dzielone
MAKS_PRZERWA = 60               # min między przyjazdem a odjazdem części na stacji rozłączenia / połączenia
MAKS_PRZERWA_RECZNA = 180       # to samo dla par z powiazane.csv


def min_gtfs(t):
    h, m = t.strip().split(":")[:2]
    return int(h) * 60 + int(m)


def przesun(st, doby):
    wynik = dict(st)
    for pole in ("arrival_time", "departure_time"):
        t = (st.get(pole) or "").strip()
        if t and doby:
            m = min_gtfs(t) + doby * 1440
            wynik[pole] = f"{m // 60:02d}:{m % 60:02d}:00"
    return wynik


def daty_serwisu(sid, calendar, wyjatki):
    daty = set()
    c = calendar.get(sid)
    if c:
        d, do = (datetime.strptime(c[x], "%Y%m%d").date() for x in ("start_date", "end_date"))
        while d <= do:
            if c.get(DNI_TYG[d.weekday()]) == "1":
                daty.add(d)
            d += timedelta(days=1)
    w = wyjatki.get(sid, {"dod": [], "wyl": []})
    for x in w["dod"]:
        daty.add(datetime.strptime(x, "%Y%m%d").date())
    for x in w["wyl"]:
        daty.discard(datetime.strptime(x, "%Y%m%d").date())
    return daty


def nazwa_wlasna(trip, trasa):
    """Nazwa pociągu bez kategorii, numeru i kodu linii, np. "malinowski"; "" dla pociągów bez nazwy."""
    t = trip.get("trip_short_name") or trasa.get("route_short_name", "")
    t = KOD_SLOWO.sub(" ", KOD_NAWIAS.sub(" ", NUMER.sub(" ", t)))
    return " ".join(s for s in t.split() if s.upper() not in KATEGORIE).lower()


def polacz_sklady(kursy, trips, routes, stops, calendar, wyjatki, wstepne):
    """
    Krótki kurs części składu (od stacji rozłączenia albo do stacji połączenia) dostaje pełną trasę
    razem z odcinkiem pociągu głównego. Zmienia kursy, trips, wyjatki i wstepne.
    Zwraca: czesci (kurs -> odcinki do liczenia odległości) i wspolne (kurs -> (kurs główny, od, do):
    pozycje przystanków, z których odjeżdża się razem z pociągiem głównym).
    """
    reczne = [(w[0], w[1]) for w in wczytaj_csv("powiazane.csv") if len(w) >= 2 and w[1]]
    info = {}
    for tid in wstepne:
        trip = trips[tid]
        numer, kod, _ = wstepne[tid]
        info[tid] = {
            "numer": numer, "kod": kod,
            "nazwa": nazwa_wlasna(trip, routes.get(trip["route_id"], {})),
            "st": [st for _, st in kursy[tid]],
            "stacje": [stops.get(st["stop_id"], "") for _, st in kursy[tid]],
            "shape": trip.get("shape_id", ""),
            "daty": daty_serwisu(trip.get("service_id", ""), calendar, wyjatki),
        }
    po_stacji = defaultdict(list)            # stacja pośrednia -> [(kurs, pozycja)]
    for tid, a in info.items():
        for i in range(1, len(a["st"]) - 1):
            po_stacji[a["stacje"][i]].append((tid, i))

    def para_reczna(glowny, czesc):
        return any(fnmatch.fnmatchcase(glowny, g) and fnmatch.fnmatchcase(czesc, c) for g, c in reczne)

    czesci, wspolne, znalezione, licznik = {}, {}, set(), 0
    for tid, b in info.items():
        kandydaci = []
        for dolacza in (False, True):        # False: odłącza się na początku B, True: dołącza na końcu B
            x = -1 if dolacza else 0
            for atid, i in po_stacji.get(b["stacje"][x], []):
                a = info[atid]
                reczna = para_reczna(a["numer"], b["numer"])
                if atid == tid or not (reczna or (b["nazwa"] and b["nazwa"] == a["nazwa"])):
                    continue
                if a["kod"] in NIEDZIELONE or b["kod"] in NIEDZIELONE:
                    continue
                # druga część musi jechać w inne miejsce niż pociąg główny
                if b["stacje"][0 if dolacza else -1] in a["stacje"]:
                    continue
                ta = a["st"][i].get("departure_time" if dolacza else "arrival_time")
                tb = b["st"][x].get("arrival_time" if dolacza else "departure_time")
                if not ta or not tb:
                    continue
                roznica = min_gtfs(ta) - min_gtfs(tb) if dolacza else min_gtfs(tb) - min_gtfs(ta)
                przerwa = roznica % 1440
                if przerwa > (MAKS_PRZERWA_RECZNA if reczna else MAKS_PRZERWA):
                    continue
                kandydaci.append((przerwa, atid, i, dolacza, (przerwa - roznica) // 1440))
        if not kandydaci:
            continue
        zostaje = set(b["daty"])
        baza = trips[tid]

        def nowy_kurs(nowy, daty, przystanki, headsign):
            nonlocal licznik
            licznik += 1
            sid = f"powiazane:{licznik}"
            wyjatki[sid] = {"dod": sorted(d.strftime("%Y%m%d") for d in daty), "wyl": []}
            trips[nowy] = dict(baza, service_id=sid, trip_headsign=headsign)
            kursy[nowy] = list(enumerate(przystanki))
            wstepne[nowy] = wstepne[tid]

        for _, atid, i, dolacza, doby in sorted(kandydaci, key=lambda k: (k[0], k[1])):
            a = info[atid]
            przes = timedelta(days=doby)
            if dolacza:                      # daty i godziny w dobie części B
                wziete = {d for d in zostaje if d + przes in a["daty"]}
            else:                            # daty i godziny w dobie pociągu głównego
                wziete = {d - przes for d in zostaje if d - przes in a["daty"]}
            if not wziete:
                continue
            nowy = f"{tid}+{atid}"
            headsign = baza.get("trip_headsign", "")
            if dolacza:
                wezel = dict(b["st"][-1], departure_time=przesun(a["st"][i], doby)["departure_time"])
                przystanki = b["st"][:-1] + [wezel] + [przesun(s, doby) for s in a["st"][i + 1:]]
                if headsign == b["stacje"][-1]:
                    headsign = a["stacje"][-1]
                odcinki = [(b["shape"], b["st"]), (a["shape"], a["st"][i:])]
                wspolne[nowy] = (atid, len(b["st"]) - 1, len(przystanki))
                zostaje -= wziete
            else:
                wezel = dict(a["st"][i], departure_time=przesun(b["st"][0], doby)["departure_time"])
                przystanki = a["st"][:i] + [wezel] + [przesun(s, doby) for s in b["st"][1:]]
                odcinki = [(a["shape"], a["st"][:i + 1]), (b["shape"], b["st"])]
                wspolne[nowy] = (atid, 0, i)
                zostaje -= {d + przes for d in wziete}
            nowy_kurs(nowy, wziete, przystanki, headsign)
            czesci[nowy] = [(sh, [s["stop_id"] for s in st]) for sh, st in odcinki]
            znalezione.add((a["numer"], b["numer"], b["stacje"][-1 if dolacza else 0],
                            "dołącza" if dolacza else "odłącza"))
        if zostaje == b["daty"]:
            continue
        if zostaje:                          # dni, w które część jedzie bez pociągu głównego
            nowy_kurs(tid + "+sam", zostaje, b["st"], baza.get("trip_headsign", ""))
        del kursy[tid]
    if znalezione:
        print(f"Pociągi powiązane ({len(znalezione)} par):")
        for g, c, stacja, co in sorted(znalezione):
            print(f"   {c} {co} ({g}), {stacja}")
    return czesci, wspolne


def elementy_grupy(sciezka, id_grupy):
    korzen = ET.parse(sciezka).getroot()
    grupa = next((e for e in korzen.iter() if e.get("id") == id_grupy), None)
    if grupa is None:
        print(f"Uwaga: w SVG nie ma grupy o id '{id_grupy}'.")
        return []
    return [e.get("id") for e in grupa.iter() if e.get("id") and e.get("id") != id_grupy]


def kody_linii_z_svg(sciezka):
    kody = set()
    for i in elementy_grupy(sciezka, "linie"):
        m = re.match(r"^([A-Za-z]+\d+)[a-z]*$", i)
        if m:
            kody.add(m.group(1))
    return kody


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)

    plik_zip, folder = sys.argv[1], Path(sys.argv[2])
    svg = sys.argv[3] if len(sys.argv) > 3 else None
    folder.mkdir(exist_ok=True)
    (folder / "linie").mkdir(exist_ok=True)
    (folder / "inne").mkdir(exist_ok=True)
    zamienniki, wyswietlane = wczytaj_zamienniki()
    przypisania = wczytaj_przypisania()

    with zipfile.ZipFile(plik_zip) as zf:
        stops_wiersze = czytaj(zf, "stops.txt")
        stops = {s["stop_id"]: s["stop_name"] for s in stops_wiersze}
        ma_ksztalty = "shapes.txt" in zf.namelist()
        routes = {r["route_id"]: r for r in czytaj(zf, "routes.txt")}
        trips = {t["trip_id"]: t for t in czytaj(zf, "trips.txt")}
        calendar = {c["service_id"]: c for c in czytaj(zf, "calendar.txt")}
        cal_dates = czytaj(zf, "calendar_dates.txt")
        stop_times = czytaj(zf, "stop_times.txt")
        agencje_txt = czytaj(zf, "agency.txt")
    wspolrzedne = {}
    for w in stops_wiersze:
        try:
            wspolrzedne[w["stop_id"]] = (float(w["stop_lat"]), float(w["stop_lon"]))
        except (KeyError, ValueError, TypeError):
            pass
    ma_dystans = any((st.get("shape_dist_traveled") or "").strip() for st in stop_times[:5000])
    ma_wspolrzedne = any((s.get("stop_lat") or "").strip() for s in stops_wiersze[:500])

    # --- przewoźnicy ---
    agencje = {}
    for a in agencje_txt:
        aid = a.get("agency_id", "")
        agencje[aid] = a.get("agency_name", "") or aid
    if not agencje:
        print("Uwaga: brak agency.txt, wszystkie pociągi traktuję jako jednego przewoźnika.")

    def przewoznik_trasy(trasa):
        aid = trasa.get("agency_id", "")
        nazwa = agencje.get(aid) or (next(iter(agencje.values())) if len(agencje) == 1 else "") or aid or "Inni"
        pid = slug(aid) or slug(nazwa) or "inni"
        return pid, nazwa

    nazwy_przew = {}
    for r in routes.values():
        pid, nazwa = przewoznik_trasy(r)
        nazwy_przew[pid] = nazwa
    if not nazwy_przew:
        nazwy_przew["inni"] = "Inni"

    # wyjątki od kalendarza: 1 = dodatkowy dzień kursowania, 2 = kurs odwołany
    wyjatki = defaultdict(lambda: {"dod": [], "wyl": []})
    for c in cal_dates:
        typ = c.get("exception_type", "").strip()
        if typ == "1":
            wyjatki[c["service_id"]]["dod"].append(c["date"])
        elif typ == "2":
            wyjatki[c["service_id"]]["wyl"].append(c["date"])

    kursy = defaultdict(list)
    for st in stop_times:
        kursy[st["trip_id"]].append((int(st["stop_sequence"]), st))
    for lista in kursy.values():
        lista.sort(key=lambda x: x[0])

    # przewoźnik domyślny: PKP Intercity (po nazwie) albo ten z największą liczbą kodów linii
    domyslny = next((p for p, n in nazwy_przew.items() if re.search(r"intercity|pkp\s*ic", n, re.I)), None)
    if domyslny is None:
        licznik = Counter()
        for trip_id in kursy:
            trip = trips.get(trip_id)
            if not trip:
                continue
            trasa = routes.get(trip["route_id"], {})
            tekst = " ".join(x for x in [trasa.get("route_short_name", ""), trip.get("trip_short_name", ""),
                                         trip.get("trip_headsign", "")] if x)
            if ustal_linie(tekst, [])[1]:
                licznik[przewoznik_trasy(trasa)[0]] += 1
        domyslny = licznik.most_common(1)[0][0] if licznik else next(iter(nazwy_przew))
    print(f"Przewoźnik domyślny (z liniami): {nazwy_przew[domyslny]} [{domyslny}]")

    def tekst_kursu(trip, trasa):
        return " ".join(x for x in [trasa.get("route_short_name", ""), trasa.get("route_long_name", ""),
                                    trip.get("trip_short_name", ""), trip.get("trip_headsign", "")] if x)

    domyslne_kursy = [t for t in kursy if t in trips
                      and przewoznik_trasy(routes.get(trips[t]["route_id"], {}))[0] == domyslny]
    ksztalty = wczytaj_ksztalty(plik_zip, {trips[t].get("shape_id", "") for t in domyslne_kursy} - {""})
    print(f"Wczytano {len(ksztalty)} kształtów tras (shapes.txt) dla kursów {nazwy_przew[domyslny]}")
    cache_dystansow = {}
    liczniki_dystansow = Counter()
    wpisy_taboru = [(w[0], w[1]) for w in wczytaj_csv("tabor.csv") if len(w) >= 2 and w[1]]
    znane = set()
    for t in domyslne_kursy:
        znane |= kody_pewne(tekst_kursu(trips[t], routes.get(trips[t]["route_id"], {})))
    wstepne = {t: ustal_linie(tekst_kursu(trips[t], routes.get(trips[t]["route_id"], {})), przypisania, znane)
               for t in domyslne_kursy}
    # ten sam numer pociągu, a część kursów bez kodu w nazwie: przejmują kod pozostałych
    po_numerze = defaultdict(Counter)
    for numer, kod, zrodlo in wstepne.values():
        if numer and kod:
            po_numerze[numer][kod] += 1
    z_numeru = 0
    for t, (numer, kod, zrodlo) in list(wstepne.items()):
        if not kod and not zrodlo and numer and len(po_numerze[numer]) == 1:
            wstepne[t] = (numer, next(iter(po_numerze[numer])), "numer")
            z_numeru += 1
    if z_numeru:
        print(f"Kursy przypisane do linii na podstawie numeru pociągu: {z_numeru}")

    czesci, wspolne = polacz_sklady(kursy, trips, routes, stops, calendar, wyjatki, wstepne)
    nr_wg_tripu, do_oznaczenia = {}, []

    def licz_dystanse(shape_id, stop_ids):
        klucz_d = (shape_id, tuple(stop_ids))
        if klucz_d not in cache_dystansow:
            punkty = [wspolrzedne.get(x) for x in stop_ids]
            km, dokladne = None, False
            if all(punkty) and ksztalty.get(shape_id):
                km = ksztalty[shape_id].dystanse(punkty)
                dokladne = km is not None
            if km is None and any(punkty):
                km = odleglosc_prosta(punkty)
            cache_dystansow[klucz_d] = (km, dokladne)
        return cache_dystansow[klucz_d]

    indeksy = {}

    def indeks_serwisu(sid):
        if sid not in indeksy:
            indeksy[sid] = str(len(indeksy) + 1)
        return indeksy[sid]

    def id_stacji(nazwa):
        return zamienniki.get(nazwa.strip(), slug(nazwa))

    odjazdy = defaultdict(list)             # (przewoznik, stacja) -> odjazdy
    stacja_linie = defaultdict(set)         # (przewoznik, stacja) -> kody linii (także przy końcu trasy)
    nazwy = {}
    pliki_linii = defaultdict(dict)         # kod linii -> {nr kursu: dane}
    pliki_inne = defaultdict(dict)          # przewoźnik -> {nr kursu: dane}
    liczba_kursow = Counter()               # kod linii -> kursy
    kursy_przew = Counter()                 # przewoźnik -> kursy
    bez_linii_przew = Counter()             # przewoźnik -> kursy bez linii
    bez_linii = {}
    nr_kursu = 0

    for trip_id, lista in kursy.items():
        trip = trips.get(trip_id)
        if not trip:
            continue
        trasa = routes.get(trip["route_id"], {})
        pid, _ = przewoznik_trasy(trasa)
        numer_wlasny = trip.get("trip_short_name") or trasa.get("route_short_name", "")
        nazwa_pociagu = " ".join(x for x in [trasa.get("route_short_name", ""), numer_wlasny,
                                             trip.get("trip_headsign", "")] if x)
        tekst = " ".join(x for x in [trasa.get("route_short_name", ""), trasa.get("route_long_name", ""),
                                     trip.get("trip_short_name", ""), trip.get("trip_headsign", "")] if x)
        numer, kod, _ = wstepne[trip_id] if pid == domyslny else ("", "", "")
        koniec = stops.get(lista[-1][1]["stop_id"], "")
        idx = indeks_serwisu(trip.get("service_id", ""))
        nr_kursu += 1
        k = str(nr_kursu)
        nr_wg_tripu[trip_id] = k
        kursy_przew[pid] += 1

        przystanki = []
        for _, st in lista:
            nazwa = stops.get(st["stop_id"], "")
            przystanki.append([id_stacji(nazwa) if nazwa else "", nazwa,
                               czas(st.get("arrival_time")), czas(st.get("departure_time"))])
        rekord = {"p": nazwa_pociagu, "s": idx, "t": przystanki}
        if pid == domyslny:
            odcinki = czesci.get(trip_id) or [(trip.get("shape_id", ""), [st["stop_id"] for _, st in lista])]
            km, dokladne = licz_dystanse(*odcinki[0])
            for odcinek in odcinki[1:]:
                km2, dokladne2 = licz_dystanse(*odcinek)
                if km and km2 and km[-1] is not None:
                    km = km + [None if x is None else km[-1] + x for x in km2[1:]]
                else:
                    km = None
                dokladne = dokladne and dokladne2
            if km:
                for pr, x in zip(przystanki, km):
                    pr.append(None if x is None else round(x, 2))
                rekord["g"] = 1 if dokladne else 0
                liczniki_dystansow["dokładna" if dokladne else "w linii prostej"] += 1
            else:
                liczniki_dystansow["brak"] += 1
            for wzorzec, opis in wpisy_taboru:
                if numer and fnmatch.fnmatchcase(numer, wzorzec):
                    rekord["tb"] = opis
                    break
        if kod:
            pliki_linii[kod][k] = rekord
        else:
            pliki_inne[pid][k] = rekord
            bez_linii_przew[pid] += 1
            if pid == domyslny:
                klucz = (numer, nazwa_pociagu)
                if klucz not in bez_linii:
                    bez_linii[klucz] = [f"{stops.get(lista[0][1]['stop_id'], '')} - {koniec}", 0,
                                        frozenset(p[0] for p in przystanki if p[0])]
                bez_linii[klucz][1] += 1
        liczba_kursow[kod] += 1

        for i, (_, st) in enumerate(lista):
            nazwa_stacji = stops.get(st["stop_id"])
            if not nazwa_stacji:
                continue
            s = id_stacji(nazwa_stacji)
            nazwy[s] = wyswietlane.get(s, nazwa_stacji)
            if kod:
                stacja_linie[(pid, s)].add(kod)
            if i == len(lista) - 1:
                continue
            t = st.get("departure_time") or st.get("arrival_time")
            if not t:
                continue
            o = {"godzina": godzina(t), "_sort": t, "stacja": nazwa_stacji,
                 "pociag": nazwa_pociagu, "kierunek": koniec, "s": idx, "k": k}
            if kod:
                o["l"] = kod
            if nastepna_doba(t):
                o["n"] = 1
            odjazdy[(pid, s)].append(o)
            glowny, od, do = wspolne.get(trip_id, ("", 0, 0))
            if od <= i < do:
                do_oznaczenia.append((o, glowny))

    for o, glowny in do_oznaczenia:          # "w": kurs pociągu głównego, z którym ten jedzie razem
        if glowny in nr_wg_tripu:
            o["w"] = nr_wg_tripu[glowny]

    # kierunki pociągów na liniach
    kier = {kod: kierunki_linii(k_linii) for kod, k_linii in pliki_linii.items()}
    for kod, k_linii in pliki_linii.items():
        for nr, rekord in k_linii.items():
            d = kier[kod].get(nr, 0)
            if d:
                rekord["d"] = d
    for lista in odjazdy.values():
        for o in lista:
            if "l" in o:
                d = kier[o["l"]].get(o["k"], 0)
                if d:
                    o["d"] = d

    # zapis plików stacji (po jednym na przewoźnika i stację)
    klucze = set(odjazdy) | {k for k, v in stacja_linie.items() if v}
    liczba_stacji = Counter()
    for (pid, s) in klucze:
        lista = odjazdy.get((pid, s), [])
        lista.sort(key=lambda o: [int(x) for x in o["_sort"].split(":")])
        for o in lista:
            o.pop("_sort", None)
        (folder / pid).mkdir(exist_ok=True)
        with open(folder / pid / f"{s}.json", "w", encoding="utf-8") as f:
            json.dump({"id": s, "nazwa": nazwy[s], "linie": sorted(stacja_linie.get((pid, s), [])),
                       "odjazdy": lista}, f, ensure_ascii=False)
        liczba_stacji[pid] += 1

    with open(folder / "stacje.json", "w", encoding="utf-8") as f:
        json.dump(dict(sorted(nazwy.items())), f, ensure_ascii=False, indent=1)

    for kod, k_linii in pliki_linii.items():
        with open(folder / "linie" / f"{kod}.json", "w", encoding="utf-8") as f:
            json.dump({"kod": kod, "kursy": k_linii}, f, ensure_ascii=False)
    # spis linii dla strony linie.html (GitHub Pages nie pokazuje listy plików w folderze)
    spis_linii = []
    for kod, k_linii in sorted(pliki_linii.items()):
        najdluzszy = max(k_linii.values(), key=lambda r: len(r["t"]))
        numery = {ustal_linie(r["p"], [])[0] for r in k_linii.values()}
        od, do = najdluzszy["t"][0][1], najdluzszy["t"][-1][1]
        # inne stacje, w których zaczynają lub kończą się kursy (rozgałęzienia linii), od najczęstszych
        konce = {}
        for r in k_linii.values():
            for s in (r["t"][0], r["t"][-1]):
                konce[s[1]] = konce.get(s[1], 0) + 1
        takze = [n for n, _ in sorted(konce.items(), key=lambda x: -x[1]) if n not in (od, do)]
        spis_linii.append({"kod": kod, "kursow": len(k_linii), "pociagow": len(numery),
                           "od": od, "do": do, "takze": takze})
    if svg:
        print()
        dodaj_kolory(spis_linii, svg)
    else:
        print("\nBez schematu SVG: linie.json powstaje bez kolorów linii (podaj schemat.svg jako trzeci argument).")
    with open(folder / "linie.json", "w", encoding="utf-8") as f:
        json.dump(spis_linii, f, ensure_ascii=False, indent=1)
    for pid, k_inne in pliki_inne.items():
        with open(folder / "inne" / f"{pid}.json", "w", encoding="utf-8") as f:
            json.dump({"kod": "", "przewoznik": pid, "kursy": k_inne}, f, ensure_ascii=False)

    przew = [{"id": p, "nazwa": nazwy_przew.get(p, p), "domyslny": p == domyslny,
              "kursow": kursy_przew[p], "bez_linii": bez_linii_przew[p]} for p in kursy_przew]
    przew.sort(key=lambda x: (not x["domyslny"], -x["kursow"]))
    with open(folder / "przewoznicy.json", "w", encoding="utf-8") as f:
        json.dump(przew, f, ensure_ascii=False, indent=1)

    # podpowiedzi: linia, której kursy mają najbardziej podobny zestaw stacji
    zbiory_linii = {kod: {frozenset(p[0] for p in r["t"] if p[0]) for r in k_linii.values()}
                    for kod, k_linii in pliki_linii.items()}

    def podpowiedz(zbior):
        oceny = []
        for kod, zbiory in zbiory_linii.items():
            najlepsza = max((len(zbior & z) / len(zbior | z) for z in zbiory if zbior | z), default=0.0)
            oceny.append((najlepsza, kod))
        oceny.sort(reverse=True)
        if not oceny:
            return "", 0.0, 0.0
        return oceny[0][1], oceny[0][0], (oceny[1][0] if len(oceny) > 1 else 0.0)

    propozycje = defaultdict(set)
    with open(folder / "bez_linii.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["numer", "nazwa", "relacja", "liczba_kursow", "podpowiedz_linii", "zgodnosc_tras", "linia (uzupelnij)"])
        for (numer, nazwa), (rel, ile, zbior) in sorted(bez_linii.items(), key=lambda x: -x[1][1]):
            kod, j1, j2 = podpowiedz(zbior) if zbior else ("", 0.0, 0.0)
            w.writerow([numer, nazwa, rel, ile, kod if j1 >= 0.5 else "", f"{j1:.2f}" if j1 >= 0.5 else "", ""])
            if numer and kod and j1 >= 0.85 and j1 - j2 >= 0.1:
                propozycje[numer].add(kod)
    with open(folder / "propozycje_przypisan.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        for numer, kody in sorted(propozycje.items()):
            if len(kody) == 1:
                w.writerow([numer, next(iter(kody))])

    serwisy, daty = {}, []
    for sid, idx in indeksy.items():
        c = calendar.get(sid)
        w = wyjatki.get(sid, {"dod": [], "wyl": []})
        od = c["start_date"] if c else ""
        do = c["end_date"] if c else ""
        serwisy[idx] = {
            "m": "".join("1" if c and c.get(k) == "1" else "0" for k in DNI_TYG),
            "od": od, "do": do, "dod": sorted(w["dod"]), "wyl": sorted(w["wyl"]),
        }
        daty += [d for d in [od, do] + w["dod"] if d]
    zakres = [data_iso(min(daty)), data_iso(max(daty))] if daty else ["", ""]
    with open(folder / "services.json", "w", encoding="utf-8") as f:
        json.dump({"zakres": zakres, "serwisy": serwisy}, f, ensure_ascii=False)

    print(f"Gotowe. Rozkład obejmuje daty: {zakres[0]} – {zakres[1]}")
    print(f"\nPrzewoźnicy ({len(przew)}):")
    for p in przew:
        print(f"   {p['nazwa']} [{p['id']}]: {p['kursow']} kursów, {liczba_stacji[p['id']]} stacji"
              + ("  <- domyślny" if p["domyslny"] else ""))

    kody_gtfs = {k: n for k, n in liczba_kursow.items() if k}
    print(f"\nLinie znalezione w danych: {len(kody_gtfs)}")
    print("   " + ", ".join(f"{k} ({n})" for k, n in sorted(kody_gtfs.items())))
    print(f"Pociągi {nazwy_przew[domyslny]} bez linii: {len(bez_linii)} różnych pociągów, "
          f"lista z podpowiedziami: {folder / 'bez_linii.csv'}; "
          f"pewne propozycje przypisań ({len(propozycje)}): {folder / 'propozycje_przypisan.csv'}")
    if liczniki_dystansow:
        print(f"Odległości kursów {nazwy_przew[domyslny]}: z dokładnej geometrii: {liczniki_dystansow['dokładna']}, "
              f"w linii prostej (przybliżone): {liczniki_dystansow['w linii prostej']}, "
              f"bez współrzędnych: {liczniki_dystansow['brak']}")
    print("\nDane do odległości i prędkości w pliku GTFS: "
          f"shapes.txt: {'tak' if ma_ksztalty else 'nie'}, "
          f"shape_dist_traveled w stop_times: {'tak' if ma_dystans else 'nie'}, "
          f"współrzędne przystanków: {'tak' if ma_wspolrzedne else 'nie'}")

    if svg:
        # części jednej stacji (Kutno, Kutno-2, Kutno-3) liczą się jako jedna stacja
        ids = sorted({re.sub(r"-\d+$", "", i) for i in elementy_grupy(svg, "stacje")})
        maja = {s for (p, s) in klucze if p == domyslny}
        brak = [i for i in ids if i not in maja]
        print(f"\nStacje ze schematu: {len(ids)}, z danymi ({nazwy_przew[domyslny]}): "
              f"{len(ids) - len(brak)}, bez danych: {len(brak)}")
        for i in brak:
            propozycje = difflib.get_close_matches(i, sorted(maja), n=3, cutoff=0.6)
            podpowiedz = ("  <- może: " + ", ".join(f"{p} ({nazwy[p]})" for p in propozycje)
                          if propozycje else "")
            print("  ", i, podpowiedz)

        kody_svg = kody_linii_z_svg(svg)
        bez_odcinkow = sorted(set(kody_gtfs) - kody_svg)
        bez_kursow = sorted(kody_svg - set(kody_gtfs))
        print(f"\nLinie na schemacie: {len(kody_svg)}")
        if bez_odcinkow:
            print(f"Linie z kursami, których nie ma na schemacie ({len(bez_odcinkow)}): "
                  + ", ".join(bez_odcinkow))
        if bez_kursow:
            print("Linie ze schematu bez żadnych kursów w danych: " + ", ".join(bez_kursow))


if __name__ == "__main__":
    main()
