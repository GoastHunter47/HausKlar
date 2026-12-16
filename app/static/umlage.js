(function () {
  function umschalten(auswahl) {
    var zeile = auswahl.closest('tr');
    if (!zeile) { return; }
    var verbrauch = auswahl.value === 'verbrauch';
    var feld = zeile.querySelector('.anteil-feld');
    var leer = zeile.querySelector('.anteil-leer');
    if (feld) { feld.hidden = !verbrauch; }
    if (leer) { leer.hidden = verbrauch; }
  }
  document.querySelectorAll('select[id^=schluessel-]').forEach(function (auswahl) {
    auswahl.addEventListener('change', function () { umschalten(auswahl); });
  });
})();
