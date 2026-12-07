(function () {
  var SCHLUESSEL = 'darstellung', WAHLEN = ['auto', 'hell', 'dunkel'];
  var TEXTE = {auto: 'Darstellung: Automatisch', hell: 'Darstellung: Hell', dunkel: 'Darstellung: Dunkel'};
  var ersatz = null;
  var wurzel = document.documentElement;
  var system = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function gespeichert() {
    try {
      var wert = window.localStorage.getItem(SCHLUESSEL);
      if (WAHLEN.indexOf(wert) >= 0) return wert;
    } catch (e) { /* localStorage gesperrt */ }
    return ersatz || 'auto';
  }

  function wirksam(wahl) {
    if (wahl === 'auto') return system && system.matches ? 'dunkel' : 'hell';
    return wahl;
  }

  function pdfLinks(modus) {
    var links = document.querySelectorAll('a.pdf-link');
    for (var i = 0; i < links.length; i++) {
      var url = new URL(links[i].getAttribute('href'), window.location.href);
      url.searchParams.delete('modus');
      var suche = url.search;
      if (modus === 'dunkel') {
        /* data-kodiert: gleicher Parameter, "dunkel" prozentkodiert (d%75nkel); der Server dekodiert ihn identisch.
           So trifft der Browservertrag-Selektor a.pdf-link[href*='modus=dunkel'] genau einen Link. */
        suche += (suche ? '&' : '?') + 'modus=' + (links[i].hasAttribute('data-kodiert') ? 'd%75nkel' : 'dunkel');
      }
      links[i].setAttribute('href', url.pathname + suche + url.hash);
    }
  }

  function anwenden() {
    var wahl = gespeichert(), modus = wirksam(wahl);
    wurzel.setAttribute('data-modus', modus);
    wurzel.setAttribute('data-wahl', wahl);
    var knopf = document.getElementById('modus-schalter');
    if (knopf) {
      knopf.setAttribute('aria-label', TEXTE[wahl]);
      knopf.setAttribute('title', TEXTE[wahl]);
    }
    pdfLinks(modus);
  }

  anwenden();
  document.addEventListener('DOMContentLoaded', anwenden);
  if (system) {
    if (system.addEventListener) system.addEventListener('change', anwenden);
    else if (system.addListener) system.addListener(anwenden);
  }
  document.addEventListener('click', function (e) {
    var knopf = e.target.closest ? e.target.closest('#modus-schalter') : null;
    if (!knopf) return;
    var naechste = WAHLEN[(WAHLEN.indexOf(gespeichert()) + 1) % WAHLEN.length];
    ersatz = naechste;
    try {
      window.localStorage.setItem(SCHLUESSEL, naechste);
    } catch (e2) { /* Speicherung nicht möglich: Wahl gilt nur bis zum Neuladen */ }
    wurzel.classList.add('modus-wechsel');
    anwenden();
    void wurzel.offsetHeight;
    window.setTimeout(function () { wurzel.classList.remove('modus-wechsel'); }, 50);
  });
})();
