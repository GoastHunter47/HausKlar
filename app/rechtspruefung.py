"""Rechtsprüfung der Nebenkostenabrechnung (9d): reine Funktion über bestehende Daten, nur Hinweise.

Eingaben sind einfache Dictionaries; Beträge sind ganze Cent. Der Abrechnungszeitraum ist das Kalenderjahr.
"""
import calendar
from datetime import date, timedelta

from . import abrechnung
from .formatting import format_eur as eur
from .kosten import KOSTENART_NAMEN

STATUS = ('rot', 'gelb', 'info', 'gruen')
STATUS_TEXT = {'rot': 'Rot', 'gelb': 'Gelb', 'info': 'Info', 'gruen': 'Grün'}
STATUS_SYMBOL = {'rot': '✖', 'gelb': '▲', 'info': 'ℹ', 'gruen': '✔'}

FRIST_WARNTAGE = 61
VERBRAUCHSANTEIL_MIN, VERBRAUCHSANTEIL_MAX = 50, 70
STEIGERUNG_PROZENT = 20
HEIZKOSTENARTEN = ('heizung', 'warmwasser')
ZAEHLERARTEN = {'heizung': ('waerme', 'hkv', 'gas'), 'warmwasser': ('warmwasser',)}
SONSTIGE = 'sonstige_bk'
VERMIETER_PFLICHT = (('name', 'Name'), ('strasse', 'Straße'), ('plz', 'PLZ'), ('ort', 'Ort'),
                     ('kontoinhaber', 'Kontoinhaber'), ('iban', 'IBAN'))


def _datum(tag):
    return tag.strftime('%d.%m.%Y')


def _iso(text):
    return _datum(date.fromisoformat(text))


def plus_monate(tag, monate):
    index = tag.year * 12 + tag.month - 1 + monate
    jahr, monat = divmod(index, 12)
    monat += 1
    return date(jahr, monat, min(tag.day, calendar.monthrange(jahr, monat)[1]))


def _punkt(code, status, titel, text, grundlage, liste=(), link=None):
    return {'code': code, 'status': status, 'titel': titel, 'text': text, 'grundlage': grundlage,
            'liste': list(liste), 'link': link}


def _kosten_je_art(belege):
    summen = {}
    for b in belege:
        summen[b['kostenart']] = summen.get(b['kostenart'], 0) + b['betrag_cent']
    return summen


def _frist_zeitraum(von, bis):
    grundlage = '§ 556 Abs. 3 S. 1 BGB'
    titel = 'Abrechnungszeitraum höchstens 12 Monate'
    zeitraum = f'{_datum(von)} bis {_datum(bis)}'
    if bis >= plus_monate(von, 12):
        return _punkt('frist-zeitraum', 'rot', titel, f'Der Abrechnungszeitraum ({zeitraum}) ist länger als 12 Monate.',
                      grundlage)
    return _punkt('frist-zeitraum', 'gruen', titel, f'Der Abrechnungszeitraum ({zeitraum}) umfasst höchstens 12 Monate.',
                  grundlage)


def _frist_zustellung(bis, heute):
    grundlage = '§ 556 Abs. 3 S. 2–3 BGB'
    titel = 'Zustellfrist der Abrechnung (12 Monate nach Ende des Abrechnungszeitraums)'
    ende = plus_monate(bis, 12)
    rest = (ende - heute).days
    if rest < 0:
        text = f'Frist abgelaufen am {_datum(ende)} – Nachforderungen sind grundsätzlich ausgeschlossen'
        return _punkt('frist-zustellung', 'rot', titel, text, grundlage)
    if rest <= FRIST_WARNTAGE:
        return _punkt('frist-zustellung', 'gelb', titel,
                      f'Frist endet am {_datum(ende)} (noch {rest} Tage; heute {_datum(heute)}).', grundlage)
    return _punkt('frist-zustellung', 'gruen', titel,
                  f'Die Abrechnung muss dem Mieter bis {_datum(ende)} zugehen (noch {rest} Tage).', grundlage)


