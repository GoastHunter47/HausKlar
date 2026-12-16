import sqlite3
from decimal import Decimal

from app import db as appdb
from tests.test_abrechnung import aufbau, beleg, einheit, rechne, vertrag
from tests.test_app import post
from tests.test_belege import neu, sql
from tests.test_festschreiben import festschreiben, seite
from tests.test_zaehler import ablesung, zaehler_anlegen


def zaehler(i, we, art='waerme', nummer=None, **staende):
    """staende: Datum mit Unterstrichen (2026_01_01) -> Stand in Einheiten."""
    return {'id': i, 'wohneinheit_id': we, 'art': art, 'nummer': nummer or f'Z{i}',
            'staende': {k.replace('_', '-'): int(Decimal(str(v)) * 1000) for k, v in staende.items()}}


def jahr(z_id, we, anfang, ende, art='waerme', nummer=None):
    return zaehler(z_id, we, art, nummer, **{'2026_01_01': anfang, '2026_12_31': ende})


def heizung(es, vs, zs, anteil=70, kosten=100000):
    return rechne(es, vs, [beleg(kosten, 'heizung')], {'heizung': 'verbrauch'}, zaehler=zs,
                  verbrauchsanteil={'heizung': anteil})


def test_verbrauch_70_30():
    es = [einheit(1, 60), einheit(2, 40)]
    zs = [jahr(1, 1, 1000, 1600), jahr(2, 2, 500, 1100)]
    r = heizung(es, [vertrag(1, 1)], zs)
    assert r['fehler'] is None and r['vertraege'][0]['anteil_cent'] == 53000 and r['leerstand_cent'] == 47000
    p = r['vertraege'][0]['positionen'][0]
    assert p['anteil_text'] == ('70 % nach Verbrauch: 600 von 1.200 kWh; '
                                '30 % nach Wohnfläche: 60,00 von 100,00 m², 365/365 Tage')
    assert r['kosten'][0]['verbrauchsanteil'] == 70 and r['kosten'][0]['schluessel'] == 'verbrauch'


def test_anteil_50_60_und_standard():
    es = [einheit(1, 60), einheit(2, 40)]
    zs = [jahr(1, 1, 0, 600), jahr(2, 2, 0, 600)]
    vs = [vertrag(1, 1)]
    assert heizung(es, vs, zs, 50)['vertraege'][0]['anteil_cent'] == 25000 + 30000
    assert heizung(es, vs, zs, 60)['vertraege'][0]['anteil_cent'] == 30000 + 24000
    r = rechne(es, vs, [beleg(100000, 'heizung')], {'heizung': 'verbrauch'}, zaehler=zs)  # Standard 70
    assert r['vertraege'][0]['anteil_cent'] == 35000 + 18000


def test_wasser_100_prozent_und_warmwasser():
    es = [einheit(1, 60), einheit(2, 40)]
    zs = [jahr(1, 1, 10, 40.25, 'kaltwasser'), jahr(2, 1, 0, 5, 'warmwasser'),
          jahr(3, 2, 0, 5.5, 'kaltwasser'), jahr(4, 2, 0, 5.5, 'warmwasser')]
    r = rechne(es, [vertrag(1, 1)], [beleg(9000, 'wasser'), beleg(9000, 'abwasser'), beleg(1000, 'warmwasser')],
               {'wasser': 'verbrauch', 'abwasser': 'verbrauch', 'warmwasser': 'verbrauch'}, zaehler=zs)
    assert r['fehler'] is None
    pos = {p['kostenart']: p for p in r['vertraege'][0]['positionen']}
    assert pos['wasser']['anteil_text'] == '35,25 von 46,25 m³'  # (30,25 + 5) von (35,25 + 11)
    assert pos['wasser']['betrag_cent'] == 6859  # 9000 * 35,25 / 46,25 = 6859,46
    assert pos['warmwasser']['anteil_text'].startswith('70 % nach Verbrauch: 5 von 10,5 m³; 30 % nach Wohnfläche')


