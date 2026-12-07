import re
import sqlite3
from datetime import date

import pytest

from app import rechtspruefung
from app.kosten import KOSTENARTEN
from tests.test_app import make_einheit, make_immobilie, post
from tests.test_belege import beleg_daten, neu
from tests.test_bearbeiten import make_vertrag
from tests.test_vermieter import GUELTIG, speichern

KOSTENARTEN_UMLAGE = [(k, n) for k, n, u in KOSTENARTEN if u]
SCHLUESSEL_NAMEN = {'wohnflaeche': 'Wohnfläche', 'einheiten': 'Wohneinheiten', 'personen': 'Personen', 'mea': 'MEA',
                    'verbrauch': 'Verbrauch'}
BESCHREIBUNGEN = {k: 'Text' for k in SCHLUESSEL_NAMEN}
VERMIETER = {'name': 'A', 'strasse': 'B', 'plz': '12345', 'ort': 'C', 'kontoinhaber': 'A', 'iban': 'DE89'}


def b(art='grundsteuer', cent=10000, datum='2025-03-01', i=1, lieferant='Lieferant'):
    return {'id': i, 'kostenart': art, 'datum': datum, 'betrag_cent': cent, 'lieferant': lieferant}


def daten(**extra):
    basis = dict(ergebnis={'fehler': None, 'leerstand_cent': 0}, einheiten=[{'id': 1, 'bezeichnung': 'EG'}],
                 vertraege=[{'id': 1, 'wohneinheit_id': 1, 'beginn': '2020-01-01', 'ende': None}], zaehler=[],
                 belege=[], belege_vorjahr=[b(cent=10000, datum='2024-03-01')], schluessel={}, verbrauchsanteile={},
                 beschreibungen=BESCHREIBUNGEN, eigene={}, schluessel_namen=SCHLUESSEL_NAMEN,
                 kostenarten=KOSTENARTEN_UMLAGE, vermieter=VERMIETER)
    return {**basis, **extra}


def punkt(code, jahr=2025, heute=date(2026, 6, 1), **extra):
    erg = rechtspruefung.pruefe(jahr, heute, daten(**extra))
    return next(p for p in erg['punkte'] if p['code'] == code)


def test_alle_punkte_vorhanden_und_sortiert():
    erg = rechtspruefung.pruefe(2025, date(2026, 12, 1), daten(belege=[b(datum='2024-12-31')]))
    codes = {p['code'] for p in erg['punkte']}
    assert codes == {'frist-zeitraum', 'frist-zustellung', 'beleg-datum', 'heizkosten-verbrauchsanteil',
                     'heizkosten-zaehler', 'vermieterdaten', 'schluessel-erlaeuterung', 'eigene-anteile', 'leerstand',
                     'sonstige-betriebskosten', 'vorjahr-steigerung'}
    reihenfolge = [rechtspruefung.STATUS.index(p['status']) for p in erg['punkte']]
    assert reihenfolge == sorted(reihenfolge)
    assert all(p['grundlage'] for p in erg['punkte'])


def test_frist_zeitraum_kalenderjahr_gruen_und_zu_lang_rot():
    assert punkte_status('frist-zeitraum') == 'gruen'
    assert rechtspruefung._frist_zeitraum(date(2025, 1, 1), date(2026, 1, 1))['status'] == 'rot'
    assert rechtspruefung._frist_zeitraum(date(2025, 1, 1), date(2025, 12, 31))['status'] == 'gruen'


def punkte_status(code, **extra):
    return punkt(code, **extra)['status']


@pytest.mark.parametrize('heute,status', [
    (date(2026, 12, 31), 'gelb'),   # Fristende genau
    (date(2027, 1, 1), 'rot'),      # Tag nach Fristende
    (date(2026, 10, 31), 'gelb'),   # 61 Tage vorher
    (date(2026, 10, 30), 'gruen'),  # 62 Tage vorher
])
def test_frist_zustellung(heute, status):
    p = punkt('frist-zustellung', heute=heute)
    assert p['status'] == status
    if status == 'rot':
        assert 'Frist abgelaufen am 31.12.2026 – Nachforderungen sind grundsätzlich ausgeschlossen' in p['text']
    if status == 'gelb':
        assert 'Frist endet am 31.12.2026' in p['text']


def test_beleg_datum():
    assert punkte_status('beleg-datum', belege=[b(datum='2025-01-01'), b(datum='2025-12-31')]) == 'gruen'
    p = punkt('beleg-datum', belege=[b(datum='2024-12-31', cent=10000, lieferant='Stadt'), b(datum='2026-01-01')])
    assert p['status'] == 'gelb' and 'Belegdatum außerhalb des Abrechnungszeitraums' in p['text']
    assert p['liste'][0] == '31.12.2024, Grundsteuer, 100,00 €, Stadt' and len(p['liste']) == 2


