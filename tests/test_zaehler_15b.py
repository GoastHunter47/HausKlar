import sqlite3

import pytest

from app import db as appdb
from tests.test_abrechnung import einheit, rechne, vertrag, beleg
from tests.test_app import post
from tests.test_zaehler import ablesung, setup
from tests.test_verbrauch import zaehler as z_dict


def anlegen(client, eid, art, einheit_wert, nummer='Z-1', **extra):
    daten = {'zaehler_art': art, 'zaehler_einheit': einheit_wert, 'zaehler_nummer': nummer, **extra}
    return post(client, f'/einheiten/{eid}/zaehler', daten)


def zeilen(client):
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute('SELECT art, nummer, einheit, standort, pruefziffer FROM zaehler ORDER BY id').fetchall()


def test_gaszaehler_anlegen_mit_kuerzeln_und_feldern(client):
    _, eid = setup(client)
    assert anlegen(client, eid, 'gas', 'kWh', 'GZ-1', zaehler_standort='Hausanschlussraum',
                   zaehler_pruefziffer='12').status_code == 302
    assert zeilen(client) == [('gas', 'GZ-1', 'kWh', 'Hausanschlussraum', '12')]
    html = client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    for text in ('Gaszähler (GZ)', 'Hausanschlussraum', 'kWh', 'Prüfziffer / HK-Bewertung', 'id="zaehler_standort"',
                 'id="zaehler_pruefziffer"', 'id="zaehler_einheit"', '<td data-label="Kürzel">GZ</td>'):
        assert text in html
    for art, kuerzel in (('kaltwasser', 'KWZ'), ('warmwasser', 'WWZ'), ('waerme', 'WMZ'), ('hkv', 'HKV')):
        assert anlegen(client, eid, art, '', f'{kuerzel}-1').status_code == 302
    html = client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    assert all(f'<td data-label="Kürzel">{k}</td>' in html for k in ('KWZ', 'WWZ', 'WMZ', 'HKV'))
    assert [r[2] for r in zeilen(client)] == ['kWh', 'm3', 'm3', 'kWh', 'Einheiten']


@pytest.mark.parametrize('art,wert,ok', [
    ('kaltwasser', 'm3', True), ('kaltwasser', 'kWh', False), ('warmwasser', 'm3', True), ('warmwasser', 'MWh', False),
    ('gas', 'm3', True), ('gas', 'kWh', True), ('gas', 'MWh', False), ('gas', 'Einheiten', False),
    ('waerme', 'kWh', True), ('waerme', 'MWh', True), ('waerme', 'm3', False),
    ('hkv', 'Einheiten', True), ('hkv', 'MWh', False), ('hkv', 'xyz', False)])
def test_kombinationspruefung(client, art, wert, ok):
    _, eid = setup(client)
    r = anlegen(client, eid, art, wert)
    if ok:
        assert r.status_code == 302 and len(zeilen(client)) == 1
    else:
        html = r.get_data(as_text=True)
        assert r.status_code == 400 and 'id="zaehler-fehler"' in html
        assert 'Die Einheit passt nicht zur Zählerart.' in html and zeilen(client) == []


def test_laengen_standort_pruefziffer(client):
    _, eid = setup(client)
    assert anlegen(client, eid, 'hkv', '', zaehler_standort='x' * 81).status_code == 400
    assert anlegen(client, eid, 'hkv', '', zaehler_pruefziffer='9' * 41).status_code == 400
    assert anlegen(client, eid, 'hkv', '', zaehler_standort='x' * 80, zaehler_pruefziffer='9' * 40).status_code == 302


def test_einheit_am_ablesefeld_und_in_tabelle(client):
    _, eid = setup(client)
    anlegen(client, eid, 'waerme', 'MWh', 'WMZ-1')
    assert ablesung(client, 1, '2026-01-15', '12,5').status_code == 302
    html = client.get('/zaehler/1').get_data(as_text=True)
    assert '<span id="ablesung-einheit">MWh</span>' in html and '12,5 MWh' in html
    anlegen(client, eid, 'kaltwasser', '', 'KW-1')
    assert '<span id="ablesung-einheit">m³</span>' in client.get('/zaehler/2').get_data(as_text=True)
    assert 'id="ablesung-einheit"' in client.get('/zaehlerstaende/1/bearbeiten').get_data(as_text=True)


