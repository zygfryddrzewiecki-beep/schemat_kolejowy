// Wspólny kod dla wszystkich stron (index.html, linie.html, linia.html, pociag.html, punktualnosc.html).
// Strony ładują go przed własnym skryptem (znacznik script z src="wspolne.js").

const FOLDER_JSON = 'wyniki/';    // folder z plikami JSON ze skryptu gtfs_na_json.py
const MIN_CZAS_ODCINKA = 3;       // minuty: krótsze odcinki między stacjami pomijamy przy szukaniu najwyższej prędkości
                                  // (godziny w rozkładzie są zaokrąglone do minuty, więc wynik byłby przekłamany)

let serwisy = {};        // zasady kursowania (z services.json)
let zakresOd = null, zakresDo = null;

// Wypełnia serwisy i zakres dat na podstawie zawartości services.json
function przygotujSerwisy(sr) {
  for (const k in sr.serwisy) {
    const s = sr.serwisy[k];
    serwisy[k] = { m: s.m, od: s.od, do: s.do, dod: new Set(s.dod), wyl: new Set(s.wyl) };
  }
  if (sr.zakres && sr.zakres[0]) {
    zakresOd = zIso(sr.zakres[0]);
    zakresDo = zIso(sr.zakres[1]);
  }
}

// ===== DATY =====
const DOBA = 86400000;
function iso(d) { return d.toISOString().slice(0, 10); }
function klucz(d) { return iso(d).replace(/-/g, ''); }
function zIso(s) { const [y, m, dz] = s.split('-').map(Number); return new Date(Date.UTC(y, m - 1, dz)); }
function dzis() { const n = new Date(); return new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate())); }
// Czy kurs (zasada kursowania sid) jedzie danego dnia d?
function aktywna(sid, d) {
  const s = serwisy[sid];
  if (!s) return false;
  const k = klucz(d);
  if (s.wyl.has(k)) return false;                 // odwołany w tym dniu
  if (s.dod.has(k)) return true;                  // dodatkowy kurs w tym dniu
  if (!s.od || k < s.od || k > s.do) return false;
  return s.m[(d.getUTCDay() + 6) % 7] === '1';    // dzień tygodnia (Pn=0 ... Nd=6)
}
// ===== /DATY =====

function opisDaty(d) {
  return d.toLocaleDateString('pl-PL', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
}

// ===== drobne narzędzia =====
function komorka(tag, tekst, klasa) {
  const c = document.createElement(tag);
  if (klasa) c.className = klasa;
  if (tekst !== undefined) c.textContent = tekst;
  return c;
}
function male(tekst) { return komorka('span', tekst, 'male'); }
function fmtCzas(t) {   // godziny >= 24 w GTFS to "po północy"
  if (!t) return '';
  const [h, m] = t.split(':');
  return +h >= 24 ? String(+h - 24).padStart(2, '0') + ':' + m + ' (+1)' : t;
}
function odmiana(n) { return n === 1 ? 'pociąg' : (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14)) ? 'pociągi' : 'pociągów'; }
function norm(s) { return String(s || '').toLowerCase().replace(/ł/g, 'l').normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }

const cachePlikow = {};
function wczytajPlik(sciezka) {   // plik JSON albo null, gdy go nie ma
  if (!cachePlikow[sciezka]) {
    cachePlikow[sciezka] = fetch(FOLDER_JSON + sciezka)
      .then(r => (r.ok ? r.json() : null)).catch(() => null);
  }
  return cachePlikow[sciezka];
}
function wczytajKursy(kod, przewId) {   // kursy linii albo pociągi bez linii danego przewoźnika
  return wczytajPlik(kod ? 'linie/' + encodeURIComponent(kod) + '.json'
                         : 'inne/' + encodeURIComponent(przewId) + '.json');
}

function minuty(t) {
  if (!t) return null;
  const [h, m] = t.split(':');
  return +h * 60 + +m;
}
function liczbaPl(x, miejsca) {
  return x.toLocaleString('pl-PL', { minimumFractionDigits: miejsca, maximumFractionDigits: miejsca });
}

