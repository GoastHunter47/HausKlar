import re

from app.abrechnung import berechne
from app.kosten import KOSTENARTEN
from tests.test_abrechnung import ARTEN, beleg, einheit, rechne, vertrag
from tests.test_app import make_einheit, make_immobilie, post, token
from tests.test_archiv import archivieren
from tests.test_belege import neu, sql


def aufbau(client):
    iid = make_immobilie(client)
    e1 = make_einheit(client, iid, einheit_bezeichnung='EG', wohnflaeche='60')
    e2 = make_einheit(client, iid, einheit_bezeichnung='OG', wohnflaeche='40')
    r = post(client, f'/einheiten/{e1}/vertraege/neu',
             {'vorname': 'Erika', 'nachname': 'Beispiel', 'beginn': '2026-01-01', 'kaltmiete': '500',
              'nk_vorauszahlung': '100', 'personen': '2'})
    vid = int(r.headers['Location'].rsplit('/', 1)[1])
    neu(client, iid, betrag='1000,00')
    return iid, e1, e2, vid


def anlegen(client, iid, e1, e2, name='Garten', a1='3', a2='1', form_path=None, **extra):
    return post(client, f'/immobilien/{iid}/umlageschluessel/eigene/neu',
                {'eigener_name': name, 'eigene_beschreibung': 'Nach Gartenanteilen.',
                 f'anteil-einheit-{e1}': a1, f'anteil-einheit-{e2}': a2, **extra}, form_path)