def test_warmwasser_nur_warmwasserzaehler_mit_wohnflaechenrest():
    es = [einheit(1, 50)]
    zs = [jahr(1, 1, 0, 10, 'warmwasser'), jahr(2, 1, 0, 99, 'kaltwasser')]
    r = rechne(es, [vertrag(1, 1)], [beleg(1000, 'warmwasser')], {'warmwasser': 'verbrauch'}, zaehler=zs,
               verbrauchsanteil={'warmwasser': 60})
    assert r['vertraege'][0]['anteil_cent'] == 1000
    assert r['vertraege'][0]['positionen'][0]['anteil_text'].startswith('60 % nach Verbrauch: 10 von 10 m³; 40 %')


def test_mieterwechsel_mit_zwischenablesung_und_leerstand():
    es = [einheit(1, 100)]
    z = zaehler(1, 1, **{'2026_01_01': 0, '2026_06_30': 300, '2026_08_01': 350, '2026_12_31': 500})
    vs = [vertrag(1, 1, ende='2026-06-30'), vertrag(2, 1, beginn='2026-08-01')]
    r = heizung(es, vs, [z], anteil=70, kosten=100000)
    assert r['fehler'] is None
    # Verbrauch 300 bzw. 150 von 500; Rest (50 im Leerstand) trägt der Vermieter
    a1, a2 = (v['anteil_cent'] for v in r['vertraege'])
    assert a1 == round(70000 * 300 / 500 + 30000 * 181 / 365) and a2 == round(70000 * 150 / 500 + 30000 * 153 / 365)
    assert r['leerstand_cent'] == 100000 - a1 - a2
    assert 'Verbrauch: 300 von 500 kWh' in r['vertraege'][0]['positionen'][0]['anteil_text']


def test_mehrere_zaehler_addiert():
    es = [einheit(1, 100)]
    zs = [jahr(1, 1, 0, 100), jahr(2, 1, 0, 50, nummer='B')]
    r = rechne(es, [vertrag(1, 1)], [beleg(1000, 'wasser')], {'wasser': 'verbrauch'}, zaehler=[
        jahr(1, 1, 0, 100, 'kaltwasser'), jahr(2, 1, 0, 50, 'warmwasser')])
    assert r['vertraege'][0]['positionen'][0]['anteil_text'] == '150 von 150 m³' and r['leerstand_cent'] == 0
    assert heizung(es, [vertrag(1, 1)], zs)['vertraege'][0]['positionen'][0]['anteil_text'].startswith(
        '70 % nach Verbrauch: 150 von 150 kWh')


def test_toleranz_vortag_und_folgetag():
    es = [einheit(1, 100)]
    z = zaehler(1, 1, **{'2025_12_31': 100, '2027_01_01': 400})
    r = heizung(es, [vertrag(1, 1)], [z])
    assert r['fehler'] is None and '300 von 300 kWh' in r['vertraege'][0]['positionen'][0]['anteil_text']
    z = zaehler(1, 1, **{'2026_01_01': 100, '2025_12_31': 50, '2026_12_31': 400, '2027_01_01': 450})
    assert '300 von 300' in heizung(es, [vertrag(1, 1)], [z])['vertraege'][0]['positionen'][0]['anteil_text']


def test_rundung_half_up():
    es = [einheit(1, 100)]
    r = rechne(es, [vertrag(1, 1)], [beleg(5, 'wasser')], {'wasser': 'verbrauch'}, zaehler=[
        zaehler(1, 1, 'kaltwasser', **{'2026_01_01': 0, '2026_12_31': 8})])
    assert r['vertraege'][0]['anteil_cent'] == 5
    es = [einheit(1, 100), einheit(2, 100)]
    zs = [jahr(1, 1, 0, 1, 'kaltwasser'), jahr(2, 2, 0, 1, 'kaltwasser')]
    r = rechne(es, [vertrag(1, 1)], [beleg(5, 'wasser')], {'wasser': 'verbrauch'}, zaehler=zs)
    assert r['vertraege'][0]['anteil_cent'] == 3  # 2,5 -> 3