// Odległości (km od pierwszej stacji) są piątym elementem każdego przystanku kursu.
// Prędkość handlowa = długość trasy / czas od odjazdu z pierwszej do przyjazdu na ostatnią stację
// (razem z postojami). Prędkość na odcinku = długość odcinka / czas od odjazdu do przyjazdu na kolejną stację.
function statystykiKursu(dane) {
  const t = dane.t;
  if (t.length < 2 || t[0][4] == null) return null;
  const odcinki = [null];
  let najszybszy = null;
  for (let i = 1; i < t.length; i++) {
    const a = t[i - 1], b = t[i];
    const km = (a[4] != null && b[4] != null) ? b[4] - a[4] : null;
    const od = minuty(a[3] || a[2]), dokad = minuty(b[2] || b[3]);
    const czas = (od != null && dokad != null) ? dokad - od : null;
    const v = (km != null && km > 0 && czas != null && czas >= MIN_CZAS_ODCINKA) ? km / (czas / 60) : null;
    odcinki.push({ km, czas, v });
    if (v != null && (!najszybszy || v > najszybszy.v)) najszybszy = { v, i };
  }
  const ostatni = t[t.length - 1];
  const km = ostatni[4] != null ? ostatni[4] - t[0][4] : null;
  const start = minuty(t[0][3] || t[0][2]), koniec = minuty(ostatni[2] || ostatni[3]);
  const czas = (start != null && koniec != null) ? koniec - start : null;
  return { odcinki, najszybszy, km, czas, handlowa: (km != null && czas > 0) ? km / (czas / 60) : null };
}

// ===== nazwy pociągów i opis kalendarza (używane na stronach linii i pociągu) =====
// "IC 13120/1 Karłowicz (P12) Kraków Główny" -> { kat: 'IC', numer: '13120/1', nazwa: 'Karłowicz' }
function rozbierzNazwe(p, ostatniaStacja) {
  const m = p.match(/^(\S+)\s+(\d{2,6}(?:\/\d{1,6})?)\s*(.*)$/);
  if (!m) return { kat: '', numer: '', nazwa: p };
  let reszta = m[3];
  const nawias = reszta.indexOf('(');
  if (nawias >= 0) reszta = reszta.slice(0, nawias);
  else if (ostatniaStacja && reszta.endsWith(ostatniaStacja)) reszta = reszta.slice(0, -ostatniaStacja.length);
  return { kat: m[1], numer: m[2], nazwa: reszta.trim() };
}
// godzina z rozkładu; "34:19" oznacza 10:19 w kolejnej dobie
function godz(t) {
  if (!t) return '';
  const [h, mi] = t.split(':').map(Number);
  return String(h % 24).padStart(2, '0') + ':' + String(mi).padStart(2, '0') + (h >= 24 ? ' (+' + Math.floor(h / 24) + ')' : '');
}
function dataKrotko(k) { return k ? Number(k.slice(6)) + '.' + k.slice(4, 6) + '.' + k.slice(0, 4) : ''; }