@pytest.mark.parametrize('anteil,status', [(49, 'rot'), (50, 'gruen'), (70, 'gruen'), (71, 'rot')])
def test_verbrauchsanteil(anteil, status):
    p = punkt('heizkosten-verbrauchsanteil', belege=[b('heizung')], verbrauchsanteile={'heizung': anteil})
    assert p['status'] == status


def test_verbrauchsanteil_standard_und_ohne_heizkosten():
    assert punkte_status('heizkosten-verbrauchsanteil', belege=[b('warmwasser')]) == 'gruen'
    p = punkt('heizkosten-verbrauchsanteil', belege=[b('grundsteuer')])
    assert p['status'] == 'gruen' and 'Keine Heiz- oder Warmwasserkosten erfasst' in p['text']
    assert punkte_status('heizkosten-verbrauchsanteil', belege=[b('warmwasser')],
                         verbrauchsanteile={'warmwasser': 40}) == 'rot'


def test_heizkosten_zaehler():
    z = lambda art, *tage: [{'id': 1, 'wohneinheit_id': 1, 'art': art, 'staende': {t: True for t in tage}}]
    p = punkt('heizkosten-zaehler', belege=[b('heizung')])
    assert p['status'] == 'gelb' and '15 %' in p['text'] and 'EG' in p['liste'][0]
    assert punkte_status('heizkosten-zaehler', belege=[b('heizung')], zaehler=z('hkv', '2025-01-01')) == 'gelb'
    assert punkte_status('heizkosten-zaehler', belege=[b('heizung')], zaehler=z('kaltwasser', '2025-01-01', '2025-12-31')) == 'gelb'
    assert punkte_status('heizkosten-zaehler', belege=[b('heizung')],
                         zaehler=z('waerme', '2025-01-01', '2025-12-31')) == 'gruen'
    assert punkte_status('heizkosten-zaehler', belege=[b('warmwasser')],
                         zaehler=z('warmwasser', '2024-12-31', '2025-12-31')) == 'gruen'
    assert punkte_status('heizkosten-zaehler') == 'gruen'
    leer = daten(belege=[b('heizung')], vertraege=[])  # nicht vermietet
    assert next(x for x in rechtspruefung.pruefe(2025, date(2026, 1, 1), leer)['punkte']
                if x['code'] == 'heizkosten-zaehler')['status'] == 'gruen'


def test_vermieterdaten():
    assert punkte_status('vermieterdaten') == 'gruen'
    p = punkt('vermieterdaten', vermieter=None)
    assert p['status'] == 'gelb' and p['link'] == 'vermieter'
    assert punkte_status('vermieterdaten', vermieter={**VERMIETER, 'iban': ''}) == 'gelb'


def test_schluessel_erlaeuterung():
    assert punkte_status('schluessel-erlaeuterung', belege=[b()]) == 'gruen'
    p = punkt('schluessel-erlaeuterung', belege=[b()], beschreibungen={**BESCHREIBUNGEN, 'wohnflaeche': '  '})
    assert p['status'] == 'gelb' and 'Grundsteuer' in p['liste'][0]
    # nicht genutzter Schlüssel zählt nicht
    assert punkte_status('schluessel-erlaeuterung', belege=[b()], schluessel={'grundsteuer': 'einheiten'},
                         beschreibungen={**BESCHREIBUNGEN, 'wohnflaeche': ''}) == 'gruen'
    eigene = {'eigen-1': {'name': 'Garten', 'beschreibung': '', 'anteile': {1: 1}}}
    p = punkt('schluessel-erlaeuterung', belege=[b()], schluessel={'grundsteuer': 'eigen-1'}, eigene=eigene)
    assert p['status'] == 'gelb' and 'Garten' in p['liste'][0]


def test_eigene_anteile():
    einheiten = [{'id': 1, 'bezeichnung': 'EG'}, {'id': 2, 'bezeichnung': 'OG'}]
    eigene = {'eigen-1': {'name': 'Garten', 'beschreibung': 'x', 'anteile': {1: 3}}}
    p = punkt('eigene-anteile', belege=[b()], schluessel={'grundsteuer': 'eigen-1'}, eigene=eigene, einheiten=einheiten)
    assert p['status'] == 'gelb' and 'Garten' in p['liste'][0] and 'OG' in p['liste'][0] and 'EG' not in p['liste'][0]
    eigene['eigen-1']['anteile'][2] = 1
    assert punkte_status('eigene-anteile', belege=[b()], schluessel={'grundsteuer': 'eigen-1'}, eigene=eigene,
                         einheiten=einheiten) == 'gruen'
    # ungenutzter eigener Schlüssel ohne Anteile bleibt Grün
    eigene['eigen-1']['anteile'].pop(2)
    assert punkte_status('eigene-anteile', belege=[b()], eigene=eigene, einheiten=einheiten) == 'gruen'