def test_anlegen_bearbeiten_und_liste(client):
    iid, e1, e2, _ = aufbau(client)
    html = client.get(f'/immobilien/{iid}/umlageschluessel/eigene/neu').get_data(as_text=True)
    for i in (f'anteil-einheit-{e1}', f'anteil-einheit-{e2}', 'eigener_name', 'eigene_beschreibung',
              'eigener-schluessel-speichern'):
        assert f'id="{i}"' in html
    assert anlegen(client, iid, e1, e2, a1='2,5').status_code == 302
    sid = sql(client.application, 'SELECT id FROM eigener_umlageschluessel')[0][0]
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert 'id="neuer-eigener-schluessel"' in html and f'id="eigener-schluessel-bearbeiten-{sid}"' in html
    assert 'Garten' in html and '3,5' in html and 'id="fehlende-anteile"' not in html
    assert sql(client.application, 'SELECT wert FROM eigener_umlageschluessel_anteil ORDER BY einheit_id') \
        == [(2.5,), (1.0,)]
    html = client.get(f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/bearbeiten').get_data(as_text=True)
    assert 'value="Garten"' in html and 'value="2,5"' in html and 'id="eigener-schluessel-loeschen"' in html
    r = post(client, f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/bearbeiten',
             {'eigener_name': 'Garten neu', 'eigene_beschreibung': 'Neu', f'anteil-einheit-{e1}': '',
              f'anteil-einheit-{e2}': '4'})
    assert r.status_code == 302
    assert sql(client.application, 'SELECT name, beschreibung FROM eigener_umlageschluessel') == [('Garten neu', 'Neu')]
    assert sql(client.application, 'SELECT wert FROM eigener_umlageschluessel_anteil ORDER BY einheit_id') \
        == [(0.0,), (4.0,)]


def test_validierung(client):
    iid, e1, e2, _ = aufbau(client)
    assert anlegen(client, iid, e1, e2).status_code == 302
    faelle = [{'name': ''}, {'name': 'x' * 81}, {'name': 'Garten'}, {'eigene_beschreibung': ''},
              {'eigene_beschreibung': 'x' * 1001}, {'a1': '-1'}, {'a1': 'abc'}, {'a1': '0', 'a2': ''}]
    for f in faelle:
        extra = {'eigene_beschreibung': f['eigene_beschreibung']} if 'eigene_beschreibung' in f else {}
        r = anlegen(client, iid, e1, e2, name=f.get('name', 'Neu'), a1=f.get('a1', '1'), a2=f.get('a2', '1'), **extra)
        html = r.get_data(as_text=True)
        assert r.status_code == 400 and 'id="fehler"' in html, f
        assert f'value="{f.get("name", "Neu")}"' in html and f'name="anteil-einheit-{e1}"' in html
    assert sql(client.application, 'SELECT COUNT(*) FROM eigener_umlageschluessel') == [(1,)]
    r = anlegen(client, iid, e1, e2, name='Dezimal', a1='1,5', a2='0.5')
    assert r.status_code == 302


def test_loeschen(client):
    iid, e1, e2, _ = aufbau(client)
    anlegen(client, iid, e1, e2)
    sid = sql(client.application, 'SELECT id FROM eigener_umlageschluessel')[0][0]
    pfad = f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/bearbeiten'
    post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': f'eigen-{sid}'})
    r = post(client, f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/loeschen', {}, pfad)
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and 'id="fehler"' in html and 'Grundsteuer' in html
    assert sql(client.application, 'SELECT COUNT(*) FROM eigener_umlageschluessel') == [(1,)]
    post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': 'wohnflaeche'})
    r = post(client, f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/loeschen', {}, pfad)
    assert r.status_code == 302
    assert sql(client.application, 'SELECT COUNT(*) FROM eigener_umlageschluessel') == [(0,)]
    assert sql(client.application, 'SELECT COUNT(*) FROM eigener_umlageschluessel_anteil') == [(0,)]


def test_auswahl_zuordnung_und_erlaeuterung(client):
    iid, e1, e2, vid = aufbau(client)
    anlegen(client, iid, e1, e2)
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert re.search(r'<select id="schluessel-grundsteuer".*?<option value="eigen-1">Garten</option>', html, re.S)
    assert post(client, f'/immobilien/{iid}/umlageschluessel',
                {'schluessel_grundsteuer': 'eigen-1', 'schluessel_wasser': 'eigen-1'}).status_code == 302
    assert sql(client.application, "SELECT schluessel FROM umlageschluessel WHERE kostenart = 'grundsteuer'") \
        == [('eigen-1',)]
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert re.search(r'id="erlaeuterung-grundsteuer"[^>]*>\s*Nach Gartenanteilen\.', html)
    assert re.search(r'<option value="eigen-1" selected>', html)
    # unbekannter oder fremder Schlüssel
    r = post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': 'eigen-99'})
    assert r.status_code == 400
    # Einzelabrechnung, Übersicht und PDF
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'data-label="Gesamtwert">4<' in html and 'data-label="Wert Mieter">3<' in html and 'data-label="Einheit">Anteile<' in html
    assert 'Guthaben' in html or 'Nachzahlung' in html
    uebersicht = client.get(f'/immobilien/{iid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'Garten: 3 von 4 Anteilen' in uebersicht and 'Nach Gartenanteilen.' in uebersicht
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    assert pdf.status_code == 200 and b'Garten' in pdf.data and b'Rechenweg' not in pdf.data


def test_fehlender_anteil_spaetere_einheit(client):
    iid, e1, e2, _ = aufbau(client)
    anlegen(client, iid, e1, e2)
    make_einheit(client, iid, einheit_bezeichnung='DG', wohnflaeche='30')
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert re.search(r'id="fehlende-anteile"[^>]*>[^<]*Garten: DG', html)


def test_archivierte_immobilie_schreibgeschuetzt(client):
    iid, e1, e2, _ = aufbau(client)
    anlegen(client, iid, e1, e2)
    sid = sql(client.application, 'SELECT id FROM eigener_umlageschluessel')[0][0]
    # laufender Vertrag blockiert Archivieren: Vertrag beenden
    sql(client.application, 'SELECT 1')
    import sqlite3
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute("UPDATE mietvertrag SET ende = '2026-01-10'")
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert 'id="neuer-eigener-schluessel"' not in html and 'id="eigene-schluessel"' in html
    assert client.get(f'/immobilien/{iid}/umlageschluessel/eigene/neu').status_code == 409
    assert anlegen(client, iid, e1, e2, name='Zwei', form_path='/').status_code == 409
    assert post(client, f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/bearbeiten',
                {'eigener_name': 'X'}, '/').status_code == 409
    assert post(client, f'/immobilien/{iid}/umlageschluessel/eigene/{sid}/loeschen', {}, '/').status_code == 409
    assert sql(client.application, 'SELECT name FROM eigener_umlageschluessel') == [('Garten',)]


def test_csrf_und_anmeldung(app, anon, client):
    iid, e1, e2, _ = aufbau(client)
    anlegen(client, iid, e1, e2)
    basis = f'/immobilien/{iid}/umlageschluessel/eigene'
    for pfad in (f'{basis}/neu', f'{basis}/1/bearbeiten'):
        assert anon.get(pfad).status_code == 302
        assert anon.post(pfad, data={}).status_code in (302, 400)
        assert client.post(pfad, data={'eigener_name': 'X'}).status_code == 400
    assert client.post(f'{basis}/1/loeschen', data={}).status_code == 400
    assert client.get(f'{basis}/1/loeschen').status_code == 405
    assert sql(app, 'SELECT COUNT(*) FROM eigener_umlageschluessel') == [(1,)]
    assert client.get(f'{basis}/99/bearbeiten').status_code == 404


# --- Rechenkern ---

EIGENE = {'eigen-1': {'name': 'Garten', 'beschreibung': 'Text', 'anteile': {1: 3, 2: 1}}}


def test_berechnung_anteile_und_zeit():
    es = [einheit(1), einheit(2)]
    # Vollzeit (Anteil 3 von 4), Teiljahr 2. Hälfte-Vertrag in Einheit 2 (184 Tage), Rest Leerstand
    vs = [vertrag(1, 1), vertrag(2, 2, beginn='2026-07-01')]
    r = rechne(es, vs, [beleg(100000)], {'grundsteuer': 'eigen-1'}, eigene=EIGENE)
    assert r['fehler'] is None
    assert r['vertraege'][0]['anteil_cent'] == 75000
    assert r['vertraege'][1]['anteil_cent'] == round(100000 * 184 / 365 / 4)
    assert r['leerstand_cent'] == 100000 - sum(v['anteil_cent'] for v in r['vertraege'])
    p = r['vertraege'][0]['positionen'][0]
    assert p['anteil_text'] == 'Garten: 3 von 4 Anteilen, 365/365 Tage' and p['erlaeuterung'] == 'Text'
    assert r['kosten'][0]['schluessel_name'] == 'Garten'


def test_berechnung_fehlender_anteil_zaehlt_null_und_bestand_unveraendert():
    es = [einheit(1), einheit(2)]
    vs = [vertrag(1, 1), vertrag(2, 2)]
    r = rechne(es, vs, [beleg(1000)], {'grundsteuer': 'eigen-1'},
               eigene={'eigen-1': {'name': 'G', 'beschreibung': 'T', 'anteile': {1: 2.5}}})
    assert [v['anteil_cent'] for v in r['vertraege']] == [1000, 0]
    assert r['vertraege'][0]['positionen'][0]['anteil_text'].startswith('G: 2,5 von 2,5 Anteilen')
    alt = rechne(es, vs, [beleg(1000)], {'grundsteuer': 'wohnflaeche'}, eigene=EIGENE)
    assert [v['anteil_cent'] for v in alt['vertraege']] == [500, 500]
    assert 'schluessel_name' not in alt['vertraege'][0]['positionen'][0]
