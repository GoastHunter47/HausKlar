import json
from datetime import date

from app.abrechnung import schaetze_stand
from tests.test_abrechnung import beleg, einheit, rechne, vertrag
from tests.test_app import make_einheit, make_immobilie, post
from tests.test_belege import neu, sql
from tests.test_festschreiben import festschreiben, seite
from tests.test_verbrauch import zaehler
from tests.test_zaehler import ablesung, zaehler_anlegen


def wasser(zs, vs=None, jahr=2025):
    return rechne([einheit(1)], vs or [vertrag(1, 1, beginn='2025-01-01')], [beleg(55535, 'wasser')],
                  {'wasser': 'verbrauch'}, jahr=jahr, zaehler=zs)


def kw(**staende):
    return zaehler(1, 1, 'kaltwasser', 'KW-1', **staende)


BEISPIEL = {'2025_01_01': 100, '2025_07_01': 250, '2026_02_01': 400}


def test_schaetze_stand_interpolation_und_hochrechnung():
    st = {'2025-01-01': 100000, '2025-07-01': 250000, '2026-02-01': 400000}
    assert schaetze_stand(st, date(2025, 12, 31)) == (377674, 'interpoliert')
    # vorwärts: 150 m³ in 181 Tagen ab der nächstgelegenen Ablesung 01.07.
    assert schaetze_stand({'2025-01-01': 100000, '2025-07-01': 250000}, date(2025, 7, 11)) == (258287, 'hochgerechnet')
    # rückwärts: Tagesverbrauch aus den zwei frühesten Ablesungen
    assert schaetze_stand({'2025-07-01': 250000, '2025-07-11': 260000}, date(2025, 6, 21)) == (240000, 'hochgerechnet')
    # Begrenzung auf 0
    assert schaetze_stand({'2025-07-01': 250000, '2025-07-02': 260000}, date(2025, 6, 1)) == (0, 'hochgerechnet')
    assert schaetze_stand({'2025-07-01': 250000}, date(2025, 8, 1)) is None
    assert schaetze_stand({}, date(2025, 8, 1)) is None


def test_beispiel_interpoliert():
    r = wasser([kw(**BEISPIEL)])
    assert r['fehler'] is None
    assert r['schaetzungen'] == [{'einheit': 'WE 1', 'nummer': 'KW-1', 'art': 'kaltwasser', 'stichtag': '2025-12-31',
                                  'stand_milli': 377674, 'methode': 'interpoliert', 'vertraege': [1]}]
    assert r['vertraege'][0]['positionen'][0]['anteil_text'] == '277,674 von 277,674 m³ (geschätzt)'


def test_ohne_schaetzung_keine_eintraege_und_kein_zusatz():
    r = wasser([kw(**{'2025_01_01': 100, '2025_12_31': 300})])
    assert r['schaetzungen'] == [] and r['vertraege'][0]['positionen'][0]['anteil_text'] == '200 von 200 m³'


def test_hochrechnung_vorwaerts_fuer_ende():
    r = wasser([kw(**{'2025_01_01': 0, '2025_07_01': 181})])
    assert r['fehler'] is None and r['schaetzungen'][0]['methode'] == 'hochgerechnet'
    assert r['schaetzungen'][0]['stand_milli'] == 364000


def test_hochrechnung_rueckwaerts_fuer_start_begrenzt_auf_null():
    r = wasser([kw(**{'2025_01_10': 10, '2025_01_20': 110, '2025_12_31': 500})], jahr=2025)
    s = r['schaetzungen']
    assert r['fehler'] is None and s[0]['stichtag'] == '2024-12-31' and s[0]['stand_milli'] == 0
    assert s[0]['methode'] == 'hochgerechnet'


def test_mieterwechsel_ohne_zwischenablesung_gleiche_schaetzung():
    vs = [vertrag(1, 1, beginn='2025-01-01', ende='2025-06-30'), vertrag(2, 1, beginn='2025-07-01')]
    r = wasser([kw(**{'2025_01_01': 0, '2025_12_31': 365})], vs)
    assert r['fehler'] is None and len(r['schaetzungen']) == 1
    s = r['schaetzungen'][0]
    assert s['stichtag'] == '2025-06-30' and s['vertraege'] == [1, 2] and s['stand_milli'] == 180495
    a, b = (v['positionen'][0]['anteil_text'] for v in r['vertraege'])
    assert a.startswith('180,495 von 365 m³') and b.startswith('184,505 von 365 m³')
    assert all(t.endswith(' (geschätzt)') for t in (a, b))