def test_fehler_kein_zaehler_und_fehlende_ablesung():
    es = [einheit(1, 60, ), einheit(2, 40)]
    r = heizung(es, [vertrag(1, 1)], [jahr(1, 1, 0, 10, nummer='WMZ-1')])
    assert r['fehler'] == ['WE 2: kein Zähler für Wärme/Heizkostenverteiler'] and r['fehler_art'] == 'verbrauch'
    assert 'vertraege' not in r
    z = zaehler(1, 1, nummer='WMZ-1', **{'2026_01_01': 0})
    r = heizung([einheit(1)], [vertrag(1, 1)], [z])
    assert r['fehler'] == ['WE 1, Zähler WMZ-1: Ablesung am 31.12.2026 oder 01.01.2027 fehlt']
    z = zaehler(1, 1, nummer='WMZ-1')
    assert heizung([einheit(1)], [vertrag(1, 1)], [z])['fehler'] == [
        'WE 1, Zähler WMZ-1: Ablesung am 01.01.2026 oder 31.12.2025 fehlt',
        'WE 1, Zähler WMZ-1: Ablesung am 31.12.2026 oder 01.01.2027 fehlt']


def test_zwischenablesung_fehlt_wird_geschaetzt():
    z = zaehler(1, 1, nummer='W', **{'2026_01_01': 0, '2026_12_31': 500})
    r = heizung([einheit(1)], [vertrag(1, 1, ende='2026-06-30'), vertrag(2, 1, beginn='2026-08-01')], [z])
    assert r['fehler'] is None
    assert [(s['stichtag'], s['stand_milli'], s['methode'], s['vertraege']) for s in r['schaetzungen']] == [
        ('2026-06-30', 247253, 'interpoliert', [1]), ('2026-07-31', 289835, 'interpoliert', [2])]


def test_fehler_gesamtverbrauch_null_und_gemischt():
    r = heizung([einheit(1)], [vertrag(1, 1)], [jahr(1, 1, 5, 5)])
    assert r['fehler'] == ['Heizung: Gesamtverbrauch ist 0']
    r = heizung([einheit(1), einheit(2)], [vertrag(1, 1)], [jahr(1, 1, 0, 5), jahr(2, 2, 0, 5, 'hkv')])
    assert r['fehler'] == ['Heizung: Wärmezähler und Heizkostenverteiler gemischt']


def test_fehler_nur_bei_verbrauchsschluessel_und_kosten():
    es = [einheit(1)]
    assert rechne(es, [vertrag(1, 1)], [beleg(1000, 'heizung')], {})['fehler'] is None
    assert rechne(es, [vertrag(1, 1)], [], {'heizung': 'verbrauch'})['fehler'] is None
    assert rechne(es, [vertrag(1, 1)], [beleg(1000, 'heizung', we=1)], {'heizung': 'verbrauch'})['fehler'] is None


def test_belege_nur_fuer_einheit_bleiben():
    es = [einheit(1, 100)]
    r = rechne(es, [vertrag(1, 1)], [beleg(1000, 'heizung'), beleg(500, 'heizung', we=1)], {'heizung': 'verbrauch'},
               zaehler=[jahr(1, 1, 0, 10)], verbrauchsanteil={'heizung': 50})
    assert r['vertraege'][0]['anteil_cent'] == 1500


# --- Schema, Web ---

