#!/usr/bin/env python3
"""
Dopisuje kolory linii ze schematu (schemat.svg) do wyniki/linie.json.

Każda pozycja w linie.json dostaje dwa nowe pola:
    "kolor": "#ed1c24"   - kolor plakietki / linii na schemacie
    "tekst": "#fff"      - kolor napisu na plakietce (tak jak w SVG)

Skąd bierzemy kolory (kolejność ważności):
  1. grupa "plakietki" - para <rect fill=...> + <text>KOD</text>
  2. grupa "linie"     - atrybut stroke elementów o id typu "P30c", "Px61b", "P03b-2"
     (końcówka z małych liter / "-2" oznacza kolejny odcinek tej samej linii)

Kody są porównywane bez rozróżniania wielkości liter i bez końcówek
(plakietka "P34a" i odcinek "P34b" to linia "P34"), więc "UA01" i "Ua01" to jedno.

Użycie z wiersza poleceń (po uruchomieniu gtfs_na_json.py):
    python kolory_linii.py                       # schemat.svg + wyniki/linie.json
    python kolory_linii.py inny.svg wyniki/linie.json

Użycie z gtfs_na_json.py (zalecane, bo skrypt przy każdym uruchomieniu
nadpisuje linie.json i kolory trzeba dopisać od nowa):
    from kolory_linii import dodaj_kolory
    ...
    dodaj_kolory(linie, 'schemat.svg')      # linie = lista słowników z kluczem "kod"
    # dopiero potem zapis linie.json
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

NS = '{http://www.w3.org/2000/svg}'
DOMYSLNY_TEKST = '#fff'
# litery + cyfry (+ małe litery odcinka) (+ "-2"), np. P12, Px61b, Ex02, P03b-2
WZOR_KODU = re.compile(r'^([A-Za-z]+\d+)[a-z]*(?:-\d+)?$')


def podstawa(kod):
    """'P34a' -> 'P34', 'Px61b' -> 'Px61', 'P03b-2' -> 'P03', inaczej None."""
    m = WZOR_KODU.match((kod or '').strip())
    return m.group(1) if m else None


def klucz(kod):
    """Klucz do porównań: bez końcówek i bez rozróżniania wielkości liter."""
    p = podstawa(kod)
    return p.upper() if p else None


def _atrybut(el, nazwa):
    """Wartość atrybutu albo z style="nazwa:wartość" (Illustrator czasem tak zapisuje)."""
    if el.get(nazwa):
        return el.get(nazwa)
    m = re.search(r'(?:^|;)\s*' + re.escape(nazwa) + r'\s*:\s*([^;]+)', el.get('style') or '')
    return m.group(1).strip() if m else None


def _grupa(root, id_):
    for g in root.iter(NS + 'g'):
        if g.get('id') == id_:
            return g
    return None


def _najczestszy(lista):
    return Counter(lista).most_common(1)[0][0]


def kolory_ze_schematu(sciezka_svg):
    """Zwraca (kolory, ostrzezenia): kolory = {KLUCZ: {'kolor':..., 'tekst':..., 'zrodlo':...}}."""
    root = ET.parse(sciezka_svg).getroot()
    ostrzezenia = []
    kolory = {}

    # 1) plakietki: <rect> a zaraz po nim <text>
    plak = defaultdict(list)       # klucz -> [(kolor, tekst)]
    g = _grupa(root, 'plakietki')
    if g is None:
        ostrzezenia.append('w SVG nie ma grupy "plakietki"')
    else:
        dzieci = list(g)
        for a, b in zip(dzieci, dzieci[1:]):
            if a.tag == NS + 'rect' and b.tag == NS + 'text':
                k = klucz(''.join(b.itertext()).strip())
                kol = _atrybut(a, 'fill')
                if k and kol:
                    plak[k].append((kol.lower(), (_atrybut(b, 'fill') or DOMYSLNY_TEKST).lower()))
    for k, lista in plak.items():
        if len({c for c, _ in lista}) > 1:
            ostrzezenia.append(f'linia {k}: różne kolory plakietek {sorted({c for c, _ in lista})}, biorę najczęstszy')
        kol = _najczestszy([c for c, _ in lista])
        kolory[k] = {'kolor': kol,
                     'tekst': _najczestszy([t for c, t in lista if c == kol]),
                     'zrodlo': 'plakietka'}

    # 2) odcinki linii: uzupełniamy tylko to, czego nie dały plakietki
    odc = defaultdict(list)
    g = _grupa(root, 'linie')
    if g is None:
        ostrzezenia.append('w SVG nie ma grupy "linie"')
    else:
        for el in g:
            k = klucz(el.get('id'))
            kol = _atrybut(el, 'stroke')
            if k and kol and kol.lower() not in ('none', '#fff', '#ffffff'):
                odc[k].append(kol.lower())
    for k, lista in odc.items():
        kol = _najczestszy(lista)
        if k in kolory:
            if kolory[k]['kolor'] != kol:
                ostrzezenia.append(f'linia {k}: kolor plakietki {kolory[k]["kolor"]} != kolor odcinków {kol} (używam plakietki)')
        else:
            kolory[k] = {'kolor': kol, 'tekst': DOMYSLNY_TEKST, 'zrodlo': 'odcinki'}
    return kolory, ostrzezenia


def dodaj_kolory(linie, sciezka_svg='schemat.svg', komunikaty=True):
    """Dopisuje 'kolor' i 'tekst' do każdej pozycji listy linie (słowniki z kluczem 'kod').
    Zwraca listę kodów, dla których nie znaleziono koloru."""
    kolory, ostrzezenia = kolory_ze_schematu(sciezka_svg)
    brak = []
    for l in linie:
        info = kolory.get(klucz(l.get('kod')))
        if info:
            l['kolor'], l['tekst'] = info['kolor'], info['tekst']
        else:
            l.pop('kolor', None)
            l.pop('tekst', None)
            brak.append(l.get('kod'))
    if komunikaty:
        for o in ostrzezenia:
            print('UWAGA:', o)
        print(f'Kolory dopisane: {len(linie) - len(brak)} z {len(linie)} linii.')
        if brak:
            print('Bez koloru (nie ma ich na schemacie):', ', '.join(map(str, brak)))
    return brak


def main():
    svg = sys.argv[1] if len(sys.argv) > 1 else 'schemat.svg'
    plik = sys.argv[2] if len(sys.argv) > 2 else 'wyniki/linie.json'
    with open(plik, encoding='utf-8') as f:
        linie = json.load(f)
    dodaj_kolory(linie, svg)
    with open(plik, 'w', encoding='utf-8') as f:
        json.dump(linie, f, ensure_ascii=False, separators=(',', ':'))
    print('Zapisano', plik)


if __name__ == '__main__':
    main()
