import sqlite3

from app import create_app, db as appdb
from tests.test_app import make_einheit, make_immobilie, post
from tests.test_archiv import archivieren


def setup(client):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    return iid, eid


def zaehler_anlegen(client, eid, art='kaltwasser', nummer='KW-1'):
    r = post(client, f'/einheiten/{eid}/zaehler', {'zaehler_art': art, 'zaehler_nummer': nummer})
    assert r.status_code == 302
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute('SELECT MAX(id) FROM zaehler').fetchone()[0]


def ablesung(client, zid, datum, stand, notiz=''):
    return post(client, f'/zaehler/{zid}/ablesungen',
                {'ablesung_datum': datum, 'ablesung_stand': stand, 'ablesung_notiz': notiz}, form_path=f'/zaehler/{zid}')


def test_schema_idempotent(tmp_path):
    pfad = tmp_path / 'alt.db'
    appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        db.execute("INSERT INTO immobilie(bezeichnung, strasse, plz, ort) VALUES ('a','b','c','d')")
    appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT COUNT(*) FROM immobilie').fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM zaehler').fetchone()[0] == 0


def test_zaehler_anlegen_und_validierung(client):
    iid, eid = setup(client)
    assert 'class="zaehler-link"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)
    zaehler_anlegen(client, eid)
    html = client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    assert 'Zähler: WE 1' in html and 'KW-1' in html and 'Kaltwasser' in html
    for art, nummer in (('kaltwasser', ' '), ('kaltwasser', 'x' * 51), ('strom', 'A')):
        r = post(client, f'/einheiten/{eid}/zaehler', {'zaehler_art': art, 'zaehler_nummer': nummer})
        assert r.status_code == 400 and 'id="zaehler-fehler"' in r.get_data(as_text=True)
    assert client.get('/einheiten/999/zaehler').status_code == 404


def test_flash_beim_anlegen(client):
    _, eid = setup(client)
    r = post(client, f'/einheiten/{eid}/zaehler', {'zaehler_art': 'hkv', 'zaehler_nummer': 'H1'})
    assert 'Zähler angelegt.' in client.get(r.headers['Location']).get_data(as_text=True)


