// Panel „Zestawienie” na pociag.html. Dane: wyniki/sklady/<b>.json i wyniki/wagony.json
// (z dane_bocznica/polacz_z_gtfs.py). Rysunki i ikony: folder grafiki/. Pociąg zawsze jedzie w lewo.
const IKONY = [['przedzialy', 'przedzialy', 'przedziały'], ['bezprzedzialowe', 'bezprzedzialowe', 'bez przedziałów'],
  ['rowery', 'rower', 'miejsca na rowery'], ['wozek', 'wozek', 'miejsca dla wózków'], ['gniazdka_230V', 'gniazdko', 'gniazdka 230 V'],
  ['USB', 'usb', 'gniazda USB'], ['klimatyzacja', 'klimatyzacja', 'klimatyzacja'], ['wifi', 'wifi', 'Wi-Fi'],
  ['strefa_ciszy', 'cisza', 'strefa ciszy'], ['restauracja_bar', 'restauracja', 'restauracja lub bar'], ['automat', 'automat', 'automat z przekąskami']];

function ikona(id, opis) {
  const NS = 'http://www.w3.org/2000/svg';
  const s = document.createElementNS(NS, 'svg'), u = document.createElementNS(NS, 'use'), t = document.createElementNS(NS, 'title');
  s.setAttribute('class', 'zs-ikona'); s.setAttribute('role', 'img'); s.setAttribute('aria-label', opis);
  t.textContent = opis; u.setAttribute('href', 'grafiki/ikony.svg#' + id); s.append(t, u);
  return s;
}
function rysunek(plik, zastepczy, opis, odbij) {
  const i = new Image();
  i.alt = opis; i.height = 60; i.src = 'grafiki/' + (plik ? encodeURIComponent(plik) : zastepczy);
  if (odbij && plik) i.className = 'zs-lustro';
  i.onerror = () => { i.onerror = null; i.className = ''; i.src = 'grafiki/' + zastepczy; };
  return i;
}
const wZakresie = (zakresy, d) => !zakresy?.length || zakresy.some(z => Array.isArray(z) ? z[0] <= d && d <= z[1] : z === d);

function kartaWagonu(w, typ, odbij, nr) {
  const u = typ.udog || {}, ma = v => v && v.toLowerCase() !== 'nie';
  const k = komorka('div', undefined, 'zs-pojazd');
  const info = komorka('div', undefined, 'zs-info');
  info.append(komorka('b', w.nr || '–', 'zs-nr' + (u.klasa === '1' ? ' zs-nr--1' : '')), komorka('div', typ.series || typ.wagType || ''));
  const ik = komorka('div', undefined, 'zs-ikony');
  const dodaj = (id, opis, v) => { ik.appendChild(ikona(id, opis)); if (/^\d/.test(v)) ik.appendChild(komorka('span', v)); };
  if (ma(u.klasa)) ik.appendChild(ikona('klasa' + u.klasa.replace('/', ''), 'klasa ' + u.klasa));
  for (const [pole, id, opis] of IKONY) if (ma(u[pole])) dodaj(id, opis, u[pole]);
  if (typ.interior) {
    const a = komorka('a'); a.href = 'https://bocznica.eu/consist/' + nr; a.target = '_blank'; a.rel = 'noopener';
    a.appendChild(ikona('uklad', 'układ miejsc na bocznica.eu (nowa karta)')); ik.appendChild(a);
  }
  info.appendChild(ik);
  if (ma(u.miejsca_rezerw_z_uwag)) info.appendChild(komorka('div', 'miejsca do rezerwacji: ' + u.miejsca_rezerw_z_uwag, 'zs-male'));
  if (w.kursuje) info.appendChild(komorka('div', 'kursuje: ' + w.kursuje, 'zs-male'));
  if (w.uwagi?.length) {
    const d = komorka('details', undefined, 'zs-male');
    d.appendChild(komorka('summary', 'Uwagi'));
    w.uwagi.flatMap(linie).forEach(t => d.appendChild(komorka('div', t)));
    info.appendChild(d);
  }
  k.append(rysunek(typ.graf, 'brak_wagonu.svg', 'Wagon ' + (w.nr || ''), odbij), info);
  return k;
}

// "a; b, miejsca c" -> każda informacja w osobnej linii
const linie = t => t.split(/(?<=;)\s*|(?<=,)\s*(?=miejsca\b)/).filter(Boolean);
const relacja = rel => rel.slice(0, 2).join(' – ') +
  (rel.length > 2 ? ' (' + rel.slice(2).join(', ').replace(/^[\s–()-]+|[\s()]+$/g, '') + ')' : '');
const calaTrasa = (v, i) => v.odcinki.every(o => o.grupy.includes(i));

// Legenda pomarańczowej krawędzi z numerami pociągów wziętymi z uwag wagonów
function legenda(v, o) {
  const dzielone = o.grupy.filter(i => v.grupy[i] && !calaTrasa(v, i));
  if (!dzielone.length) return null;
  const numery = new Map();
  for (const i of dzielone) for (const w of v.grupy[i].wagony) for (const u of w.uwagi || [])
    for (const m of u.matchAll(/przełącza\s+(do|z)\s+poc\.\s*(\d+(?:\/\d+)?)/g)) numery.set(m[2], m[1]);
  const box = komorka('span', undefined, 'zs-legenda');
  if (!numery.size) { box.textContent = 'pomarańczowa krawędź: grupa nie jedzie całej trasy'; return box; }
  box.append('pomarańczowa krawędź: ');
  [...numery].forEach(([nr, jak], n) => {
    const a = komorka('a', nr);
    linkDoPociagu(a, nr.split('/')[0]);
    box.append(n ? ', ' : '', jak === 'do' ? 'grupa jedzie dalej innym pociągiem ' : 'grupa dołączona z pociągu ', a);
  });
  return box;
}