def _beleg_datum(jahr, belege, namen):
    grundlage = '§ 556 Abs. 3 BGB (Abrechnungszeitraum)'
    titel = 'Belegdaten im Abrechnungszeitraum'
    von, bis = date(jahr, 1, 1).isoformat(), date(jahr, 12, 31).isoformat()
    ausserhalb = sorted((b for b in belege if not von <= b['datum'] <= bis), key=lambda b: (b['datum'], b['id']))
    if not ausserhalb:
        return _punkt('beleg-datum', 'gruen', titel, f'Alle Belege des Jahres {jahr} liegen im Abrechnungszeitraum.',
                      grundlage)
    liste = [f'{_iso(b["datum"])}, {namen.get(b["kostenart"], b["kostenart"])}, {eur(b["betrag_cent"])}, '
             f'{b["lieferant"]}' for b in ausserhalb]
    return _punkt('beleg-datum', 'gelb', titel,
                  f'Belegdatum außerhalb des Abrechnungszeitraums ({_datum(date.fromisoformat(von))} bis '
                  f'{_datum(date.fromisoformat(bis))}): {len(ausserhalb)} Beleg(e).', grundlage, liste)


def _heizkosten_verbrauchsanteil(summen, anteile, namen):
    grundlage = '§§ 7, 8 HeizkostenV'
    titel = 'Verbrauchsanteil bei Heiz- und Warmwasserkosten (50–70 %)'
    arten = [a for a in HEIZKOSTENARTEN if summen.get(a, 0) > 0]
    if not arten:
        return _punkt('heizkosten-verbrauchsanteil', 'gruen', titel, 'Keine Heiz- oder Warmwasserkosten erfasst',
                      grundlage)
    liste, falsch = [], []
    for a in arten:
        anteil = anteile.get(a, abrechnung.STANDARD_VERBRAUCHSANTEIL)
        ok = VERBRAUCHSANTEIL_MIN <= anteil <= VERBRAUCHSANTEIL_MAX
        if not ok:
            falsch.append(a)
        liste.append(f'{namen[a]}: Verbrauchsanteil {anteil} % bei Kosten von {eur(summen[a])}')
    if falsch:
        return _punkt('heizkosten-verbrauchsanteil', 'rot', titel,
                      f'Der Verbrauchsanteil muss zwischen {VERBRAUCHSANTEIL_MIN} und {VERBRAUCHSANTEIL_MAX} % '
                      f'liegen, abweichend bei: {", ".join(namen[a] for a in falsch)}.', grundlage, liste)
    return _punkt('heizkosten-verbrauchsanteil', 'gruen', titel,
                  f'Der Verbrauchsanteil liegt zwischen {VERBRAUCHSANTEIL_MIN} und {VERBRAUCHSANTEIL_MAX} %.',
                  grundlage, liste)


def _vermietet(einheit_id, vertraege, jahr):
    return any(v['wohneinheit_id'] == einheit_id and abrechnung.vertrag_zeitraum(v['beginn'], v['ende'], jahr)
               for v in vertraege)


def _hat_verbrauchswerte(einheit_id, art, zaehler, jahr):
    """Mindestens zwei Ablesungen der passenden Zähler, davon eine im Jahr (einschließlich Vortag/Folgetag)."""
    von, bis = date(jahr, 1, 1) - timedelta(days=1), date(jahr, 12, 31) + timedelta(days=1)
    tage = [d for z in zaehler if z['wohneinheit_id'] == einheit_id and z['art'] in ZAEHLERARTEN[art]
            for d in z['staende']]
    return len(tage) >= 2 and any(von.isoformat() <= d <= bis.isoformat() for d in tage)


