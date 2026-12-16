"""Anteile je Wohneinheit für die Belegliste (Betrag in Euro nach dem gültigen Umlageschlüssel, ohne Zeitanteil)."""
from decimal import ROUND_HALF_UP, Decimal

from .formatting import format_eur

NICHT_UMLAGEFAEHIG = '–'
NACH_VERBRAUCH = 'nach Verbrauch'
NACH_PERSONEN = 'nach Personen'


def _cent(wert):
    return int(Decimal(wert).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _anteil_cent(betrag, zaehler, nenner):
    if not nenner:
        return 0
    return _cent(Decimal(betrag) * Decimal(str(zaehler)) / Decimal(str(nenner)))


def anteile_je_einheit(beleg, einheiten, art_umlagefaehig, schluessel, eigene=None, gesamt_wohnflaeche=None,
                       ist_weg=False, gesamt_einheiten=None):
    """Anzeigetexte je Einheiten-ID für einen Beleg.

    einheiten: nicht archivierte Einheiten (id, wohnflaeche, mea); schluessel: gültiger Schlüssel der Kostenart;
    eigene: 'eigen-<id>' -> {'anteile': {Einheit-ID: Wert}}; gesamt_wohnflaeche und gesamt_einheiten: gepflegte Gesamtwerte als Nenner.
    """
    if not art_umlagefaehig:
        return {e['id']: NICHT_UMLAGEFAEHIG for e in einheiten}
    betrag = beleg['betrag_cent']
    if schluessel == 'verbrauch':
        return {e['id']: NACH_VERBRAUCH for e in einheiten}
    if schluessel == 'personen':
        return {e['id']: NACH_PERSONEN for e in einheiten}
    if schluessel == 'mea' and not ist_weg:
        schluessel = 'wohnflaeche'
    if schluessel == 'individuell':
        cents = {e['id']: betrag if e['id'] == beleg['wohneinheit_id'] else 0 for e in einheiten}
    elif schluessel == 'einheiten':
        cents = {e['id']: _anteil_cent(betrag, 1, gesamt_einheiten or len(einheiten)) for e in einheiten}
    elif schluessel == 'mea':
        cents = {e['id']: _anteil_cent(betrag, e['mea'] or 0, 100) for e in einheiten}
    elif eigene and schluessel in eigene:
        werte = eigene[schluessel]['anteile']
        summe = sum((Decimal(str(werte.get(e['id'], 0))) for e in einheiten), Decimal(0))
        cents = {e['id']: _anteil_cent(betrag, werte.get(e['id'], 0), summe) for e in einheiten}
    else:
        nenner = (gesamt_wohnflaeche if gesamt_wohnflaeche
                  else sum((Decimal(str(e['wohnflaeche'])) for e in einheiten), Decimal(0)))
        cents = {e['id']: _anteil_cent(betrag, e['wohnflaeche'], nenner) for e in einheiten}
    return {i: format_eur(c) for i, c in cents.items()}