// ===== kursowanie pociągu liczone z prawdziwych dat =====
// Zwraca listę {d: data, jedzie: czy któryś z kursów (sidy) jedzie tego dnia} dla całego okresu rozkładu.
function dniKursowania(sidy) {
  const dni = [];
  if (!zakresOd || !zakresDo) return dni;
  for (let d = zakresOd; d <= zakresDo; d = new Date(d.getTime() + DOBA)) dni.push({ d, jedzie: sidy.some(s => aktywna(s, d)) });
  return dni;
}
const DNI_TYG = ['pn', 'wt', 'śr', 'cz', 'pt', 'sb', 'nd'];
const dzienTygodnia = d => (d.getUTCDay() + 6) % 7;   // pn = 0 … nd = 6
function dataPelna(d) { return d.getUTCDate() + '.' + String(d.getUTCMonth() + 1).padStart(2, '0') + '.' + d.getUTCFullYear(); }
function grupujDni(lista) {   // [0,1,2,3,4] -> "pn–pt", [4,6] -> "pt, nd"
  const grupy = [];
  for (const i of lista) { const o = grupy[grupy.length - 1]; if (o && o[1] === i - 1) o[1] = i; else grupy.push([i, i]); }
  return grupy.map(([a, b]) => (a === b ? DNI_TYG[a] : b - a === 1 ? DNI_TYG[a] + ', ' + DNI_TYG[b] : DNI_TYG[a] + '–' + DNI_TYG[b])).join(', ');
}
// Krótki opis po ludzku, np. "pn–pt", "pt, nd, od 28.06.2027 do 29.08.2027", "codziennie"
function opisKursowania(dni) {
  if (!dni.length) return 'brak danych o kalendarzu';
  const jade = dni.filter(x => x.jedzie);
  if (!jade.length) return 'brak kursów w obowiązującym rozkładzie';
  if (jade.length === dni.length) return 'codziennie';
  const od = jade[0].d, do_ = jade[jade.length - 1].d;
  const wOkresie = dni.filter(x => x.d >= od && x.d <= do_);
  const ile = Array(7).fill(0), jedzie = Array(7).fill(0);
  for (const x of wOkresie) { const w = dzienTygodnia(x.d); ile[w]++; if (x.jedzie) jedzie[w]++; }
  const regularne = [0, 1, 2, 3, 4, 5, 6].filter(w => ile[w] && jedzie[w] / ile[w] >= 0.5);
  const wyjatki = wOkresie.filter(x => x.jedzie !== regularne.includes(dzienTygodnia(x.d))).length;
  // okres podajemy tylko, gdy kursowanie zaczyna się lub kończy wyraźnie (ponad tydzień) wewnątrz zakresu rozkładu
  const okres = (od - zakresOd > 7 * DOBA || zakresDo - do_ > 7 * DOBA) ? ', od ' + dataPelna(od) + ' do ' + dataPelna(do_) : '';
  // nieregularnie = brak stałych dni tygodnia albo ponad 25% wyjątków (min. 6 dni: przy krótkim zakresie dat same święta to kilka wyjątków)
  if (!regularne.length || wyjatki > Math.max(0.25 * jade.length, 6)) return 'nieregularnie (' + jade.length + ' z ' + dni.length + ' dni rozkładu)' + okres;
  const dniTxt = regularne.length === 7 ? 'codziennie' : grupujDni(regularne);
  return dniTxt + (wyjatki ? ', z wyjątkami' : '') + okres;
}
// Pasek miesięcy: im ciemniejszy kwadrat, tym więcej dni w miesiącu pociąg jedzie
function paskiMiesiecy(dni) {
  const pasek = document.createElement('div'); pasek.className = 'pasek';
  const lit = ['S', 'L', 'M', 'K', 'M', 'C', 'L', 'S', 'W', 'P', 'L', 'G'];
  const nazwy = ['styczeń', 'luty', 'marzec', 'kwiecień', 'maj', 'czerwiec', 'lipiec', 'sierpień', 'wrzesień', 'październik', 'listopad', 'grudzień'];
  const mies = new Map();
  for (const x of dni) {
    const k = x.d.getUTCFullYear() * 12 + x.d.getUTCMonth();
    const m = mies.get(k) || { rok: x.d.getUTCFullYear(), nr: x.d.getUTCMonth(), razem: 0, jade: 0 };
    m.razem++; if (x.jedzie) m.jade++; mies.set(k, m);
  }
  for (const m of mies.values()) {
    const f = m.jade / m.razem, c = document.createElement('span');
    c.textContent = lit[m.nr];
    c.title = nazwy[m.nr] + ' ' + m.rok + ': ' + m.jade + ' z ' + m.razem + ' dni';
    c.style.background = f > 0 ? 'rgba(0,60,120,' + (0.15 + 0.85 * f).toFixed(2) + ')' : '#eee';
    c.style.color = f > 0.5 ? '#fff' : '#666';
    pasek.appendChild(c);
  }
  return pasek;
}

// ===== drobne pomocniki dla podstron =====
// Tabela z tablic: naglowki = [[tekst, klasa], ...], wiersze = [[komórka, ...], ...] (komórka: tekst albo element DOM),
// klasyWierszy (opcjonalnie) = klasa CSS dla każdego wiersza
function zbudujTabele(naglowki, wiersze, klasyWierszy) {
  const tab = document.createElement('table');
  const g = tab.createTHead().insertRow();
  for (const [t, kl] of naglowki) { const th = document.createElement('th'); th.textContent = t; th.className = kl || ''; g.appendChild(th); }
  const c = tab.createTBody();
  wiersze.forEach((w, n) => {
    const tr = c.insertRow();
    if (klasyWierszy && klasyWierszy[n]) tr.className = klasyWierszy[n];
    w.forEach((kom, i) => {
      const td = tr.insertCell(); td.className = naglowki[i][1] || '';
      if (kom instanceof Node) td.appendChild(kom); else td.textContent = kom;
    });
  });
  return tab;
}
const najdluzszy = lista => lista.reduce((a, b) => (b.t.length > a.t.length ? b : a));