def test_ablesung_verbrauch_und_format(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    assert ablesung(client, zid, '2026-01-01', '100,5').status_code == 302
    r = ablesung(client, zid, '2026-12-31', '130,75')
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Ablesung gespeichert.' in html
    assert '01.01.2026' in html and '100,5 m³' in html and '130,75 m³' in html
    assert 'class="verbrauch" data-label="Verbrauch">30,25 m³' in html
    assert '1.000' not in html
    liste = client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    assert '31.12.2026: 130,75 m³' in liste
    assert 'ablesungen-link' in liste


def test_ablesung_ungueltig(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    for datum, stand in (('', '1'), ('kein', '1'), ('2026-01-01', 'abc'), ('2026-01-01', '-1'),
                         ('2026-01-01', '1,2345')):
        r = ablesung(client, zid, datum, stand)
        assert r.status_code == 400 and 'id="ablesung-fehler"' in r.get_data(as_text=True)


def test_plausibilitaet_neu_und_bearbeiten(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    ablesung(client, zid, '2026-01-01', '100')
    ablesung(client, zid, '2026-12-31', '130')
    r = ablesung(client, zid, '2026-06-30', '90')
    assert r.status_code == 400
    assert 'Der Zählerstand darf nicht kleiner sein als die vorherige Ablesung (Stand am 01.01.2026).' in \
        r.get_data(as_text=True)
    r = ablesung(client, zid, '2026-06-30', '140')
    assert 'nicht größer sein als die nachfolgende Ablesung (Stand am 31.12.2026).' in r.get_data(as_text=True)
    r = ablesung(client, zid, '2026-01-01', '100')
    assert 'Für dieses Datum gibt es bereits eine Ablesung.' in r.get_data(as_text=True)
    ablesung(client, zid, '2026-06-30', '110')
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        mitte, erste = (db.execute('SELECT id FROM zaehlerstand WHERE datum = ?', (d,)).fetchone()[0]
                        for d in ('2026-06-30', '2026-01-01'))
    pfad = f'/zaehlerstaende/{mitte}/bearbeiten'
    form = client.get(pfad).get_data(as_text=True)
    assert 'value="2026-06-30"' in form and 'value="110"' in form
    for datum, stand, text in (('2026-06-30', '99', 'nicht kleiner'), ('2026-06-30', '131', 'nicht größer'),
                               ('2026-01-01', '110', 'bereits eine Ablesung')):
        r = post(client, pfad, {'ablesung_datum': datum, 'ablesung_stand': stand})
        assert r.status_code == 400 and text in r.get_data(as_text=True)
    r = post(client, pfad, {'ablesung_datum': '2026-06-30', 'ablesung_stand': '110', 'ablesung_notiz': 'ok'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/zaehler/{zid}')
    r = post(client, f'/zaehlerstaende/{erste}/bearbeiten', {'ablesung_datum': '2026-01-01', 'ablesung_stand': '101'})
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Ablesung gespeichert.' in html and '9' in html
    assert client.get('/zaehlerstaende/999/bearbeiten').status_code == 404


def test_archiv_409(client):
    iid, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    ablesung(client, zid, '2026-01-01', '100')
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        sid = db.execute('SELECT id FROM zaehlerstand').fetchone()[0]
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 302
    html = client.get(f'/zaehler/{zid}').get_data(as_text=True)
    assert '100 m³' in html and 'ablesung-speichern' not in html
    assert 'zaehler-speichern' not in client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    assert post(client, f'/einheiten/{eid}/zaehler', {'zaehler_art': 'hkv', 'zaehler_nummer': 'x'},
                form_path='/').status_code == 409
    assert ablesung(client, zid, '2026-02-01', '110').status_code == 409
    assert post(client, f'/zaehlerstaende/{sid}/bearbeiten', {'ablesung_datum': '2026-01-01',
                                                              'ablesung_stand': '5'}, form_path='/').status_code == 409


def test_archivierte_immobilie_409(client):
    iid, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    assert ablesung(client, zid, '2026-02-01', '110').status_code == 409
    assert client.get(f'/zaehler/{zid}').status_code == 200


def test_anmeldung_und_csrf(anon, client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    for pfad in (f'/einheiten/{eid}/zaehler', f'/zaehler/{zid}'):
        assert anon.get(pfad).status_code in (302, 401)
    assert anon.post(f'/zaehler/{zid}/ablesungen', data={}).status_code in (302, 400, 401)
    assert client.post(f'/einheiten/{eid}/zaehler', data={'zaehler_art': 'hkv', 'zaehler_nummer': 'x'}).status_code == 400
    assert client.post(f'/zaehler/{zid}/ablesungen', data={'ablesung_datum': '2026-01-01',
                                                           'ablesung_stand': '1'}).status_code == 400
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        assert db.execute('SELECT COUNT(*) FROM zaehlerstand').fetchone()[0] == 0


def test_zu_grosser_stand(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    ablesung(client, zid, '2026-01-01', '1')
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        sid = db.execute('SELECT id FROM zaehlerstand').fetchone()[0]
    for stand in ('9999999999999999', '99999999999999999999', '10000000000'):
        r = ablesung(client, zid, '2026-02-01', stand)
        assert r.status_code == 400 and 'zu groß' in r.get_data(as_text=True)
        assert 'id="ablesung-fehler"' in r.get_data(as_text=True)
        r = post(client, f'/zaehlerstaende/{sid}/bearbeiten', {'ablesung_datum': '2026-01-01', 'ablesung_stand': stand})
        assert r.status_code == 400 and 'zu groß' in r.get_data(as_text=True)
    assert ablesung(client, zid, '2026-02-01', '9999999999,999').status_code == 302
