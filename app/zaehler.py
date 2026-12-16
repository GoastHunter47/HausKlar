"""Zählerarten und Prüfung von Ablesungen (Stände in Tausendsteln, keine Gleitkommazahlen)."""
from decimal import Decimal

from .formatting import format_date, format_number, parse_date, parse_decimal

MAX_STAND = Decimal('9999999999.999')

# Art -> (Anzeigename, Kürzel)
ZAEHLERARTEN = {
    'kaltwasser': ('Kaltwasserzähler (KWZ)', 'KWZ'),
    'warmwasser': ('Warmwasserzähler (WWZ)', 'WWZ'),
    'waerme': ('Wärmemengenzähler (WMZ)', 'WMZ'),
    'hkv': ('Heizkostenverteiler (HKV)', 'HKV'),
    'gas': ('Gaszähler (GZ)', 'GZ'),
}

# Einheit (gespeicherter Schlüssel) -> Anzeige
EINHEITEN = {'m3': 'm³', 'kWh': 'kWh', 'MWh': 'MWh', 'Einheiten': 'Einheiten'}

# Art -> zulässige Einheiten (die erste ist der Standard der Art)
ZULAESSIGE_EINHEITEN = {
    'kaltwasser': ('m3',),
    'warmwasser': ('m3',),
    'waerme': ('kWh', 'MWh'),
    'hkv': ('Einheiten',),
    'gas': ('m3', 'kWh'),
}
STANDARD_EINHEIT = {'kaltwasser': 'm3', 'warmwasser': 'm3', 'waerme': 'kWh', 'hkv': 'Einheiten', 'gas': 'm3'}

FEHLER_EINHEIT = 'Die Einheit passt nicht zur Zählerart.'
MAX_STANDORT = 80
MAX_PRUEFZIFFER = 40


def art_name(art):
    return ZAEHLERARTEN[art][0]


def art_kuerzel(art):
    return ZAEHLERARTEN[art][1]


def einheit_schluessel(art, einheit=None):
    """Gespeicherte Einheit; NULL/leer bedeutet den Standard der Art."""
    return einheit or STANDARD_EINHEIT[art]


def einheit_anzeige(art, einheit=None):
    return EINHEITEN[einheit_schluessel(art, einheit)]


def zaehler_einheit(zaehler):
    """Anzeigeeinheit einer Zähler-Zeile (mit Spalten art und einheit)."""
    return einheit_anzeige(zaehler['art'], zaehler['einheit'])


def format_stand(milli, art, einheit=None):
    if milli is None:
        return ''
    return f'{format_number(Decimal(milli) / 1000, 3)} {einheit_anzeige(art, einheit)}'


def pruefe_zaehlerfelder(art, einheit, standort, pruefziffer):
    """Liefert (Einheit, Standort, Prüfziffer, Fehlermeldung oder None); leere Einheit = Standard der Art."""
    einheit = (einheit or '').strip() or STANDARD_EINHEIT[art]
    standort = (standort or '').strip()
    pruefziffer = (pruefziffer or '').strip()
    fehler = None
    if einheit not in ZULAESSIGE_EINHEITEN[art]:
        fehler = FEHLER_EINHEIT
    elif len(standort) > MAX_STANDORT:
        fehler = f'Der Standort darf höchstens {MAX_STANDORT} Zeichen lang sein.'
    elif len(pruefziffer) > MAX_PRUEFZIFFER:
        fehler = f'Die Prüfziffer darf höchstens {MAX_PRUEFZIFFER} Zeichen lang sein.'
    return einheit, standort or None, pruefziffer or None, fehler


def parse_stand(text):
    """Liefert (Stand in Tausendsteln, Fehlermeldung oder None) für einen Zählerstand im deutschen Format."""
    stand = parse_decimal((text or '').strip())
    if stand is None:
        return None, 'Bitte einen gültigen Zählerstand angeben (z. B. 123,456).'
    if stand < 0:
        return None, 'Der Zählerstand darf nicht negativ sein.'
    if stand != stand.quantize(Decimal('0.001')):
        return None, 'Der Zählerstand darf höchstens 3 Nachkommastellen haben.'
    if stand > MAX_STAND:
        return None, 'Der Zählerstand ist zu groß (höchstens 9.999.999.999,999).'
    return int(stand * 1000), None


def nachfolger(db, zaehler_id):
    """Der Zähler, der diesen ersetzt hat (None = nicht ausgebaut)."""
    return db.execute('SELECT id, nummer FROM zaehler WHERE vorgaenger_id = ? ORDER BY id LIMIT 1',
                      (zaehler_id,)).fetchone()


def vorgaenger(db, zaehler_id):
    """Der von diesem Zähler ersetzte Zähler (None = kein Tausch-Nachfolger)."""
    return db.execute('SELECT v.id, v.nummer FROM zaehler z JOIN zaehler v ON v.id = z.vorgaenger_id WHERE z.id = ?',
                      (zaehler_id,)).fetchone()


def _datum_extrem(db, zaehler_id, funktion, ausser=0):
    row = db.execute(f'SELECT {funktion}(datum) AS d FROM zaehlerstand WHERE zaehler_id = ? AND id != ?',
                     (zaehler_id, ausser)).fetchone()
    return row['d']


def ausbaudatum(db, zaehler_id):
    """Datum der letzten Ablesung (Ausbau eines ersetzten Zählers)."""
    return _datum_extrem(db, zaehler_id, 'MAX')