def _heizkosten_zaehler(jahr, summen, einheiten, vertraege, zaehler, namen):
    grundlage = '§ 12 HeizkostenV'
    titel = 'Zählerstände für Heiz- und Warmwasserkosten'
    arten = [a for a in HEIZKOSTENARTEN if summen.get(a, 0) > 0]
    if not arten:
        return _punkt('heizkosten-zaehler', 'gruen', titel, 'Keine Heiz- oder Warmwasserkosten erfasst', grundlage)
    liste = []
    for a in arten:
        for e in einheiten:
            if _vermietet(e['id'], vertraege, jahr) and not _hat_verbrauchswerte(e['id'], a, zaehler, jahr):
                liste.append(f'{e["bezeichnung"]}: {namen[a]} – Zählerstände {jahr} fehlen')
    if not liste:
        return _punkt('heizkosten-zaehler', 'gruen', titel,
                      f'Für alle {jahr} vermieteten Einheiten liegen Zählerstände vor.', grundlage)
    return _punkt('heizkosten-zaehler', 'gelb', titel,
                  'Es sind Heiz- oder Warmwasserkosten erfasst, aber Zählerstände/Verbrauchswerte fehlen. Der Mieter '
                  'darf bei nicht verbrauchsabhängiger Abrechnung seinen Anteil um 15 % kürzen.', grundlage, liste)


def _vermieterdaten(vermieter):
    grundlage = '§ 259 BGB (Angaben in der Abrechnung)'
    titel = 'Vermieterdaten vollständig'
    fehlend = [label for key, label in VERMIETER_PFLICHT if not vermieter or not (vermieter.get(key) or '').strip()]
    if fehlend:
        text = 'Vermieterdaten sind unvollständig' + (f' (fehlend: {", ".join(fehlend)})' if vermieter else '') + '.'
        return _punkt('vermieterdaten', 'gelb', titel, text, grundlage, link='vermieter')
    return _punkt('vermieterdaten', 'gruen', titel, 'Die Vermieterdaten sind vollständig.', grundlage)


def _schluessel_beschreibung(schl, beschreibungen, eigene):
    if schl in eigene:
        return eigene[schl].get('beschreibung') or ''
    return beschreibungen.get(schl) or ''


def _schluessel_erlaeuterung(arten, schluessel, beschreibungen, eigene, schluessel_namen, namen):
    grundlage = '§ 556 Abs. 3 BGB (Erläuterung der Verteilerschlüssel)'
    titel = 'Erläuterung der Umlageschlüssel'
    leer = []
    for a in arten:
        schl = schluessel.get(a, abrechnung.STANDARD_SCHLUESSEL)
        if schl in eigene or schl in schluessel_namen:
            if not _schluessel_beschreibung(schl, beschreibungen, eigene).strip():
                leer.append(f'{namen[a]}: Schlüssel {eigene[schl]["name"] if schl in eigene else schluessel_namen[schl]}')
    if leer:
        return _punkt('schluessel-erlaeuterung', 'gelb', titel,
                      'Für folgende Kostenarten ist die Erläuterung des Umlageschlüssels leer.', grundlage, leer)
    return _punkt('schluessel-erlaeuterung', 'gruen', titel,
                  'Für alle genutzten Umlageschlüssel ist eine Erläuterung vorhanden.', grundlage)


def _eigene_anteile(arten, schluessel, eigene, einheiten, namen):
    grundlage = '§ 556 Abs. 3 BGB (Verteilerschlüssel)'
    titel = 'Anteile eigener Umlageschlüssel'
    liste = []
    for schl in sorted({schluessel.get(a) for a in arten} & set(eigene)):
        fehlend = [e['bezeichnung'] for e in einheiten if e['id'] not in eigene[schl]['anteile']]
        if fehlend:
            genutzt = ', '.join(namen[a] for a in arten if schluessel.get(a) == schl)
            liste.append(f'Schlüssel {eigene[schl]["name"]} (Kostenart {genutzt}): Anteil fehlt für '
                         f'{", ".join(fehlend)}')
    if liste:
        return _punkt('eigene-anteile', 'gelb', titel,
                      'Bei eigenen Schlüsseln fehlen Anteile einzelner Einheiten; sie zählen als 0.', grundlage, liste)
    return _punkt('eigene-anteile', 'gruen', titel, 'Alle genutzten eigenen Schlüssel haben Anteile für alle Einheiten.',
                  grundlage)