// Strona pociągu potrzebuje linii i pełnego numeru, więc szukamy ich w plikach z kursami
async function linkDoPociagu(a, numer) {
  const [spis, przew] = await Promise.all([wczytajPlik('linie.json'), wczytajPlik('przewoznicy.json')]);
  const pid = przew?.find(p => p.domyslny)?.id;
  const zrodla = [...(Array.isArray(spis) ? spis.map(l => l.kod) : []), null];
  for (const kod of zrodla) {
    const dane = await wczytajKursy(kod, pid);
    for (const k of Object.values(dane?.kursy || {})) {
      const n = rozbierzNazwe(k.p, '').numer;
      if (n.split('/')[0] !== numer) continue;
      a.href = 'pociag.html?' + (kod ? 'linia=' + encodeURIComponent(kod) : 'przew=' + encodeURIComponent(pid)) + '&nr=' + n.replace('/', '-');
      return;
    }
  }
}

function pasSkladu(v, o, data, typy, nr) {
  const pas = komorka('div', undefined, 'zs-pas');
  pas.tabIndex = 0; pas.setAttribute('aria-label', 'Skład pociągu, przewijany w poziomie');
  const strzalka = komorka('div', '←', 'zs-kierunek');
  strzalka.title = 'kierunek jazdy'; strzalka.setAttribute('role', 'img'); strzalka.setAttribute('aria-label', 'kierunek jazdy: w lewo');
  pas.appendChild(strzalka);
  const trakcja = o.lok.map(i => v.trakcja[i]).filter(Boolean);
  const zespol = trakcja.some(t => /^(ED|ESD|SD|SN|HRCS)/.test(t.lok));
  if (!zespol) for (const t of new Map(trakcja.map(t => [t.lok, t])).values()) {
    const k = komorka('div', undefined, 'zs-pojazd zs-lok');
    const info = komorka('div', undefined, 'zs-info');
    info.append(komorka('b', t.lok), komorka('div', t.od + ' – ' + t.do, 'zs-male'));
    k.append(rysunek(t.img, 'brak_lok.svg', 'Lokomotywa ' + t.lok), info);
    pas.appendChild(k);
  }
  let grupy = o.grupy.map(i => ({ i, g: v.grupy[i] })).filter(x => x.g);
  if (o.odwr) grupy = grupy.reverse();
  let poprzednia, wagonyEl;
  for (const { i, g } of grupy) {
    let wagony = g.wagony.filter(w => wZakresie(w.zakresy, data));
    if (!wagony.length) continue;
    if (o.odwr) wagony = wagony.slice().reverse();
    const cala = calaTrasa(v, i), opis = relacja(g.rel), klucz = opis + cala;
    if (klucz !== poprzednia) {
      poprzednia = klucz;
      const blokGrupy = komorka('div', undefined, 'zs-grupa' + (cala ? '' : ' zs-grupa--dzielona'));
      wagonyEl = komorka('div', undefined, 'zs-wagony');
      blokGrupy.append(komorka('div', opis, 'zs-relacja'), wagonyEl);
      pas.appendChild(blokGrupy);
    }
    for (const w of wagony)
      wagonyEl.appendChild(kartaWagonu(w, typy[w.w] || {}, !!typy[w.w]?.lustro !== (zespol && o.odwr), nr));
  }
  return pas;
}

// r = kurs ze strony, dni = lista z dniKursowania()
function panelZestawienia(r, dni) {
  const box = komorka('section', undefined, 'zs');
  const glowa = komorka('div', undefined, 'zs-glowa');
  glowa.appendChild(komorka('h2', 'Zestawienie', 'ui-h2'));
  box.appendChild(glowa);
  const tresc = komorka('div', 'Wczytuję skład…');
  box.appendChild(tresc);
  if (!r.b) { tresc.textContent = 'Brak zestawienia dla tego pociągu.'; return box; }
  Promise.all([wczytajPlik('sklady/' + encodeURIComponent(r.b) + '.json'), wczytajPlik('wagony.json')]).then(([sklad, wagony]) => {
    if (!sklad || !wagony) { tresc.textContent = 'Nie udało się wczytać zestawienia.'; return; }
    const numer = (r.nr || r.b).split('/')[0];
    const moje = sklad.warianty.filter(v => v.nr.split('/')[0] === numer);
    const warianty = moje.length ? moje : sklad.warianty;
    const teraz = iso(dzis());
    const jade = dni.filter(x => x.jedzie).map(x => iso(x.d));
    const pole = komorka('input'); pole.type = 'date';
    pole.value = jade.find(d => d >= teraz) || jade[0] || teraz;
    const etykieta = komorka('label', 'Skład na dzień ', 'zs-data'); etykieta.appendChild(pole);
    const widok = komorka('div');
    const rysujDzien = () => {
      const d = pole.value;
      const v = warianty.find(x => x.zakresy?.length && wZakresie(x.zakresy, d)) || warianty.find(x => !x.zakresy?.length);
      if (!v) { widok.replaceChildren(komorka('p', 'Brak zestawienia na ten dzień.', 'ui-opis')); return; }
      widok.replaceChildren(...v.odcinki.flatMap(o => {
        const wiersz = komorka('div', undefined, 'zs-wiersz');
        wiersz.appendChild(komorka('h3', o.od + ' – ' + o.do, 'zs-odcinek'));
        const l = legenda(v, o);
        if (l) wiersz.appendChild(l);
        return [wiersz, pasSkladu(v, o, d, wagony.typy, numer)];
      }));
    };
    pole.onchange = rysujDzien;
    glowa.appendChild(etykieta);
    tresc.replaceChildren(widok);
    rysujDzien();
  });
  return box;
}