// ===== etap 1: wspólne komponenty nowego wyglądu (klasy .ui-* w styl.css) =====
// Nagłówek: strona nowego typu ma pusty kontener <div id="naglowek" data-aktywna="linie.html"></div>.
// Funkcja wypełnia go automatycznie po wczytaniu strony; strony bez kontenera są pomijane.
const MENU_GLOWNE = [
  { href: 'index.html', tekst: 'Schemat' },
  { href: 'linie.html', tekst: 'Linie' },
  { href: 'punktualnosc.html', tekst: 'Punktualność' },
  { href: 'zrodla.html', tekst: 'Źródła i prawa' },
];
function zbudujNaglowek(kontener, aktywna) {
  if (!kontener) return;
  const wew = document.createElement('div'); wew.className = 'ui-naglowek-w';

  const marka = document.createElement('a'); marka.className = 'ui-marka'; marka.href = 'index.html';
  const znak = document.createElement('span'); znak.className = 'ui-marka-tab'; znak.textContent = 'IC';
  marka.append(znak, document.createTextNode('Połączenia PKP IC'));

  const nav = document.createElement('nav'); nav.className = 'ui-nav'; nav.setAttribute('aria-label', 'Główne');
  for (const m of MENU_GLOWNE) {
    const a = document.createElement('a'); a.href = m.href; a.textContent = m.tekst;
    if (m.href === aktywna) a.setAttribute('aria-current', 'page');
    nav.appendChild(a);
  }
  // przycisk menu (widoczny tylko na telefonie)
  const menu = document.createElement('button'); menu.type = 'button'; menu.className = 'ui-menu-btn';
  menu.textContent = '☰'; menu.setAttribute('aria-label', 'Menu');
  const ustaw = x => { kontener.classList.toggle('otwarte', x); menu.setAttribute('aria-expanded', x); };
  menu.addEventListener('click', () => ustaw(!kontener.classList.contains('otwarte')));
  document.addEventListener('pointerdown', e => { if (!menu.contains(e.target) && !nav.contains(e.target)) ustaw(false); }, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') ustaw(false); });
  menu.setAttribute('aria-expanded', false);

  wew.append(marka, menu, nav);
  kontener.className = 'ui-naglowek';
  kontener.replaceChildren(wew);
}
document.addEventListener('DOMContentLoaded', () => {
  const k = document.getElementById('naglowek');
  if (k) zbudujNaglowek(k, k.dataset.aktywna);
});

// Plakietka linii: kod + kolor z linie.json (kolor/tekst są opcjonalne; bez nich szara).
function plakietka(kod, kolor, kolorTekstu) {
  const s = document.createElement('span');
  s.className = 'ui-plakietka' + (kolor ? '' : ' ui-plakietka--szara');
  if (kolor) s.style.setProperty('--kolor', kolor);
  if (kolorTekstu) s.style.setProperty('--kolor-tekst', kolorTekstu);
  s.textContent = kod;
  return s;
}
// Stan strony w kontenerze: typ 'ladowanie' | 'brak' | 'blad'
function pokazStan(kontener, typ, tekst) {
  const d = document.createElement('div');
  d.className = 'ui-stan' + (typ === 'blad' ? ' ui-stan--blad' : '');
  d.setAttribute('role', typ === 'blad' ? 'alert' : 'status');
  d.textContent = tekst || (typ === 'ladowanie' ? 'Wczytuję…' : typ === 'blad' ? 'Nie udało się wczytać danych.' : 'Brak danych.');
  kontener.replaceChildren(d);
  return d;
}

// ===== panel „Trasa pociągu” (linia.html i pociag.html) =====
// Ustawia panel (rozwinięty na komputerze, zwinięty na telefonie) i zwraca funkcję wczytującą trasy/trasa_<kod>.svg
function panelTrasy() {
  const sekcja = document.getElementById('trasa-sekcja');
  const MARGINES_TRASY = 20;
  sekcja.open = matchMedia('(min-width: 701px)').matches;

  // viewBox = obszar treści + margines; liczony tylko przy otwartej sekcji (ukryty SVG ma zerowe wymiary)
  function dopasujWidok() {
    const svg = sekcja.querySelector('#trasa > svg');
    if (!sekcja.open || !svg) return;
    const b = svg.getBBox(), M = MARGINES_TRASY;
    if (b.width && b.height) svg.setAttribute('viewBox', [b.x - M, b.y - M, b.width + 2 * M, b.height + 2 * M].join(' '));
  }

  // drugi przebieg po załadowaniu czcionki, bo zmienia ona szerokość napisów
  function odswiezWidok() {
    dopasujWidok();
    document.fonts.ready.then(dopasujWidok);
  }
  sekcja.addEventListener('toggle', odswiezWidok);

  async function wczytajTrase(kod) {
    const kontener = document.getElementById('trasa');
    if (!kod) { kontener.textContent = 'Brak widoku trasy dla tego pociągu.'; return; }
    try {
      const res = await fetch('trasy/trasa_' + encodeURIComponent(kod) + '.svg');
      if (!res.ok) throw new Error(res.status);
      const doc = new DOMParser().parseFromString(await res.text(), 'image/svg+xml');
      if (doc.documentElement.nodeName !== 'svg') throw new Error('svg');
      const svg = document.importNode(doc.documentElement, true);
      svg.removeAttribute('width');
      svg.removeAttribute('height');
      svg.setAttribute('role', 'img');
      svg.setAttribute('aria-label', 'Widok trasy linii ' + kod);
      svg.style.cssText = 'display:block;width:100%;height:auto';
      kontener.replaceChildren(svg);
      odswiezWidok();
    } catch {
      kontener.textContent = 'Widok trasy dla tej linii nie jest jeszcze dostępny.';
    }
  }

  return wczytajTrase;
}