def _leerstand(jahr, einheiten, vertraege, ergebnis):
    grundlage = '§ 556a Abs. 1 BGB (Leerstand trägt der Vermieter)'
    titel = 'Leerstand im Abrechnungsjahr'
    jahrestage = (date(jahr, 12, 31) - date(jahr, 1, 1)).days + 1
    liste = []
    for e in einheiten:
        belegt = 0
        for v in vertraege:
            zeitraum = abrechnung.vertrag_zeitraum(v['beginn'], v['ende'], jahr) \
                if v['wohneinheit_id'] == e['id'] else None
            if zeitraum:
                belegt += (zeitraum[1] - zeitraum[0]).days + 1
        if belegt < jahrestage:
            liste.append(f'{e["bezeichnung"]}: {jahrestage - belegt} Leerstandstage')
    if not liste:
        return _punkt('leerstand', 'gruen', titel, f'Kein Leerstand im Jahr {jahr}.', grundlage)
    if ergebnis['fehler'] is None:
        text = f'Vom Vermieter getragener Anteil: {eur(ergebnis["leerstand_cent"])}.'
    else:
        text = 'Der vom Vermieter getragene Anteil ist wegen Fehlern in der Abrechnung nicht berechenbar.'
    return _punkt('leerstand', 'info', titel, text, grundlage, liste)


def _gesamtwert_klein(jahr, arten, schluessel, einheiten, vertraege, gesamtwerte, namen):
    """Gelber Hinweis, wenn ein gepflegter Gesamtwert kleiner ist als der Wert eines Mieters."""
    feld = {'wohnflaeche': ('wohnflaeche', 'Gesamtwohnfläche'), 'mea': ('mea', 'Gesamt-MEA'),
            'einheiten': (None, 'Wohneinheiten')}
    nach_id = {e['id']: e for e in einheiten}
    liste = []
    for a in arten:
        schl = schluessel.get(a, abrechnung.STANDARD_SCHLUESSEL)
        if schl not in feld:
            continue
        gesamt = gesamtwerte.get(schl)
        if not gesamt:
            continue
        spalte, name = feld[schl]
        for v in vertraege:
            e = nach_id.get(v['wohneinheit_id'])
            if e is None or not abrechnung.vertrag_zeitraum(v['beginn'], v['ende'], jahr):
                continue
            wert = e[spalte] or 0 if spalte else 1
            if gesamt < wert:
                liste.append(f'{namen[a]}: {name} {abrechnung.fmt(gesamt)} ist kleiner als der Wert von '
                             f'{e["bezeichnung"]} ({abrechnung.fmt(wert)})')
    if not liste:
        return None
    return _punkt('gesamtwert-klein', 'gelb', 'Gesamtwert kleiner als Wert des Mieters',
                  'Ein gepflegter Gesamtwert der Immobilie ist kleiner als der Wert eines Mieters; der Anteil '
                  'läge über 100 %. Bitte die Gesamtwerte der Immobilie prüfen.',
                  '§ 556a Abs. 1 BGB (Umlagemaßstab)', liste)


def _sonstige(summen, namen):
    grundlage = '§ 2 Nr. 17 BetrKV'
    titel = 'Sonstige Betriebskosten'
    cent = summen.get(SONSTIGE, 0)
    if cent > 0:
        return _punkt('sonstige-betriebskosten', 'gelb', titel,
                      f'{namen[SONSTIGE]}: {eur(cent)} – nur umlagefähig, wenn im Mietvertrag ausdrücklich vereinbart.',
                      grundlage)
    return _punkt('sonstige-betriebskosten', 'gruen', titel, 'Keine Sonstigen Betriebskosten erfasst.', grundlage)


