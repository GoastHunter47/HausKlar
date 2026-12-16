"""Rechenkern der Nebenkostenabrechnung (reine Funktionen, ohne Flask und Datenbank).

Eingaben sind einfache Dictionaries; Beträge sind ganze Cent. Gerechnet wird mit Decimal und je Vertrag und
Kostenart einmal kaufmännisch auf Cent gerundet.
"""
import calendar
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext

from .zaehler import EINHEITEN, STANDARD_EINHEIT

SCHLUESSEL = ('wohnflaeche', 'einheiten', 'personen', 'mea', 'verbrauch', 'individuell')
STANDARD_SCHLUESSEL = 'wohnflaeche'

# Kostenart -> (Zählerarten, Name für Meldungen); der Verbrauchsschlüssel ist nur für diese Kostenarten wählbar
VERBRAUCH_ZAEHLER = {
    'wasser': (('kaltwasser', 'warmwasser'), 'Wasser'),
    'abwasser': (('kaltwasser', 'warmwasser'), 'Wasser'),
    'warmwasser': (('warmwasser',), 'Warmwasser'),
    'heizung': (('waerme', 'hkv', 'gas'), 'Wärme/Heizkostenverteiler'),
}
VERBRAUCHSANTEILE = (50, 60, 70)
STANDARD_VERBRAUCHSANTEIL = 70
BEZUG_FELDER = ('gesamtwert', 'wert_mieter', 'masseinheit')
ZAEHLER_EINHEIT = {art: EINHEITEN[einheit] for art, einheit in STANDARD_EINHEIT.items()}