def test_leerstand():
    assert punkte_status('leerstand') == 'gruen'
    leer = {'fehler': None, 'leerstand_cent': 20000}
    p = punkt('leerstand', vertraege=[], ergebnis=leer)
    assert p['status'] == 'info' and '200,00 €' in p['text'] and '365 Leerstandstage' in p['liste'][0]
    teil = [{'id': 1, 'wohneinheit_id': 1, 'beginn': '2025-04-01', 'ende': None}]
    assert '90 Leerstandstage' in punkt('leerstand', vertraege=teil, ergebnis=leer)['liste'][0]


def test_sonstige_betriebskosten():
    assert punkte_status('sonstige-betriebskosten') == 'gruen'
    p = punkt('sonstige-betriebskosten', belege=[b('sonstige_bk', 12345)])
    assert p['status'] == 'gelb' and '123,45 €' in p['text']
    assert 'nur umlagefähig, wenn im Mietvertrag ausdrücklich vereinbart' in p['text']
    assert p['grundlage'] == '§ 2 Nr. 17 BetrKV'


def test_vorjahr_steigerung():
    vor = [b(cent=10000, datum='2024-05-01')]
    assert punkte_status('vorjahr-steigerung', belege=[b(cent=12000)], belege_vorjahr=vor) == 'gruen'  # genau 20 %
    p = punkt('vorjahr-steigerung', belege=[b(cent=12001)], belege_vorjahr=vor)
    assert p['status'] == 'gelb' and '120,01 €' in p['liste'][0] and '100,00 €' in p['liste'][0] \
        and '+20,01 %' in p['liste'][0]
    p = punkt('vorjahr-steigerung', belege=[b()], belege_vorjahr=[])
    assert p['status'] == 'info' and 'Kein Vorjahresvergleich möglich' in p['text']


def test_zusammenfassung_und_kurzfassung():
    assert rechtspruefung.zusammenfassung({'rot': 1, 'gelb': 2, 'gruen': 5, 'info': 0}) == '1 rot, 2 gelb, 5 grün'
    assert rechtspruefung.zusammenfassung({'rot': 0, 'gelb': 0, 'gruen': 9, 'info': 2}) == '0 rot, 0 gelb, 9 grün, 2 Info'
    assert rechtspruefung.kurzfassung({'rot': 0, 'gelb': 0, 'gruen': 1, 'info': 3}) == 'Rechtsprüfung: keine Auffälligkeiten'
    assert rechtspruefung.kurzfassung({'rot': 1, 'gelb': 2, 'gruen': 1, 'info': 0}) == 'Rechtsprüfung: 1 rot, 2 gelb'


# --- Web ---

def sql(app, query, *args):
    with sqlite3.connect(app.config['DATABASE']) as db:
        with db:
            return db.execute(query, args).fetchall()


def aufbau_2025(client):
    iid = make_immobilie(client)
    e1 = make_einheit(client, iid, wohnflaeche='60')
    e2 = make_einheit(client, iid, einheit_bezeichnung='OG', wohnflaeche='40')
    vid = make_vertrag(client, e1, beginn='2025-01-01')
    neu(client, iid, abrechnungsjahr='2025', datum='2025-03-15', betrag='400,00')
    neu(client, iid, abrechnungsjahr='2025', datum='2024-12-20', betrag='100,00', lieferant='Stadtkasse Nachzahlung')
    return iid, vid, e2


def test_seite_aufbau(client):
    iid, vid, _ = aufbau_2025(client)
    r = client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'Rechtsprüfung 2025: Haus A' in html
    assert re.search(r'<p id="pruefung-hinweis"[^>]*>Automatische Plausibilitätsprüfung – ersetzt keine Rechtsberatung\.</p>', html)
    # heute 2026-12-04: Fristende 31.12.2026 in 27 Tagen -> Gelb; Beleg + Vermieterdaten -> Gelb
    assert re.search(r'<p id="pruefung-zusammenfassung"><strong>0 rot, 3 gelb, \d grün, 2 Info</strong></p>', html)
    for code in ('frist-zeitraum', 'frist-zustellung', 'beleg-datum', 'heizkosten-verbrauchsanteil', 'heizkosten-zaehler',
                 'vermieterdaten', 'schluessel-erlaeuterung', 'eigene-anteile', 'leerstand', 'sonstige-betriebskosten',
                 'vorjahr-steigerung'):
        assert f'id="pruefpunkt-{code}"' in html
    assert re.search(r'id="pruefpunkt-frist-zustellung".*?<span class="ampel ampel-gelb">.*?Gelb', html, re.S)
    assert 'Rechtsgrundlage: § 556 Abs. 3 S. 2–3 BGB' in html
    assert 'Stadtkasse Nachzahlung' in html and 'Belegdatum außerhalb des Abrechnungszeitraums' in html
    assert 'Kein Vorjahresvergleich möglich' in html
    assert 'href="/vermieter"' in html
    # Reihenfolge: Gelb vor Info vor Grün
    folge = re.findall(r'class="pruefpunkt pruefpunkt-(\w+)"', html)
    assert folge == sorted(folge, key=['rot', 'gelb', 'info', 'gruen'].index)