def _vorjahr(jahr, summen, vorjahr, namen):
    grundlage = '§ 556 Abs. 3 S. 1 BGB (Wirtschaftlichkeitsgebot)'
    titel = 'Kostensteigerung gegenüber dem Vorjahr'
    if not any(v > 0 for v in vorjahr.values()):
        return _punkt('vorjahr-steigerung', 'info', titel, 'Kein Vorjahresvergleich möglich', grundlage)
    liste = []
    for art, cent in summen.items():
        alt = vorjahr.get(art, 0)
        if alt > 0 and cent * 100 > alt * (100 + STEIGERUNG_PROZENT):
            prozent = abrechnung.fmt2((cent - alt) * 100 / alt)
            liste.append(f'{namen[art]}: {eur(cent)} ({jahr}) gegenüber {eur(alt)} ({jahr - 1}), +{prozent} %')
    if liste:
        return _punkt('vorjahr-steigerung', 'gelb', titel,
                      f'Kostenarten mit Steigerung um mehr als {STEIGERUNG_PROZENT} % gegenüber dem Vorjahr.',
                      grundlage, liste)
    return _punkt('vorjahr-steigerung', 'gruen', titel,
                  f'Keine Kostenart steigt um mehr als {STEIGERUNG_PROZENT} % gegenüber dem Vorjahr.', grundlage)


def pruefe(jahr, heute, daten):
    """Prüfpunkte (Rot, Gelb, Info, Grün) und Zusammenfassung für Immobilie und Abrechnungsjahr.

    daten: ergebnis (Rechenergebnis von abrechnung.berechne), einheiten, vertraege, zaehler (mit staende),
    belege (alle Belege des Jahres: id, kostenart, datum, betrag_cent, lieferant), belege_vorjahr (kostenart,
    betrag_cent), schluessel, verbrauchsanteile, beschreibungen, eigene, schluessel_namen, kostenarten
    (umlagefähig: (Schlüssel, Name)), vermieter (Dict oder None).
    """
    namen = dict(daten['kostenarten'])
    umlage = set(namen)
    summen = _kosten_je_art(b for b in daten['belege'] if b['kostenart'] in umlage)
    vorjahr = _kosten_je_art(b for b in daten['belege_vorjahr'] if b['kostenart'] in umlage)
    arten = [a for a in namen if summen.get(a, 0) > 0]
    von, bis = date(jahr, 1, 1), date(jahr, 12, 31)
    schluessel, eigene = daten['schluessel'], daten['eigene']
    punkte = [
        _frist_zeitraum(von, bis),
        _frist_zustellung(bis, heute),
        _beleg_datum(jahr, daten['belege'], {**KOSTENART_NAMEN, **namen}),
        _heizkosten_verbrauchsanteil(summen, daten['verbrauchsanteile'], namen),
        _heizkosten_zaehler(jahr, summen, daten['einheiten'], daten['vertraege'], daten['zaehler'], namen),
        _vermieterdaten(daten['vermieter']),
        _schluessel_erlaeuterung(arten, schluessel, daten['beschreibungen'], eigene, daten['schluessel_namen'], namen),
        _eigene_anteile(arten, schluessel, eigene, daten['einheiten'], namen),
        _leerstand(jahr, daten['einheiten'], daten['vertraege'], daten['ergebnis']),
        _sonstige(summen, namen),
        _vorjahr(jahr, summen, vorjahr, namen),
        _gesamtwert_klein(jahr, arten, schluessel, daten['einheiten'], daten['vertraege'],
                          daten.get('gesamtwerte') or {}, namen),
    ]
    punkte = [p for p in punkte if p]
    punkte.sort(key=lambda p: STATUS.index(p['status']))
    anzahl = {s: sum(1 for p in punkte if p['status'] == s) for s in STATUS}
    return {'punkte': punkte, 'anzahl': anzahl, 'zusammenfassung': zusammenfassung(anzahl),
            'kurz': kurzfassung(anzahl)}


def zusammenfassung(anzahl):
    text = f'{anzahl["rot"]} rot, {anzahl["gelb"]} gelb, {anzahl["gruen"]} grün'
    return text + (f', {anzahl["info"]} Info' if anzahl['info'] else '')


def kurzfassung(anzahl):
    if not anzahl['rot'] and not anzahl['gelb']:
        return 'Rechtsprüfung: keine Auffälligkeiten'
    return f'Rechtsprüfung: {anzahl["rot"]} rot, {anzahl["gelb"]} gelb'
