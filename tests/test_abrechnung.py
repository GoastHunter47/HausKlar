import sqlite3
from datetime import date

import pytest

from app import create_app
from app.abrechnung import berechne, vorauszahlung_soll
from app.kosten import KOSTENARTEN
from tests.test_app import make_einheit, make_immobilie, post, token
from tests.test_archiv import archivieren
from tests.test_belege import neu, sql

ARTEN = [(k, n) for k, n, u in KOSTENARTEN if u]


def einheit(i, flaeche=50, mea=None, **extra):
    return {'id': i, 'bezeichnung': f'WE {i}', 'wohnflaeche': flaeche, 'mea': mea, 'archiviert_am': None, **extra}


def vertrag(i, we, beginn='2026-01-01', ende=None, vz=10000, personen=1):
    return {'id': i, 'wohneinheit_id': we, 'beginn': beginn, 'ende': ende, 'nk_vorauszahlung_cent': vz,
            'personen': personen}


def beleg(betrag, art='grundsteuer', we=None):
    return {'kostenart': art, 'betrag_cent': betrag, 'wohneinheit_id': we}


def rechne(einheiten, vertraege, belege, schluessel=None, jahr=2026, **extra):
    return berechne(jahr, einheiten, vertraege, belege, schluessel or {}, ARTEN, **extra)


def anteile(r):
    return [v['anteil_cent'] for v in r['vertraege']]


def test_wohnflaeche():
    r = rechne([einheit(1, 60), einheit(2, 40)], [vertrag(1, 1)], [beleg(100000)])
    assert anteile(r) == [60000] and r['leerstand_cent'] == 40000 and r['gesamt_cent'] == 100000
    assert r['vertraege'][0]['positionen'][0]['anteil_text'] == '60,00 von 100,00 m², 365/365 Tage'


def test_einheiten_personen_mea():
    es = [einheit(1, 60, mea=30), einheit(2, 40, mea=70)]
    vs = [vertrag(1, 1, personen=1), vertrag(2, 2, personen=3)]
    assert anteile(rechne(es, vs, [beleg(100000)], {'grundsteuer': 'einheiten'})) == [50000, 50000]
    assert anteile(rechne(es, vs, [beleg(100000)], {'grundsteuer': 'personen'})) == [25000, 75000]
    r = rechne(es, vs, [beleg(100000)], {'grundsteuer': 'mea'})
    assert anteile(r) == [30000, 70000] and r['leerstand_cent'] == 0


def test_personen_ohne_personentage_traegt_vermieter():
    r = rechne([einheit(1)], [], [beleg(5000)], {'grundsteuer': 'personen'})
    assert r['leerstand_cent'] == 5000 and r['vertraege'] == []


def test_mieterwechsel_und_leerstand():
    vs = [vertrag(1, 1, ende='2026-06-30'), vertrag(2, 1, beginn='2026-08-01')]
    r = rechne([einheit(1)], vs, [beleg(36500)])
    assert anteile(r) == [18100, 15300]  # 181 und 153 von 365 Tagen
    assert r['leerstand_cent'] == 36500 - 33400  # 31 Tage Leerstand
    assert [v['tage'] for v in r['vertraege']] == [181, 153]


def test_schaltjahr():
    r = rechne([einheit(1)], [vertrag(1, 1, beginn='2024-07-02')], [beleg(36600)], jahr=2024)
    assert r['jahrestage'] == 366 and r['vertraege'][0]['tage'] == 183 and anteile(r) == [18300]


def test_beleg_mit_einheit_geht_an_einheit():
    es = [einheit(1), einheit(2)]
    r = rechne(es, [vertrag(1, 1, ende='2026-06-30'), vertrag(2, 2)], [beleg(36500, we=1)])
    assert anteile(r) == [18100, 0] and r['leerstand_cent'] == 18400