def test_tausch_uebernimmt_felder(client):
    _, eid = setup(client)
    anlegen(client, eid, 'waerme', 'MWh', 'WMZ-1', zaehler_standort='Keller')
    ablesung(client, 1, '2026-01-15', '10')
    daten = {'tausch_datum': '2026-02-01', 'tausch_endstand': '11', 'tausch_nummer': 'WMZ-2',
             'tausch_startstand': '0', 'tausch_einheit': 'kWh', 'tausch_standort': 'Heizraum',
             'tausch_pruefziffer': '5'}
    assert post(client, '/zaehler/1/tausch', daten, form_path='/zaehler/1').status_code == 302
    assert zeilen(client)[1] == ('waerme', 'WMZ-2', 'kWh', 'Heizraum', '5')
    daten = {**daten, 'tausch_datum': '2026-03-01', 'tausch_endstand': '1', 'tausch_nummer': 'WMZ-3',
             'tausch_einheit': 'm3'}
    r = post(client, '/zaehler/2/tausch', daten, form_path='/zaehler/2')
    assert r.status_code == 400 and 'Die Einheit passt nicht zur Zählerart.' in r.get_data(as_text=True)


def test_migration_check_erweitert_und_idempotent(tmp_path):
    pfad = tmp_path / 'alt.db'
    alt = appdb.SCHEMA.replace(", 'gas'))", '))')
    assert alt != appdb.SCHEMA
    with sqlite3.connect(pfad) as db:
        db.executescript(alt)
        db.execute("INSERT INTO immobilie(bezeichnung, strasse, plz, ort) VALUES ('H','S','1','O')")
        db.execute("INSERT INTO wohneinheit(immobilie_id, bezeichnung, wohnflaeche) VALUES (1,'WE',50)")
        db.execute("INSERT INTO zaehler(id, wohneinheit_id, art, nummer, angelegt_am) VALUES (7,1,'waerme','A','2026-01-01')")
        db.execute("INSERT INTO zaehler(id, wohneinheit_id, art, nummer, angelegt_am) VALUES (9,1,'waerme','B','2026-02-01')")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO zaehler(wohneinheit_id, art, nummer, angelegt_am) VALUES (1,'gas','G','x')")
        db.execute("INSERT INTO zaehlerstand(zaehler_id, datum, stand_milli) VALUES (7,'2026-01-01',5)")
    for _ in range(2):
        appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT id, nummer, einheit, standort, pruefziffer FROM zaehler ORDER BY id').fetchall() == [
            (7, 'A', None, None, None), (9, 'B', None, None, None)]
        db.execute("INSERT INTO zaehler(wohneinheit_id, art, nummer, angelegt_am) VALUES (1,'gas','G','x')")
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
        assert db.execute('SELECT stand_milli FROM zaehlerstand WHERE zaehler_id = 7').fetchone() == (5,)
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name = 'idx_zaehler_einheit'").fetchone()
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name = 'zaehler_neu'").fetchone() is None


def waerme(i, einheit_wert, anfang, ende, we=1):
    return {**z_dict(i, we, 'waerme', **{'2026_01_01': anfang, '2026_12_31': ende}), 'einheit': einheit_wert}


def test_mwh_wird_in_kwh_umgerechnet():
    es = [einheit(1, 50), einheit(2, 50)]
    zs = [waerme(1, 'kWh', 0, 500), waerme(2, 'MWh', 0, 1, we=2)]
    r = rechne(es, [vertrag(1, 1)], [beleg(100000, 'heizung')], {'heizung': 'verbrauch'}, zaehler=zs,
               verbrauchsanteil={'heizung': 70})
    assert r['fehler'] is None
    assert 'von 1.500 kWh' in r['vertraege'][0]['positionen'][0]['anteil_text']


def test_nur_mwh_bleibt_mwh():
    r = rechne([einheit(1, 100)], [vertrag(1, 1)], [beleg(100000, 'heizung')], {'heizung': 'verbrauch'},
               zaehler=[waerme(1, 'MWh', 0, 3)], verbrauchsanteil={'heizung': 70})
    assert 'von 3 MWh' in r['vertraege'][0]['positionen'][0]['anteil_text']


def test_gas_gemischte_einheiten_ist_fehler():
    es = [einheit(1, 50), einheit(2, 50)]
    gas = lambda i, e, we: {**z_dict(i, we, 'gas', **{'2026_01_01': 0, '2026_12_31': 10}), 'einheit': e}
    r = rechne(es, [vertrag(1, 1)], [beleg(1000, 'heizung')], {'heizung': 'verbrauch'},
               zaehler=[gas(1, 'm3', 1), gas(2, 'kWh', 2)], verbrauchsanteil={'heizung': 70})
    assert any('Gaszähler mit unterschiedlichen Einheiten' in f for f in r['fehler'])
    r = rechne(es, [vertrag(1, 1)], [beleg(1000, 'heizung')], {'heizung': 'verbrauch'},
               zaehler=[gas(1, 'm3', 1), gas(2, 'm3', 2)], verbrauchsanteil={'heizung': 70})
    assert r['fehler'] is None