def test_seite_rot_nach_fristablauf_und_vermieterdaten_gruen(client):
    iid, vid, _ = aufbau_2025(client)
    speichern(client)
    html = client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2024').get_data(as_text=True)
    assert 'Frist abgelaufen am 31.12.2025' in html
    assert re.search(r'id="pruefpunkt-vermieterdaten".*?ampel-gruen', html, re.S)
    assert re.search(r'<strong>1 rot, 0 gelb, \d grün', html)


def test_ungueltiges_jahr_und_unbekannte_immobilie(client):
    iid = make_immobilie(client)
    for q in ('', '?jahr=', '?jahr=abc', '?jahr=1999', '?jahr=2101', '?jahr=2025.5'):
        r = client.get(f'/immobilien/{iid}/abrechnung/pruefung{q}')
        assert r.status_code == 400 and 'id="fehler"' in r.get_data(as_text=True), q
    assert client.get('/immobilien/999/abrechnung/pruefung?jahr=2025').status_code == 404


def test_anmeldung_erforderlich(app, client):
    iid = make_immobilie(client)
    r = app.test_client().get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025')
    assert r.status_code == 302 and '/anmelden' in r.headers['Location']


def test_nur_get(client):
    iid = make_immobilie(client)
    assert client.post(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025').status_code in (400, 405)


def test_links_einzelabrechnung_und_uebersicht(client):
    iid, vid, _ = aufbau_2025(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').get_data(as_text=True)
    m = re.search(r'<a id="pruefung-link" href="([^"]+)">([^<]*)</a>', html)
    assert m.group(1) == f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025'
    assert m.group(2) == 'Rechtsprüfung: 0 rot, 3 gelb'
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=2025').get_data(as_text=True)
    assert re.search(rf'<a id="pruefung-oeffnen" href="/immobilien/{iid}/abrechnung/pruefung\?jahr=2025">Rechtsprüfung</a>', html)


def test_link_ohne_auffaelligkeiten(client):
    iid = make_immobilie(client)
    e1 = make_einheit(client, iid)
    vid = make_vertrag(client, e1, beginn='2020-01-01')
    speichern(client)
    neu(client, iid, abrechnungsjahr='2030', datum='2030-02-01')
    neu(client, iid, abrechnungsjahr='2029', datum='2029-02-01')
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2030').get_data(as_text=True)
    assert re.search(r'<a id="pruefung-link"[^>]*>Rechtsprüfung: keine Auffälligkeiten</a>', html)


def test_heizkosten_und_eigener_schluessel_im_web(app, client):
    iid, vid, e2 = aufbau_2025(client)
    neu(client, iid, kostenart='heizung', abrechnungsjahr='2025', datum='2025-02-01', betrag='900,00')
    neu(client, iid, kostenart='sonstige_bk', abrechnungsjahr='2025', datum='2025-02-02', betrag='50,00')
    sql(app, "INSERT INTO umlageschluessel(immobilie_id, kostenart, schluessel, verbrauchsanteil) "
             "VALUES (?, 'heizung', 'verbrauch', 49)", iid)
    html = client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025').get_data(as_text=True)
    assert re.search(r'id="pruefpunkt-heizkosten-verbrauchsanteil".*?ampel-rot', html, re.S)
    assert re.search(r'id="pruefpunkt-heizkosten-zaehler".*?ampel-gelb', html, re.S)
    assert re.search(r'id="pruefpunkt-sonstige-betriebskosten".*?50,00 €', html, re.S)
    assert client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025').status_code == 200


def test_pdf_unveraendert_durch_pruefung(client):
    iid, vid, _ = aufbau_2025(client)
    speichern(client)
    vorher = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').data
    client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025')
    client.get(f'/vertraege/{vid}/abrechnung?jahr=2025')
    nachher = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').data
    assert vorher == nachher and b'Rechtspr' not in nachher and b'Plausibilit' not in nachher