def test_rundung_summe_gleich_gesamt():
    es = [einheit(1, 33), einheit(2, 33), einheit(3, 34)]
    vs = [vertrag(i, i) for i in (1, 2, 3)]
    r = rechne(es, vs, [beleg(1001), beleg(777, 'wasser')], {'wasser': 'einheiten'})
    assert sum(anteile(r)) + r['leerstand_cent'] == 1778 == r['gesamt_cent']


def test_halbe_cent_kaufmaennisch():
    r = rechne([einheit(1, 50), einheit(2, 50)], [vertrag(1, 1)], [beleg(5)])
    assert anteile(r) == [3]  # 2,5 -> 3


def test_vorauszahlung_beginn_ende_im_monat():
    assert vorauszahlung_soll(31000, date(2026, 1, 16), date(2026, 3, 31)) == 16000 + 31000 * 2
    assert vorauszahlung_soll(30000, date(2026, 4, 1), date(2026, 4, 15)) == 15000
    assert vorauszahlung_soll(10000, date(2026, 1, 1), date(2026, 12, 31)) == 120000


def test_ergebnis_nachzahlung_guthaben_ausgeglichen():
    r = rechne([einheit(1)], [vertrag(1, 1, vz=0)], [beleg(1000)])
    assert r['vertraege'][0]['saldo_cent'] == 1000
    r = rechne([einheit(1)], [vertrag(1, 1, vz=10000)], [beleg(120000)])
    assert r['vertraege'][0]['saldo_cent'] == 0


def test_mea_fehler():
    es = [einheit(1, mea=10), einheit(2, mea=None)]
    assert rechne(es, [vertrag(1, 1)], [beleg(100)], {'grundsteuer': 'mea'})['fehler'] == ['WE 2']
    es = [einheit(1, mea=0), einheit(2, mea=0)]
    assert rechne(es, [], [beleg(100)], {'grundsteuer': 'mea'})['fehler'] == ['WE 1', 'WE 2']


# --- Web ---

def aufbau(client, weg=False):
    iid = make_immobilie(client, **({'weg': '1', 'gesamt_wohnflaeche': '100'} if weg else {}))
    e1 = make_einheit(client, iid, einheit_bezeichnung='EG', wohnflaeche='60', **({'mea': '60'} if weg else {}))
    make_einheit(client, iid, einheit_bezeichnung='OG', wohnflaeche='40', **({'mea': '40'} if weg else {}))
    r = post(client, f'/einheiten/{e1}/vertraege/neu',
             {'vorname': 'Erika', 'nachname': 'Beispiel', 'beginn': '2026-01-01', 'kaltmiete': '500',
              'nk_vorauszahlung': '100', 'personen': '2'})
    assert r.status_code == 302
    vid = int(r.headers['Location'].rsplit('/', 1)[1])
    # Soll 12 × 600 € vollständig gezahlt: Ist = Soll (1.200 € Vorauszahlung)
    post(client, f'/vertraege/{vid}/zahlungen', {'zahlung_datum': '2026-01-01', 'zahlung_betrag': '7200'},
         form_path=f'/vertraege/{vid}/konto')
    neu(client, iid, betrag='1000,00')
    neu(client, iid, kostenart='instandhaltung', betrag='999,00')
    return iid


def test_uebersicht_und_einzelabrechnung(client):
    iid = aufbau(client)
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'Nebenkostenabrechnung: Haus A 2026' in html and 'Guthaben 600,00 €' in html
    assert 'id="leerstand-anteil">400,00 €' in html and 'Instandhaltung' not in html
    assert 'Vorläufig (aus aktuellen Daten berechnet)' in html
    vid = sql(client.application, 'SELECT id FROM mietvertrag')[0][0]
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'Guthaben: 600,00 €' in html and 'data-label="Gesamtwert">100,00<' in html and 'data-label="Wert Mieter">60,00<' in html and 'data-label="Einheit">m²<' in html
    assert client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').status_code == 404
    assert client.get('/vertraege/999/abrechnung').status_code == 404
    assert client.get('/immobilien/999/abrechnung').status_code == 404
    assert 'keine Mietverträge' in client.get(f'/immobilien/{iid}/abrechnung?jahr=2025').get_data(as_text=True)