def runde(wert):
    return int(Decimal(wert).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _tage(von, bis):
    return max(0, (bis - von).days + 1)


def vertrag_zeitraum(beginn, ende, jahr):
    """Überschneidung eines Vertrags mit dem Kalenderjahr als (von, bis) oder None."""
    von = max(date.fromisoformat(beginn), date(jahr, 1, 1))
    bis = min(date.fromisoformat(ende), date(jahr, 12, 31)) if ende else date(jahr, 12, 31)
    return (von, bis) if von <= bis else None


def mietertage(beginn, ende, jahr):
    """Kalendertage im Jahr, an denen der Vertrag lief (Beginn und Ende einschließlich), und Jahrestage (365/366)."""
    zeitraum = vertrag_zeitraum(beginn, ende, jahr)
    return (_tage(*zeitraum) if zeitraum else 0), _tage(date(jahr, 1, 1), date(jahr, 12, 31))


def kostentabelle(v, schluessel_namen, bemerkungen=None):
    """Zeilen der Kostentabelle eines Vertrags (Anzeige und PDF) und die Summen in Cent.

    v: Vertragseintrag der Abrechnung mit 'positionen'. Kosten Mieter = Gesamt × Wert Mieter / Gesamtwert ×
    Mietertage / Jahrestage (siehe berechne); Individuelle Zuweisung ohne Zeitanteil. Ältere festgeschriebene
    Fassungen ohne Bezugsgrößen zeigen diese Spalten leer.
    """
    bemerkungen = bemerkungen or {}
    zeilen = [{'kostenart': p['kostenart'], 'name': p['name'], 'gesamt_cent': p['gesamt_cent'],
               'schluessel_name': p.get('schluessel_name') or schluessel_namen[p['schluessel']],
               'gesamtwert': p.get('gesamtwert', ''), 'wert_mieter': p.get('wert_mieter', ''),
               'masseinheit': p.get('masseinheit', ''), 'kosten_cent': p['betrag_cent'],
               'bemerkung': bemerkungen.get(p['kostenart'], '')} for p in v['positionen']]
    return {'zeilen': zeilen, 'summe_gesamt_cent': sum(z['gesamt_cent'] for z in zeilen),
            'summe_kosten_cent': sum(z['kosten_cent'] for z in zeilen)}


def nk_betrag_im_monat(anfang_cent, aenderungen, jahr, monat):
    """Monatliche Vorauszahlung (Cent) im Monat: Betrag der jüngsten Änderung mit Gültig-ab <= Monatserster, sonst Anfangswert.

    aenderungen: Paare (Gültig-ab als ISO-Monatserster, Betrag in Cent), Reihenfolge beliebig.
    """
    erster = date(jahr, monat, 1).isoformat()
    gueltig = [a for a in aenderungen if a[0] <= erster]
    return max(gueltig)[1] if gueltig else anfang_cent


def vorauszahlung_soll(monatlich_cent, von, bis, aenderungen=(), zusatz_cent=0):
    """Summe je Monat von Vorauszahlung × abgedeckte Tage / Monatstage, einmal gerundet.

    monatlich_cent ist der Anfangswert, aenderungen datierte Änderungen (siehe nk_betrag_im_monat); zusatz_cent wird
    je Monat zusätzlich angesetzt (Kaltmiete beim Mietkonto).
    """
    summe = Decimal(0)
    tag = date(von.year, von.month, 1)
    while tag <= bis:
        monatstage = calendar.monthrange(tag.year, tag.month)[1]
        monatsende = tag + timedelta(days=monatstage - 1)
        abgedeckt = _tage(max(von, tag), min(bis, monatsende))
        monat_cent = nk_betrag_im_monat(monatlich_cent, aenderungen, tag.year, tag.month) + zusatz_cent
        summe += Decimal(monat_cent) * abgedeckt / monatstage
        tag = monatsende + timedelta(days=1)
    return runde(summe)


def vorschlag_vorauszahlung(kostenanteil_cent, jahrestage, vertragstage):
    """Neue monatliche Vorauszahlung (Cent): auf ein Jahr hochgerechneter Kostenanteil ÷ 12, auf volle Euro aufgerundet."""
    if kostenanteil_cent <= 0 or vertragstage <= 0:
        return 0
    euro = Decimal(kostenanteil_cent) * jahrestage / vertragstage / 12 / 100
    return int(euro.to_integral_value(rounding=ROUND_CEILING)) * 100


def fmt2(wert):
    text = f'{Decimal(str(wert)):,.2f}'
    return text.replace(',', '\0').replace('.', ',').replace('\0', '.')


def fmt(wert):
    text = fmt2(wert)
    return text.rstrip('0').rstrip(',') if ',' in text else text


def fmt_anzahl(wert):
    return str(int(wert)) if wert == int(wert) else fmt(wert)


def fmt_verbrauch(wert):
    text = f'{Decimal(wert).quantize(Decimal("0.001")):,.3f}'.replace(',', '\0').replace('.', ',').replace('\0', '.')
    return text.rstrip('0').rstrip(',')


def _datum(iso):
    return date.fromisoformat(iso).strftime('%d.%m.%Y')


def _ablesung(staende, *tage):
    """Stand (Tausendstel) der ersten vorhandenen Ablesung an einem der Tage (bevorzugt in der Reihenfolge)."""
    for tag in tage:
        if tag.isoformat() in staende:
            return staende[tag.isoformat()]
    return None


def _start_tage(beginn):
    return beginn, beginn - timedelta(days=1)


def _ende_tage(ende):
    return ende, ende + timedelta(days=1)


def schaetze_stand(staende, stichtag):
    """Geschätzter Stand (Tausendstel) und Methode am Stichtag aus den Ablesungen eines Zählers, None bei < 2 Ablesungen.

    Zwischen zwei Ablesungen wird zeitanteilig interpoliert, sonst ab der nächstgelegenen Ablesung mit dem Tagesverbrauch
    der zwei nächstgelegenen Ablesungen derselben Seite fortgeschrieben (nicht unter 0).
    """
    if len(staende) < 2:
        return None
    tag = stichtag.isoformat()
    davor = sorted(d for d in staende if d < tag)
    danach = sorted(d for d in staende if d > tag)
    iso = date.fromisoformat
    if davor and danach:
        a, b = davor[-1], danach[0]
        anteil = Decimal((stichtag - iso(a)).days) / Decimal((iso(b) - iso(a)).days)
        wert, methode = staende[a] + (staende[b] - staende[a]) * anteil, 'interpoliert'
    else:
        if davor:
            (a, b), naechste = davor[-2:], davor[-1]
            abstand = (stichtag - iso(naechste)).days
        else:
            (b, a), naechste = danach[:2], danach[0]
            abstand = (stichtag - iso(naechste)).days
        tagesverbrauch = Decimal(staende[b] - staende[a]) / Decimal((iso(b) - iso(a)).days)
        wert, methode = max(Decimal(0), staende[naechste] + tagesverbrauch * abstand), 'hochgerechnet'
    return int(Decimal(wert).quantize(Decimal(1), rounding=ROUND_HALF_UP)), methode


def schaetzung_zeile(s):
    stand = fmt_verbrauch(Decimal(s['stand_milli']) / 1000)
    return (f'{s["einheit"]}, Zähler {s["nummer"]}: Stand am {_datum(s["stichtag"])} geschätzt ({s["methode"]}): '
            f'{stand} {s.get("zaehler_einheit") or ZAEHLER_EINHEIT[s["art"]]}')


def schaetzungen_vertrag(a, vertrag_id):
    return [s for s in a.get('schaetzungen') or [] if vertrag_id in s['vertraege']]


def _werte(z, von, bis, kopf, meldungen, geschaetzt):
    """Start- und Endwert (Tausendstel, None = fehlt) eines Zählers der Kette im Zeitraum, None = zählt nicht mit.

    Einbau-/Ausbaudatum sind die Daten der ersten Ablesung eines Folgezählers bzw. der letzten Ablesung eines ersetzten
    Zählers (z['einbau'], z['ausbau'], sonst None). Ein am Vortag des Beginns ausgebauter oder am Folgetag des Endes
    eingebauter Zähler trägt 0 bei, weil Aus- bzw. Einbau-Ablesung Start- und Endwert zugleich sind. Fehlende Stände werden aus den Ablesungen desselben
    Zählers geschätzt (Einträge (Stichtag, Stand, Methode) in geschaetzt), sonst gemeldet.
    """
    ein, aus, staende = z['einbau'], z['ausbau'], z['staende']
    vortag, folgetag = von - timedelta(days=1), bis + timedelta(days=1)
    if (aus is not None and aus < vortag) or (ein is not None and ein > folgetag):
        return None

    def stand(tage, stichtag):
        wert = _ablesung(staende, *tage)
        if wert is None:
            schaetzung = schaetze_stand(staende, stichtag)
            if schaetzung is not None:
                geschaetzt.append((stichtag, *schaetzung))
                return schaetzung[0]
            meldung = f'{kopf}: Ablesung am {" oder ".join(_datum(t.isoformat()) for t in tage)} fehlt'
            if meldung not in meldungen:
                meldungen.append(meldung)
        return wert

    anfang = staende[ein.isoformat()] if ein is not None and von <= ein <= folgetag else stand(_start_tage(von), vortag)
    ende = staende[aus.isoformat()] if aus is not None and vortag <= aus <= bis else stand(_ende_tage(bis), bis)
    return anfang, ende


def _kette(zs):
    """Ergänzt Einbau- und Ausbaudatum je Zähler (Kette über vorgaenger_id) aus den Ablesungen."""
    ersetzt = {z.get('vorgaenger_id') for z in zs}
    return [{**z,
             'einbau': date.fromisoformat(min(z['staende'])) if z.get('vorgaenger_id') and z['staende'] else None,
             'ausbau': date.fromisoformat(max(z['staende'])) if z['id'] in ersetzt and z['staende'] else None}
            for z in zs]


def _waerme_in_kwh(zaehler):
    """Rechnet Wärmezähler in MWh auf kWh um (MWh × 1000), sobald kWh und MWh gemischt vorkommen."""
    einheiten = {z.get('einheit') or STANDARD_EINHEIT['waerme'] for z in zaehler if z['art'] == 'waerme'}
    if not {'kWh', 'MWh'} <= einheiten:
        return zaehler
    return [{**z, 'einheit': 'kWh', 'staende': {d: v * 1000 for d, v in z['staende'].items()}}
            if z['art'] == 'waerme' and z.get('einheit') == 'MWh' else z for z in zaehler]


def _pruefe_verbrauch(jahr, einheiten, vs, zaehler, arten, namen, schaetzungen):
    """Ermittelt je Kostenart mit Verbrauchsschlüssel Gesamt- und Vertragsverbrauch oder die Fehlermeldungen.

    zaehler: Dicts mit id, wohneinheit_id, art, nummer, staende ({ISO-Datum: Stand in Tausendsteln}) und optional
    vorgaenger_id (ersetzter Zähler; die Kette wird summiert).
    Liefert (fehler, daten); daten: Kostenart -> {'einheit', 'gesamt', 'vertrag': {Vertrags-ID: Verbrauch}}.
    """
    fehler, daten = [], {}
    jahr_von, jahr_bis = date(jahr, 1, 1), date(jahr, 12, 31)
    for art in arten:
        zart, zname = VERBRAUCH_ZAEHLER[art]
        ids = {e['id'] for e in einheiten}
        art_zaehler = [z for z in zaehler if z['wohneinheit_id'] in ids and z['art'] in zart]
        meldungen = []
        arten_da = {z['art'] for z in art_zaehler}
        if art == 'heizung' and {'waerme', 'hkv'} <= arten_da:
            fehler.append(f'{namen[art]}: Wärmezähler und Heizkostenverteiler gemischt')
            continue
        if 'gas' in arten_da and len({z.get('einheit') or STANDARD_EINHEIT['gas'] for z in art_zaehler
                                      if z['art'] == 'gas'}) > 1:
            fehler.append(f'{namen[art]}: Gaszähler mit unterschiedlichen Einheiten')
            continue
        if 'gas' in arten_da and len(arten_da) > 1:
            fehler.append(f'{namen[art]}: Gaszähler und andere Zählerarten gemischt')
            continue
        art_zaehler = _waerme_in_kwh(art_zaehler)
        gesamt, je_vertrag, geschaetzt_ids = Decimal(0), {}, set()
        for e in einheiten:
            zs = [z for z in art_zaehler if z['wohneinheit_id'] == e['id']]
            if not zs:
                meldungen.append(f'{e["bezeichnung"]}: kein Zähler für {zname}')
                continue
            e_vs = [v for v in vs if v['wohneinheit_id'] == e['id']]
            for z in _kette(zs):
                kopf = f'{e["bezeichnung"]}, Zähler {z["nummer"]}'
                jahr_geschaetzt = []
                jahr_werte = _werte(z, jahr_von, jahr_bis, kopf, meldungen, jahr_geschaetzt)
                if jahr_werte is None:
                    continue
                notiere = lambda liste, ids: [schaetzungen.setdefault(
                    (e['bezeichnung'], z['nummer'], tag.isoformat()),
                    {'einheit': e['bezeichnung'], 'nummer': z['nummer'], 'art': z['art'], 'stichtag': tag.isoformat(),
                     'stand_milli': stand, 'methode': methode, 'vertraege': set()})['vertraege'].update(ids)
                    for tag, stand, methode in liste]
                notiere(jahr_geschaetzt, ())
                abweichend = z.get('einheit') and z['einheit'] != STANDARD_EINHEIT[z['art']]
                for tag, _stand, _methode in jahr_geschaetzt:
                    if abweichend:
                        schaetzungen[(e['bezeichnung'], z['nummer'], tag.isoformat())]['zaehler_einheit'] = EINHEITEN[z['einheit']]
                if None not in jahr_werte:
                    gesamt += Decimal(jahr_werte[1] - jahr_werte[0]) / 1000
                for v in e_vs:
                    if (v['von'], v['bis']) == (jahr_von, jahr_bis):
                        werte, v_geschaetzt = jahr_werte, jahr_geschaetzt
                    else:
                        v_geschaetzt = []
                        werte = _werte(z, v['von'], v['bis'], kopf, meldungen, v_geschaetzt)
                    if werte is not None and None not in werte:
                        notiere(v_geschaetzt, (v['id'],))
                        if v_geschaetzt:
                            geschaetzt_ids.add(v['id'])
                        je_vertrag[v['id']] = je_vertrag.get(v['id'], Decimal(0)) + Decimal(werte[1] - werte[0]) / 1000
        if not meldungen and gesamt == 0:
            meldungen.append(f'{namen[art]}: Gesamtverbrauch ist 0')
        fehler.extend(m for m in meldungen if m not in fehler)
        einheit = EINHEITEN[art_zaehler[0].get('einheit') or STANDARD_EINHEIT[art_zaehler[0]['art']]] if art_zaehler else ''
        daten[art] = {'einheit': einheit, 'gesamt': gesamt, 'vertrag': je_vertrag, 'geschaetzt': geschaetzt_ids}
    return fehler, daten


def berechne(jahr, einheiten, vertraege, belege, schluessel, kostenarten, zaehler=(), verbrauchsanteil=None,
             nk_aenderungen=None, eigene=None, gesamtwerte=None):
    """Verteilt die umlagefähigen Belege des Jahres auf die Verträge.

    einheiten: Dicts mit id, bezeichnung, wohnflaeche, mea, archiviert_am (nur Einheiten, die nicht vor dem
    01.01. archiviert wurden). vertraege: id, wohneinheit_id, beginn, ende, nk_vorauszahlung_cent, personen, ...
    belege: kostenart, betrag_cent, wohneinheit_id, datum (ISO; nur umlagefähige Belege des Jahres).
    schluessel: Kostenart -> Schlüssel (fehlend = Wohnfläche). kostenarten: Reihenfolge und Namen (Schlüssel, Name).
    zaehler: Zähler mit Ablesungen (siehe _pruefe_verbrauch); verbrauchsanteil: Kostenart -> 0..100 (Standard 70).
    nk_aenderungen: Vertrags-ID -> Paare (Gültig-ab, Betrag in Cent) datierter Vorauszahlungsänderungen.
    eigene: Schlüsselwert 'eigen-<id>' -> {'name', 'beschreibung', 'anteile': {Einheiten-ID: Anteil}}; fehlende Anteile zählen 0.
    gesamtwerte: gepflegte Gesamtwerte des Hauses {'mea', 'wohnflaeche', 'einheiten'}; fehlende oder leere Werte
    ersetzt die Summe über die erfassten Einheiten.
    Liefert ein Dict mit 'fehler' (Liste; 'fehler_art' 'mea': Einheitenbezeichnungen, 'verbrauch' und 'individuell': Meldungszeilen)
    oder dem Ergebnis.
    """
    with localcontext() as ctx:
        ctx.prec = 40
        return _berechne(jahr, einheiten, vertraege, belege, schluessel, kostenarten, zaehler, verbrauchsanteil or {},
                        nk_aenderungen or {}, eigene or {}, gesamtwerte or {})


def _zugewiesen(beleg, v):
    """Gehört der Beleg (Individuelle Zuweisung) dem Vertrag: gleiche Einheit, Vertrag besteht am Belegdatum."""
    return (beleg['wohneinheit_id'] == v['wohneinheit_id'] and v['beginn'] <= beleg['datum']
            and (not v['ende'] or beleg['datum'] <= v['ende']))


def _berechne(jahr, einheiten, vertraege, belege, schluessel, kostenarten, zaehler, anteile, nk_aenderungen, eigene,
             gesamtwerte=None):
    jahrestage = _tage(date(jahr, 1, 1), date(jahr, 12, 31))
    einheit_ids = {e['id'] for e in einheiten}
    namen = dict(kostenarten)
    gesamt, einheit_betrag = {}, {}
    belege_art = {}
    for b in belege:
        art = b['kostenart']
        belege_art.setdefault(art, []).append(b)
        if b['wohneinheit_id'] is None:
            gesamt.setdefault(art, [0, 0])[0] += b['betrag_cent']
        else:
            gesamt.setdefault(art, [0, 0])[1] += b['betrag_cent']
            einheit_betrag[(art, b['wohneinheit_id'])] = einheit_betrag.get((art, b['wohneinheit_id']), 0) \
                + b['betrag_cent']
    arten = [k for k, _ in kostenarten if k in gesamt]

    vs = []
    for v in vertraege:
        zeitraum = vertrag_zeitraum(v['beginn'], v['ende'], jahr)
        if zeitraum and v['wohneinheit_id'] in einheit_ids:
            vs.append({**v, 'von': zeitraum[0], 'bis': zeitraum[1], 'tage': _tage(*zeitraum)})

    # Individuelle Zuweisung braucht die Wohneinheit des Belegs
    ohne_einheit = [f'{namen[a]}: Beleg ohne Wohneinheit bei Individueller Zuweisung' for a in arten
                    if schluessel.get(a, STANDARD_SCHLUESSEL) == 'individuell' and gesamt[a][0]]
    if ohne_einheit:
        return {'fehler': ohne_einheit, 'fehler_art': 'individuell'}

    # MEA-Voraussetzungen nur prüfen, wenn eine Kostenart mit MEA Kosten ohne Einheit hat
    if any(schluessel.get(a, STANDARD_SCHLUESSEL) == 'mea' and gesamt[a][0] for a in arten):
        fehlend = [e['bezeichnung'] for e in einheiten if e['mea'] is None]
        if not fehlend and sum(Decimal(str(e['mea'])) for e in einheiten) == 0:
            fehlend = [e['bezeichnung'] for e in einheiten]
        if fehlend:
            return {'fehler': fehlend, 'fehler_art': 'mea'}

    verbrauch_arten = [a for a in arten if schluessel.get(a) == 'verbrauch' and a in VERBRAUCH_ZAEHLER and gesamt[a][0]]
    verbrauch, schaetzungen = {}, {}
    if verbrauch_arten:
        meldungen, verbrauch = _pruefe_verbrauch(jahr, einheiten, vs, zaehler, verbrauch_arten, namen, schaetzungen)
        if meldungen:
            return {'fehler': meldungen, 'fehler_art': 'verbrauch'}

    gesamtwerte = gesamtwerte or {}

    def gesamt_oder(name, summe):
        wert = gesamtwerte.get(name)
        return Decimal(str(wert)) if wert else summe

    summe_flaeche = gesamt_oder('wohnflaeche', sum(Decimal(str(e['wohnflaeche'])) for e in einheiten))
    summe_mea = gesamt_oder('mea', sum(Decimal(str(e['mea'] or 0)) for e in einheiten))
    anzahl_einheiten = gesamt_oder('einheiten', Decimal(len(einheiten)))
    personentage = sum(v['personen'] * v['tage'] for v in vs)
    by_id = {e['id']: e for e in einheiten}
    eigene_summe = {k: sum((Decimal(str(e['anteile'].get(i, 0))) for i in by_id), Decimal(0))
                    for k, e in eigene.items()}

    def bezug(schl, art, e, v):
        """Gesamtwert, Wert Mieter und Maßeinheit der Bezugsgröße (Anzeigetexte; leer bei Individueller Zuweisung)."""
        if schl == 'individuell':
            return '', '', ''
        if schl == 'verbrauch' and art in verbrauch:
            vd = verbrauch[art]
            return fmt_verbrauch(vd['gesamt']), fmt_verbrauch(vd['vertrag'].get(v['id'], Decimal(0))), vd['einheit']
        if schl == 'personen':
            return str(personentage), str(v['personen'] * v['tage']), 'Personentage'
        if schl in eigene:
            return fmt(eigene_summe[schl]), fmt(Decimal(str(eigene[schl]['anteile'].get(v['wohneinheit_id'], 0)))), 'Anteile'
        if schl == 'einheiten':
            return fmt_anzahl(anzahl_einheiten), '1', 'Einheiten'
        if schl == 'mea':
            return fmt(summe_mea), fmt(e['mea'] or 0), '%'
        return fmt2(summe_flaeche), fmt2(e['wohnflaeche']), 'm²'

    for v in vs:
        v.update(positionen=[], anteil_cent=0)
    kosten, leerstand = [], 0
    for art in arten:
        schl = schluessel.get(art, STANDARD_SCHLUESSEL)
        allg, nur_einheit = gesamt[art]
        verteilt = 0
        for v in vs:
            e = by_id[v['wohneinheit_id']]
            roh, text = Decimal(0), []
            tage_text = f'{v["tage"]}/{jahrestage} Tage'
            if schl == 'individuell':
                direkt = sum(b['betrag_cent'] for b in belege_art[art] if _zugewiesen(b, v))
                if direkt:
                    text.append(f'Individuelle Zuweisung: {fmt2(Decimal(direkt) / 100)} € laut Belegen dieser Einheit')
                betrag = direkt
                verteilt += betrag
                v['anteil_cent'] += betrag
                v['positionen'].append({'kostenart': art, 'name': namen[art], 'gesamt_cent': allg + nur_einheit,
                                        'schluessel': schl, 'anteil_text': '; '.join(text), 'betrag_cent': betrag,
                                        **dict(zip(BEZUG_FELDER, bezug(schl, art, e, v)))})
                continue
            if allg and art in verbrauch:
                vd = verbrauch[art]
                va = Decimal(anteile.get(art, STANDARD_VERBRAUCHSANTEIL)) / 100 if art in ('heizung', 'warmwasser') \
                    else Decimal(1)
                vv = vd['vertrag'].get(v['id'], Decimal(0))
                roh += Decimal(allg) * va * vv / vd['gesamt']
                text.append((f'{fmt(va * 100)} % nach Verbrauch: ' if va < 1 else '')
                            + f'{fmt_verbrauch(vv)} von {fmt_verbrauch(vd["gesamt"])} {vd["einheit"]}')
                if va < 1:
                    roh += Decimal(allg) * (1 - va) * Decimal(str(e['wohnflaeche'])) / summe_flaeche \
                        * v['tage'] / jahrestage
                    text[-1] += (f'; {fmt((1 - va) * 100)} % nach Wohnfläche: {fmt2(e["wohnflaeche"])} von '
                                 f'{fmt2(summe_flaeche)} m², {tage_text}')
            elif allg:
                if schl == 'personen':
                    if personentage:
                        roh += Decimal(allg) * v['personen'] * v['tage'] / personentage
                        text.append(f'{v["personen"]} Personen × {v["tage"]} Tage von {personentage} Personentagen')
                elif schl in eigene:
                    summe = eigene_summe[schl]
                    if summe:
                        a = Decimal(str(eigene[schl]['anteile'].get(v['wohneinheit_id'], 0)))
                        roh += Decimal(allg) * a * v['tage'] / (summe * jahrestage)
                        text.append(f'{eigene[schl]["name"]}: {fmt(a)} von {fmt(summe)} Anteilen, {tage_text}')
                else:
                    if schl == 'einheiten':
                        anteil, basis = 1 / anzahl_einheiten, f'1 von {fmt_anzahl(anzahl_einheiten)} Einheiten'
                    elif schl == 'mea':
                        anteil = Decimal(str(e['mea'])) / summe_mea
                        basis = f'{fmt(e["mea"])} von {fmt(summe_mea)} MEA'
                    else:
                        anteil = Decimal(str(e['wohnflaeche'])) / summe_flaeche
                        basis = f'{fmt2(e["wohnflaeche"])} von {fmt2(summe_flaeche)} m²'
                    roh += Decimal(allg) * anteil * v['tage'] / jahrestage
                    text.append(f'{basis}, {tage_text}')
            if allg and art in verbrauch and v['id'] in verbrauch[art]['geschaetzt']:
                text[-1] += ' (geschätzt)'
            direkt = einheit_betrag.get((art, v['wohneinheit_id']), 0)
            if direkt:
                roh += Decimal(direkt) * v['tage'] / jahrestage
                text.append(f'Beleg nur für diese Einheit: {fmt2(Decimal(direkt) / 100)} €, {tage_text}')
            betrag = runde(roh)
            verteilt += betrag
            v['anteil_cent'] += betrag
            position = {'kostenart': art, 'name': namen[art], 'gesamt_cent': allg + nur_einheit,
                        'schluessel': schl, 'anteil_text': '; '.join(text), 'betrag_cent': betrag,
                        **dict(zip(BEZUG_FELDER, bezug(schl, art, e, v)))}
            if schl in eigene:
                position.update(schluessel_name=eigene[schl]['name'], erlaeuterung=eigene[schl]['beschreibung'])
            v['positionen'].append(position)
        eintrag = {'kostenart': art, 'name': namen[art], 'gesamt_cent': allg + nur_einheit, 'schluessel': schl}
        if schl in eigene:
            eintrag['schluessel_name'] = eigene[schl]['name']
        if art in verbrauch and art in ('heizung', 'warmwasser'):
            eintrag['verbrauchsanteil'] = anteile.get(art, STANDARD_VERBRAUCHSANTEIL)
        kosten.append(eintrag)
        leerstand += allg + nur_einheit - verteilt

    for v in vs:
        v['vorauszahlung_cent'] = vorauszahlung_soll(v['nk_vorauszahlung_cent'], v['von'], v['bis'],
                                             nk_aenderungen.get(v['id'], ()))
        v['saldo_cent'] = v['anteil_cent'] - v['vorauszahlung_cent']
    liste = [{**s, 'vertraege': sorted(s['vertraege'])} for s in schaetzungen.values()]
    liste.sort(key=lambda s: (s['einheit'], s['nummer'], s['stichtag']))
    return {'fehler': None, 'fehler_art': None, 'jahrestage': jahrestage, 'kosten': kosten, 'vertraege': vs,
            'gesamt_cent': sum(k['gesamt_cent'] for k in kosten), 'leerstand_cent': leerstand,
            'schaetzungen': liste}