def test_migration_idempotent(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.execute('CREATE TABLE umlageschluessel(immobilie_id INTEGER NOT NULL, kostenart TEXT NOT NULL, '
                   'schluessel TEXT NOT NULL, PRIMARY KEY(immobilie_id, kostenart))')
        db.execute("INSERT INTO umlageschluessel VALUES (1, 'heizung', 'personen')")
    for _ in range(2):
        appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        assert [r[1] for r in db.execute('PRAGMA table_info(umlageschluessel)')].count('verbrauchsanteil') == 1
        assert db.execute('SELECT schluessel, verbrauchsanteil FROM umlageschluessel').fetchall() == [('personen', None)]


def test_umlageschluessel_speichern_mit_anteil(client):
    iid = aufbau(client)
    url = f'/immobilien/{iid}/umlageschluessel'
    html = client.get(url).get_data(as_text=True)
    assert 'id="anteil-heizung"' in html and 'id="anteil-warmwasser"' in html and 'id="anteil-wasser"' not in html
    assert html.count('value="verbrauch"') == 4 and 'id="anteil-heizung" name="anteil_heizung" inputmode="numeric"' in html
    assert 'value="70"' in html
    r = post(client, url, {'schluessel_heizung': 'verbrauch', 'anteil_heizung': '60', 'schluessel_wasser': 'verbrauch'})
    assert r.status_code == 302
    assert sql(client.application, "SELECT kostenart, schluessel, verbrauchsanteil FROM umlageschluessel "
                                   "ORDER BY kostenart") == [('heizung', 'verbrauch', 60), ('wasser', 'verbrauch', None)]
    assert 'name="anteil_heizung" inputmode="numeric" autocomplete="off" value="60"' in client.get(url).get_data(as_text=True)
    for daten in ({'schluessel_heizung': 'verbrauch', 'anteil_heizung': '101'},
                  {'schluessel_heizung': 'verbrauch', 'anteil_heizung': ''},
                  {'schluessel_muell': 'verbrauch'}):
        assert post(client, url, daten).status_code == 400
    assert sql(client.application, 'SELECT verbrauchsanteil FROM umlageschluessel WHERE kostenart = "heizung"') == [(60,)]


def aufbau_verbrauch(client, ablesungen=True):
    iid = aufbau(client)
    e1, e2 = (r[0] for r in sql(client.application, 'SELECT id FROM wohneinheit ORDER BY id'))
    neu(client, iid, kostenart='heizung', betrag='1000,00')
    post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_heizung': 'verbrauch', 'anteil_heizung': '70'})
    if ablesungen:
        for eid, a, b in ((e1, '1000', '1600'), (e2, '500', '1100')):
            zid = zaehler_anlegen(client, eid, 'waerme', f'WMZ-{eid}')
            ablesung(client, zid, '2026-01-01', a)
            ablesung(client, zid, '2026-12-31', b)
    return iid, e1


def test_web_fehler_ohne_zaehler_und_festschreiben_blockiert(client):
    iid, _ = aufbau_verbrauch(client, ablesungen=False)
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'id="abrechnung-fehler"' in html and 'EG: kein Zähler für Wärme/Heizkostenverteiler' in html
    assert 'id="leerstand-anteil"' not in html and 'festschreiben-form' not in html
    assert festschreiben(client, iid).status_code == 400
    assert sql(client.application, 'SELECT COUNT(*) FROM nk_abrechnung') == [(0,)]
    vid = sql(client.application, 'SELECT id FROM mietvertrag')[0][0]
    assert 'EG: kein Zähler' in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')


def test_web_fehlende_ablesung_gemeldet(client):
    iid, e1 = aufbau_verbrauch(client, ablesungen=False)
    zid = zaehler_anlegen(client, e1, 'waerme', 'WMZ-1')
    e2 = sql(client.application, 'SELECT id FROM wohneinheit ORDER BY id')[1][0]
    zid2 = zaehler_anlegen(client, e2, 'waerme', 'WMZ-2')
    ablesung(client, zid, '2026-01-01', '10')
    for z in (zid2,):
        ablesung(client, z, '2026-01-01', '10')
        ablesung(client, z, '2026-12-31', '20')
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'EG, Zähler WMZ-1: Ablesung am 31.12.2026 oder 01.01.2027 fehlt' in html


def test_web_verbrauch_ergebnis_festschreiben_pdf(client):
    iid, _ = aufbau_verbrauch(client)
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Guthaben 70,00 €' in html and 'id="leerstand-anteil">870,00 €' in html  # inkl. Grundsteuer 600/400 and 'Verbrauch (70 %)' in html
    vid = sql(client.application, 'SELECT id FROM mietvertrag')[0][0]
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')
    assert 'data-label="Gesamtwert">1.200<' in html and 'data-label="Wert Mieter">600<' in html and 'data-label="Einheit">kWh<' in html
    assert festschreiben(client, iid).status_code == 302
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')
    # Festschreibung bleibt bei späterer Änderung der Ablesungen unverändert lesbar
    sql(client.application, 'SELECT 1')
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute('UPDATE zaehlerstand SET stand_milli = 1500000 WHERE datum = "2026-12-31"')
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')
    assert 'data-label="Gesamtwert">1.200<' in html and 'data-label="Wert Mieter">600<' in html
