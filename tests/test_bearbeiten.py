import sqlite3

import pytest

from tests.test_app import VERTRAG, make_einheit, make_immobilie, post, token


def make_vertrag(client, eid, **extra):
    r = post(client, f'/einheiten/{eid}/vertraege/neu', {**VERTRAG, **extra})
    assert r.status_code == 302, r.get_data(as_text=True)
    return int(r.headers['Location'].rsplit('/', 1)[1])


def row(app, sql, *args):
    with sqlite3.connect(app.config['DATABASE']) as db:
        return db.execute(sql, args).fetchone()


def test_immobilie_bearbeiten(client, app):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='1000,5')
    html = client.get(f'/immobilien/{iid}/bearbeiten').get_data(as_text=True)
    assert 'value="Haus A"' in html and 'value="1000,5"' in html and 'checked' in html
    assert 'name="gesamt_mea"' not in html
    assert 'id="immobilie-bearbeiten"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)
    r = post(client, f'/immobilien/{iid}/bearbeiten', {'bezeichnung': 'Haus B', 'strasse': 'Weg 2', 'plz': '1',
                                                     'ort': 'Ulm'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}')
    assert row(app, 'SELECT bezeichnung, strasse, ist_weg, gesamt_mea FROM immobilie') == ('Haus B', 'Weg 2', 0, None)


def test_immobilie_validierung_und_404(client, app):
    iid = make_immobilie(client)
    r = post(client, f'/immobilien/{iid}/bearbeiten', {'bezeichnung': '', 'strasse': 'X', 'plz': '1', 'ort': 'U'})
    assert r.status_code == 400 and 'Bezeichnung ist ein Pflichtfeld' in r.get_data(as_text=True)
    assert 'value="X"' in r.get_data(as_text=True)
    assert row(app, 'SELECT bezeichnung FROM immobilie')[0] == 'Haus A'
    assert client.get('/immobilien/99/bearbeiten').status_code == 404
    assert post(client, '/immobilien/99/bearbeiten', {}, form_path=f'/immobilien/{iid}/bearbeiten').status_code == 404


def test_einheit_bearbeiten(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid, lage='EG', mea='12,5')
    html = client.get(f'/einheiten/{eid}/bearbeiten').get_data(as_text=True)
    assert 'value="72,5"' in html and 'value="12,5"' in html and 'value="EG"' in html
    assert 'class="einheit-bearbeiten"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)
    r = post(client, f'/einheiten/{eid}/bearbeiten', {'einheit_bezeichnung': 'WE 9', 'wohnflaeche': '80'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}')
    assert row(app, 'SELECT bezeichnung, lage, wohnflaeche, mea FROM wohneinheit') == ('WE 9', None, 80.0, None)


def test_einheit_validierung_und_404(client, app):
    eid = make_einheit(client, make_immobilie(client))
    r = post(client, f'/einheiten/{eid}/bearbeiten', {'einheit_bezeichnung': 'Neu', 'wohnflaeche': '0'})
    assert r.status_code == 400 and 'value="Neu"' in r.get_data(as_text=True)
    assert row(app, 'SELECT wohnflaeche FROM wohneinheit')[0] == 72.5
    assert client.get('/einheiten/99/bearbeiten').status_code == 404


def test_mieter_bearbeiten(client, app):
    vid = make_vertrag(client, make_einheit(client, make_immobilie(client)))
    mid = row(app, 'SELECT id FROM mieter')[0]
    assert 'class="mieter-bearbeiten"' in client.get('/mieter').get_data(as_text=True)
    assert 'value="Erika"' in client.get(f'/mieter/{mid}/bearbeiten').get_data(as_text=True)
    r = post(client, f'/mieter/{mid}/bearbeiten', {'vorname': 'E', 'nachname': 'M', 'telefon': '0171'})
    assert r.status_code == 302 and r.headers['Location'].endswith('/mieter')
    assert row(app, 'SELECT vorname, nachname, email, telefon FROM mieter') == ('E', 'M', None, '0171')
    r = post(client, f'/mieter/{mid}/bearbeiten', {'vorname': '', 'nachname': 'M'})
    assert r.status_code == 400 and 'Vorname ist ein Pflichtfeld' in r.get_data(as_text=True)
    assert client.get('/mieter/99/bearbeiten').status_code == 404
    assert vid


def test_vertrag_bearbeiten_und_beenden(client, app):
    vid = make_vertrag(client, make_einheit(client, make_immobilie(client)))
    assert 'id="vertrag-bearbeiten"' in client.get(f'/vertraege/{vid}').get_data(as_text=True)
    html = client.get(f'/vertraege/{vid}/bearbeiten').get_data(as_text=True)
    assert 'value="650,00"' in html and 'value="2026-01-01"' in html and 'id="vorname"' not in html
    r = post(client, f'/vertraege/{vid}/bearbeiten', {**VERTRAG, 'ende': '2026-12-31', 'kaltmiete': '700,50'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/vertraege/{vid}')
    assert row(app, 'SELECT ende, kaltmiete_cent FROM mietvertrag') == ('2026-12-31', 70050)
    assert '31.12.2026' in client.get(f'/vertraege/{vid}').get_data(as_text=True)


def test_vertrag_ende_vor_beginn_und_validierung(client, app):
    vid = make_vertrag(client, make_einheit(client, make_immobilie(client)))
    r = post(client, f'/vertraege/{vid}/bearbeiten', {**VERTRAG, 'ende': '2025-12-31'},
             form_path=f'/vertraege/{vid}/bearbeiten')
    assert r.status_code == 400 and 'nicht vor dem Beginn' in r.get_data(as_text=True)
    assert 'value="2025-12-31"' in r.get_data(as_text=True)
    r = post(client, f'/vertraege/{vid}/bearbeiten', {**VERTRAG, 'personen': '0'})
    assert r.status_code == 400
    assert row(app, 'SELECT ende, personen FROM mietvertrag') == (None, 2)
    assert client.get('/vertraege/99/bearbeiten').status_code == 404


def test_vertrag_ueberschneidung_beim_bearbeiten(client, app):
    eid = make_einheit(client, make_immobilie(client))
    a = make_vertrag(client, eid, beginn='2026-01-01', ende='2026-06-30')
    b = make_vertrag(client, eid, beginn='2026-07-01', ende='2026-12-31', nachname='Zwei')
    # eigener Vertrag ausgenommen
    r = post(client, f'/vertraege/{a}/bearbeiten', {**VERTRAG, 'beginn': '2026-02-01', 'ende': '2026-06-30'})
    assert r.status_code == 302
    # fremder Vertrag blockiert
    r = post(client, f'/vertraege/{a}/bearbeiten', {**VERTRAG, 'beginn': '2026-02-01', 'ende': '2026-07-01'})
    assert r.status_code == 400 and 'überschneidet' in r.get_data(as_text=True)
    r = post(client, f'/vertraege/{b}/bearbeiten', {**VERTRAG, 'beginn': '2026-07-01', 'ende': ''})
    assert r.status_code == 302
    assert row(app, 'SELECT ende FROM mietvertrag WHERE id = ?', a)[0] == '2026-06-30'


PFADE = ['/immobilien/1/bearbeiten', '/einheiten/1/bearbeiten', '/mieter/1/bearbeiten', '/vertraege/1/bearbeiten']


@pytest.mark.parametrize('path', PFADE)
def test_anmeldung_und_csrf(client, app, path):
    make_vertrag(client, make_einheit(client, make_immobilie(client)))
    assert client.post(path, data={}).status_code == 400  # ohne CSRF-Token
    anon = app.test_client()
    r = anon.get(path)
    assert r.status_code == 302 and r.headers['Location'].endswith('/anmelden')
    t = token(anon, '/anmelden')
    r = anon.post(path, data={'csrf_token': t})
    assert r.status_code == 302 and r.headers['Location'].endswith('/anmelden')