def einbaudatum(db, zaehler_id):
    """Datum der ersten Ablesung (Einbau eines Ersatzzählers)."""
    return _datum_extrem(db, zaehler_id, 'MIN')


def pruefe_kette(db, zaehler_id, iso, ausser_id=None):
    """Prüft eine Ablesung an einem ausgebauten oder eingebauten Zähler; Fehlermeldung oder None."""
    ausser = ausser_id or 0
    nach = nachfolger(db, zaehler_id)
    if nach:
        if ausser_id is None:
            return 'Der Zähler ist ausgebaut; es können keine Ablesungen mehr erfasst werden.'
        erste = einbaudatum(db, nach['id'])
        if erste and iso > erste:
            return (f'Die Ablesung darf nicht nach der ersten Ablesung des neuen Zählers {nach["nummer"]} '
                    f'({format_date(erste)}) liegen.')
    vor = vorgaenger(db, zaehler_id)
    if vor:
        erste = _datum_extrem(db, zaehler_id, 'MIN', ausser)
        eigene = db.execute('SELECT datum FROM zaehlerstand WHERE id = ?', (ausser,)).fetchone()
        ist_einbau = eigene is not None and (erste is None or eigene['datum'] < erste)
        if erste and iso < erste and not ist_einbau:
            return f'Vor dem Einbaudatum ({format_date(erste)}) sind keine Ablesungen zulässig.'
        letzte = ausbaudatum(db, vor['id'])
        if letzte and iso < letzte:
            return (f'Die Ablesung darf nicht vor der letzten Ablesung des ersetzten Zählers {vor["nummer"]} '
                    f'({format_date(letzte)}) liegen.')
    return None


def pruefe_tausch(db, zaehler, form):
    """Liefert (datum_iso, endstand_milli, nummer, startstand_milli, Fehlermeldung oder None)."""
    def fehler(text):
        return None, None, None, None, text

    datum = parse_date(form.get('tausch_datum'))
    if datum is None:
        return fehler('Bitte ein gültiges Datum angeben.')
    iso = datum.isoformat()
    letzte = db.execute('SELECT datum, stand_milli FROM zaehlerstand WHERE zaehler_id = ? ORDER BY datum DESC LIMIT 1',
                        (zaehler['id'],)).fetchone()
    if letzte and iso <= letzte['datum']:
        return fehler(f'Das Datum muss nach der letzten Ablesung ({format_date(letzte["datum"])}) liegen.')
    end, meldung = parse_stand(form.get('tausch_endstand'))
    if meldung:
        return fehler(meldung.replace('Zählerstand', 'Endstand'))
    if letzte and end < letzte['stand_milli']:
        return fehler('Der Endstand darf nicht kleiner sein als die letzte Ablesung '
                      f'(Stand am {format_date(letzte["datum"])}).')
    nummer = (form.get('tausch_nummer') or '').strip()
    if not nummer:
        return fehler('Die Nummer des neuen Zählers ist ein Pflichtfeld.')
    if len(nummer) > 50:
        return fehler('Die Zählernummer darf höchstens 50 Zeichen lang sein.')
    start, meldung = parse_stand(form.get('tausch_startstand'))
    if meldung:
        return fehler(meldung.replace('Zählerstand', 'Startstand'))
    return iso, end, nummer, start, None


def pruefe_ablesung(db, zaehler_id, form, ausser_id=None):
    """Liefert (datum_iso, stand_milli, notiz, Fehlermeldung oder None)."""
    datum = parse_date(form.get('ablesung_datum'))
    if datum is None:
        return None, None, None, 'Bitte ein gültiges Datum angeben.'
    milli, meldung = parse_stand(form.get('ablesung_stand'))
    if meldung:
        return None, None, None, meldung
    iso = datum.isoformat()
    ausser = ausser_id or 0
    notiz = (form.get('ablesung_notiz') or '').strip() or None
    if db.execute('SELECT 1 FROM zaehlerstand WHERE zaehler_id = ? AND datum = ? AND id != ?',
                  (zaehler_id, iso, ausser)).fetchone():
        return None, None, None, 'Für dieses Datum gibt es bereits eine Ablesung.'
    vorher = db.execute('SELECT datum, stand_milli FROM zaehlerstand WHERE zaehler_id = ? AND datum < ? AND id != ? '
                        'ORDER BY datum DESC LIMIT 1', (zaehler_id, iso, ausser)).fetchone()
    if vorher and milli < vorher['stand_milli']:
        return None, None, None, ('Der Zählerstand darf nicht kleiner sein als die vorherige Ablesung '
                                  f'(Stand am {format_date(vorher["datum"])}).')
    nachher = db.execute('SELECT datum, stand_milli FROM zaehlerstand WHERE zaehler_id = ? AND datum > ? AND id != ? '
                         'ORDER BY datum ASC LIMIT 1', (zaehler_id, iso, ausser)).fetchone()
    if nachher and milli > nachher['stand_milli']:
        return None, None, None, ('Der Zählerstand darf nicht größer sein als die nachfolgende Ablesung '
                                  f'(Stand am {format_date(nachher["datum"])}).')
    if len(notiz or '') > 500:
        return None, None, None, 'Die Notiz darf höchstens 500 Zeichen lang sein.'
    meldung = pruefe_kette(db, zaehler_id, iso, ausser_id)
    if meldung:
        return None, None, None, meldung
    return iso, milli, notiz, None