def test_jahr_ausserhalb_standard(client):
    iid = aufbau(client)
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=1999').get_data(as_text=True)
    assert f'Haus A {date.today().year - 1}' in html


def test_schluessel_speichern_und_wirkung(client):
    iid = aufbau(client)
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert 'id="schluessel-titel"' in html and 'name="schluessel_grundsteuer"' in html and 'value="mea"' not in html
    r = post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': 'einheiten'})
    assert r.status_code == 302
    assert 'Umlageschlüssel gespeichert.' in client.get(r.headers['Location']).get_data(as_text=True)
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'Guthaben 700,00 €' in html and 'id="leerstand-anteil">500,00 €' in html


def test_schluessel_validierung(client):
    iid = aufbau(client)
    for wert in ('mea', 'verbrauch', ''):
        r = post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': wert})
        assert r.status_code == 400 and 'Ungültiger Umlageschlüssel.' in r.get_data(as_text=True)
    assert sql(client.application, 'SELECT COUNT(*) FROM umlageschluessel') == [(0,)]


def test_mea_bei_weg(client):
    iid = aufbau(client, weg=True)
    r = post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': 'mea'})
    assert r.status_code == 302
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'Guthaben 600,00 €' in html
    sql(client.application, 'SELECT 1')
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute('UPDATE wohneinheit SET mea = NULL WHERE bezeichnung = ?', ('OG',))
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'id="abrechnung-fehler"' in html and 'Für den Umlageschlüssel MEA fehlen Angaben bei: OG' in html


def test_archivierte_immobilie_409(client):
    iid = make_immobilie(client)
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert 'id="schluessel-speichern"' not in html and 'id="schluessel-grundsteuer"' not in html
    r = client.post(f'/immobilien/{iid}/umlageschluessel', data={'schluessel_grundsteuer': 'einheiten'})
    assert r.status_code in (400, 409)
    token_ = token(client, '/immobilien/neu')
    r = client.post(f'/immobilien/{iid}/umlageschluessel',
                    data={'csrf_token': token_, 'schluessel_grundsteuer': 'einheiten'})
    assert r.status_code == 409


def test_anmeldung_und_csrf(app, anon, client):
    iid = aufbau(client)
    vid = sql(app, 'SELECT id FROM mietvertrag')[0][0]
    for pfad in (f'/immobilien/{iid}/abrechnung', f'/immobilien/{iid}/umlageschluessel', f'/vertraege/{vid}/abrechnung'):
        r = anon.get(pfad)
        assert r.status_code == 302 and '/anmelden' in r.headers['Location']
    assert anon.post(f'/immobilien/{iid}/umlageschluessel', data={}).status_code in (302, 400)
    assert client.post(f'/immobilien/{iid}/umlageschluessel',
                       data={'schluessel_grundsteuer': 'einheiten'}).status_code == 400
    assert sql(app, 'SELECT COUNT(*) FROM umlageschluessel') == [(0,)]
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert 'id="abrechnung-link"' in html and 'id="umlageschluessel-link"' in html


def test_schema_idempotent_bestehende_db(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.executescript("CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL, "
                         "plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL);"
                         "INSERT INTO immobilie VALUES (1,'Altbau','Weg 1','10115','Berlin',0,NULL);")
    for _ in range(2):
        create_app({'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad), 'BELEG_DATEIEN': str(tmp_path / 'b')})
        with sqlite3.connect(pfad) as db:
            assert db.execute('SELECT COUNT(*) FROM umlageschluessel').fetchone() == (0,)
            assert db.execute('SELECT bezeichnung FROM immobilie').fetchall() == [('Altbau',)]