def test_weniger_als_zwei_ablesungen_bleibt_fehler():
    r = wasser([kw(**{'2025_01_01': 100})])
    assert r['fehler'] == ['WE 1, Zähler KW-1: Ablesung am 31.12.2025 oder 01.01.2026 fehlt']
    r = wasser([kw()])
    assert r['fehler'] and 'schaetzungen' not in r
    assert wasser([])['fehler'] == ['WE 1: kein Zähler für Wasser']
    assert wasser([kw(**{'2025_01_01': 5, '2025_07_01': 5})])['fehler'] == ['Wasserversorgung: Gesamtverbrauch ist 0']


def test_nur_eigene_ablesungen_zaehlen():
    zs = [kw(**{'2025_01_01': 100}), zaehler(2, 1, 'kaltwasser', 'KW-2', **{'2025_01_01': 5, '2025_12_31': 9})]
    zs[1]['vorgaenger_id'] = None
    assert wasser(zs)['fehler'] == ['WE 1, Zähler KW-1: Ablesung am 31.12.2025 oder 01.01.2026 fehlt']


# --- Web ---

def web(client):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    r = post(client, f'/einheiten/{eid}/vertraege/neu',
             {'vorname': 'Erika', 'nachname': 'Muster', 'beginn': '2025-01-01', 'kaltmiete': '600',
              'nk_vorauszahlung': '50', 'personen': '2'})
    vid = int(r.headers['Location'].rsplit('/', 1)[1])
    neu(client, iid, kostenart='wasser', abrechnungsjahr='2025', datum='2025-12-15', betrag='555,35')
    post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_wasser': 'verbrauch'})
    zid = zaehler_anlegen(client, eid, 'kaltwasser', 'KW-1')
    for d, s in (('2025-01-01', '100'), ('2025-07-01', '250'), ('2026-02-01', '400')):
        assert ablesung(client, zid, d, s).status_code == 302
    return iid, vid, zid


def test_anzeige_pdf_festschreiben_und_altfassung(client):
    iid, vid, zid = web(client)
    zeile = 'WE 1, Zähler KW-1: Stand am 31.12.2025 geschätzt (interpoliert): 377,674 m³'
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2025')
    assert 'id="abrechnung-schaetzung"' in html and 'Geschätzte Zählerstände' in html and zeile in html
    assert 'id="abrechnung-fehler"' not in html
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert zeile in html and 'data-label="Gesamtwert">277,674<' in html and 'data-label="Wert Mieter">277,674<' in html and 'data-label="Einheit">m³<' in html
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025')
    assert pdf.status_code == 200 and b'Gesch' in pdf.data and b'377,674 m' in pdf.data
    # Schätzungen werden nicht als Ablesungen gespeichert
    assert sql(client.application, 'SELECT COUNT(*) FROM zaehlerstand')[0][0] == 3
    assert festschreiben(client, iid, '2025').status_code == 302
    daten = json.loads(sql(client.application, 'SELECT daten FROM nk_abrechnung')[0][0])
    assert daten['schaetzungen'][0]['stand_milli'] == 377674
    # echte Ablesung am Jahresende: Fassung bleibt mit Schätzung sichtbar
    ablesung(client, zid, '2025-12-31', '380')
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2025')
    assert zeile in html and 'weichen von der festgeschriebenen Fassung ab' in html
    assert zeile in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert b'377,674 m' in client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').data


def test_ohne_schaetzung_kein_block_und_alte_fassung_unveraendert(client):
    iid, vid, zid = web(client)
    ablesung(client, zid, '2025-12-31', '380')
    assert 'abrechnung-schaetzung' not in seite(client, f'/immobilien/{iid}/abrechnung?jahr=2025')
    assert festschreiben(client, iid, '2025').status_code == 302
    # Fassung ohne Feld 'schaetzungen' (vor 4c-4)
    alt = json.loads(sql(client.application, 'SELECT daten FROM nk_abrechnung')[0][0])
    alt.pop('schaetzungen', None)
    import sqlite3
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute('UPDATE nk_abrechnung SET daten = ?', (json.dumps(alt, sort_keys=True),))
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2025')
    assert 'abrechnung-schaetzung' not in html and 'weichen von der festgeschriebenen Fassung ab' not in html
    assert 'abrechnung-schaetzung' not in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').status_code == 200


def test_fehler_bleibt_ohne_zwei_ablesungen_und_festschreiben_400(client):
    iid, vid, zid = web(client)
    import sqlite3
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute('DELETE FROM zaehlerstand WHERE datum != ?', ('2025-01-01',))
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2025')
    assert 'id="abrechnung-fehler"' in html and 'abrechnung-schaetzung' not in html
    assert festschreiben(client, iid, '2025').status_code == 400
