import re
import sqlite3
from datetime import date, timedelta

from app import create_app
from tests.test_app import VERTRAG, make_einheit, make_immobilie, post, token
from tests.test_bearbeiten import make_vertrag, row

SPERRE = 'Archivieren nicht möglich: Es gibt einen laufenden oder künftigen Mietvertrag.'
HEUTE = date.today().isoformat()


def archiv_daten(**extra):
    return {'archiv_grund': 'verkauft', 'archiv_datum': '2026-01-15', 'archiv_notiz': 'Notiz X', **extra}


def archivieren(client, pfad, **extra):
    return post(client, pfad, archiv_daten(**extra), form_path='/')  # Token aus beliebiger Seite


def mieter_id(app):
    return row(app, 'SELECT MAX(id) FROM mieter')[0]


def test_migration_bestehende_datenbank(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.executescript(
            'CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL, '
            'plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL);'
            'CREATE TABLE wohneinheit(id INTEGER PRIMARY KEY, immobilie_id INTEGER NOT NULL, bezeichnung TEXT NOT NULL, '
            'lage TEXT, wohnflaeche REAL NOT NULL, mea REAL);'
            'CREATE TABLE mieter(id INTEGER PRIMARY KEY, vorname TEXT NOT NULL, nachname TEXT NOT NULL, '
            'email TEXT, telefon TEXT);'
            "INSERT INTO immobilie VALUES (1,'Altbau','Weg 1','10115','Berlin',1,500.5);"
            "INSERT INTO wohneinheit VALUES (1,1,'WE 1','EG',72.5,100);"
            "INSERT INTO mieter VALUES (1,'Erika','Mustermann','e@x.de','123');")
    cfg = {'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad)}
    for _ in range(2):  # zweiter Start ist idempotent
        create_app(cfg)
        with sqlite3.connect(pfad) as db:
            spalten = {t: [r[1] for r in db.execute(f'PRAGMA table_info({t})')]
                       for t in ('immobilie', 'wohneinheit', 'mieter')}
            assert {'archiviert_am', 'archiv_notiz', 'archiv_grund'} <= set(spalten['immobilie'])
            assert {'archiviert_am', 'archiv_notiz'} <= set(spalten['wohneinheit'])
            assert 'archiv_grund' not in spalten['wohneinheit'] + spalten['mieter']
            assert 'archiviert_am' in spalten['mieter']
            assert db.execute('SELECT bezeichnung, gesamt_mea, archiviert_am, archiv_grund FROM immobilie').fetchone() \
                == ('Altbau', 500.5, None, None)
            assert db.execute('SELECT bezeichnung, wohnflaeche, archiviert_am FROM wohneinheit').fetchone() \
                == ('WE 1', 72.5, None)
            assert db.execute('SELECT vorname, email, archiviert_am FROM mieter').fetchone() \
                == ('Erika', 'e@x.de', None)


def test_immobilie_archivieren_und_reaktivieren(client, app):
    iid = make_immobilie(client)
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert 'id="immobilie-archivieren"' in html and 'id="reaktivieren"' not in html
    form = client.get(f'/immobilien/{iid}/archivieren').get_data(as_text=True)
    assert f'value="{HEUTE}"' in form and 'id="archiv_grund"' in form and 'id="archivieren-bestaetigen"' in form
    for text in ('Verkauft', 'Abgerissen', 'Sonstiges'):
        assert f'>{text}</option>' in form
    r = archivieren(client, f'/immobilien/{iid}/archivieren')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}')
    assert row(app, 'SELECT archiviert_am, archiv_grund, archiv_notiz FROM immobilie') == \
        ('2026-01-15', 'verkauft', 'Notiz X')
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert 'id="archiv-status"' in html and 'Archiviert am 15.01.2026' in html and 'Verkauft' in html
    assert 'Notiz X' in html and 'id="reaktivieren"' in html
    for ausgeblendet in ('id="immobilie-bearbeiten"', 'id="neue-einheit"', 'id="immobilie-archivieren"'):
        assert ausgeblendet not in html
    r = post(client, f'/immobilien/{iid}/reaktivieren', {}, form_path=f'/immobilien/{iid}')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}')
    assert row(app, 'SELECT archiviert_am, archiv_grund, archiv_notiz FROM immobilie') == (None, None, None)
    assert 'id="immobilie-archivieren"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)


def test_validierung_400(client, app):
    iid = make_immobilie(client)
    pfad = f'/immobilien/{iid}/archivieren'
    zukunft = (date.today() + timedelta(days=1)).isoformat()
    for extra in ({'archiv_grund': ''}, {'archiv_grund': 'x'}, {'archiv_datum': ''}, {'archiv_datum': 'kaputt'},
                  {'archiv_datum': zukunft}):
        r = archivieren(client, pfad, **extra)
        assert r.status_code == 400, extra
        assert 'id="fehler"' in r.get_data(as_text=True) and 'id="archivieren-bestaetigen"' in r.get_data(as_text=True)
    assert row(app, 'SELECT archiviert_am FROM immobilie')[0] is None
    # Einheit und Mieter benötigen keinen Grund
    eid = make_einheit(client, iid)
    assert archivieren(client, f'/einheiten/{eid}/archivieren', archiv_grund='').status_code == 302


def test_sperre_bei_vertrag(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    make_vertrag(client, eid)  # unbefristet
    for pfad in (f'/immobilien/{iid}/archivieren', f'/einheiten/{eid}/archivieren',
                 f'/mieter/{mieter_id(app)}/archivieren'):
        r = archivieren(client, pfad)
        assert r.status_code == 400 and SPERRE in r.get_data(as_text=True), pfad
    assert row(app, 'SELECT COUNT(*) FROM wohneinheit WHERE archiviert_am IS NOT NULL')[0] == 0
    assert row(app, 'SELECT COUNT(*) FROM immobilie WHERE archiviert_am IS NOT NULL')[0] == 0
    assert row(app, 'SELECT COUNT(*) FROM mieter WHERE archiviert_am IS NOT NULL')[0] == 0


def test_sperre_grenzen_ende_und_zukunft(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    make_vertrag(client, eid, beginn='2025-01-01', ende='2026-01-15')
    # ende >= archiv_datum -> gesperrt
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 400
    # Datum nach Vertragsende -> erlaubt
    r = archivieren(client, f'/einheiten/{eid}/archivieren', archiv_datum='2026-01-16')
    assert r.status_code == 302
    # künftiger Vertrag sperrt den Mieter
    iid2 = make_immobilie(client)
    eid2 = make_einheit(client, iid2)
    zukunft = (date.today() + timedelta(days=30)).isoformat()
    make_vertrag(client, eid2, beginn=zukunft, vorname='Zu', nachname='Kunft')
    r = archivieren(client, f'/mieter/{mieter_id(app)}/archivieren', archiv_datum=HEUTE)
    assert r.status_code == 400 and SPERRE in r.get_data(as_text=True)


def test_sperre_immobilie_ueber_alle_einheiten(client, app):
    iid = make_immobilie(client)
    eid1 = make_einheit(client, iid)
    eid2 = make_einheit(client, iid, einheit_bezeichnung='WE 2')
    make_vertrag(client, eid2)
    assert archivieren(client, f'/einheiten/{eid1}/archivieren').status_code == 302
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 400


def test_mieter_archivieren_nach_vertragsende(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    make_vertrag(client, eid, beginn='2024-01-01', ende='2025-12-31')
    mid = mieter_id(app)
    assert 'id="mieter-archivieren"' in client.get(f'/mieter/{mid}/bearbeiten').get_data(as_text=True)
    r = archivieren(client, f'/mieter/{mid}/archivieren')
    assert r.status_code == 302 and r.headers['Location'].endswith('/mieter')
    html = client.get(f'/mieter/{mid}/bearbeiten').get_data(as_text=True)
    assert 'id="archiv-status"' in html and 'id="reaktivieren"' in html and 'id="mieter-speichern"' not in html
    r = post(client, f'/mieter/{mid}/reaktivieren', {}, form_path=f'/mieter/{mid}/bearbeiten')
    assert r.status_code == 302 and r.headers['Location'].endswith('/mieter')
    assert row(app, 'SELECT archiviert_am, archiv_notiz FROM mieter') == (None, None)


def test_schreibschutz_409(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    make_vertrag(client, eid, beginn='2024-01-01', ende='2024-12-31')
    mid = mieter_id(app)
    vid = row(app, 'SELECT id FROM mietvertrag')[0]
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 302
    assert archivieren(client, f'/mieter/{mid}/archivieren').status_code == 302
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    gueltig = {'bezeichnung': 'Neu', 'strasse': 'S', 'plz': '1', 'ort': 'O'}
    assert post(client, f'/immobilien/{iid}/bearbeiten', gueltig, form_path='/') \
        .status_code == 409
    assert post(client, f'/einheiten/{eid}/bearbeiten', {'einheit_bezeichnung': 'N', 'wohnflaeche': '5'},
                form_path='/').status_code == 409
    assert post(client, f'/mieter/{mid}/bearbeiten', {'vorname': 'A', 'nachname': 'B'},
                form_path='/').status_code == 409
    assert post(client, f'/immobilien/{iid}/einheiten/neu', {'einheit_bezeichnung': 'N', 'wohnflaeche': '5'},
                form_path='/').status_code == 409
    assert post(client, f'/einheiten/{eid}/vertraege/neu', VERTRAG,
                form_path='/').status_code == 409
    assert post(client, f'/vertraege/{vid}/bearbeiten', {**VERTRAG, 'ende': '2024-12-31'},
                form_path='/').status_code == 409
    assert client.get(f'/immobilien/{iid}/einheiten/neu').status_code == 409
    assert client.get(f'/einheiten/{eid}/vertraege/neu').status_code == 409
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 409  # doppelt
    assert row(app, 'SELECT bezeichnung FROM immobilie')[0] == 'Haus A'
    assert row(app, 'SELECT COUNT(*) FROM wohneinheit')[0] == 1 and row(app, 'SELECT COUNT(*) FROM mietvertrag')[0] == 1
    html = client.get(f'/immobilien/{iid}?archiv=1').get_data(as_text=True)
    assert 'neuer-vertrag' not in html and 'id="neue-einheit"' not in html
    assert 'id="vertrag-bearbeiten"' not in client.get(f'/vertraege/{vid}').get_data(as_text=True)


def test_einheit_archivierung_kaskadiert_nicht_und_reaktivierung_gesperrt(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    assert row(app, 'SELECT archiviert_am FROM wohneinheit')[0] is None  # nicht automatisch archiviert
    # Einheit einer archivierten Immobilie: Archivieren/Reaktivieren gesperrt
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 409
    with sqlite3.connect(app.config['DATABASE']) as db:
        db.execute("UPDATE wohneinheit SET archiviert_am = '2026-01-01'")
    r = post(client, f'/einheiten/{eid}/reaktivieren', {}, form_path=f'/immobilien/{iid}')
    assert r.status_code == 409
    assert row(app, 'SELECT archiviert_am FROM wohneinheit')[0] == '2026-01-01'
    post(client, f'/immobilien/{iid}/reaktivieren', {}, form_path=f'/immobilien/{iid}')
    r = post(client, f'/einheiten/{eid}/reaktivieren', {}, form_path=f'/immobilien/{iid}')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}')
    assert row(app, 'SELECT archiviert_am FROM wohneinheit')[0] is None


def test_filter_startseite_einheiten_und_mieter(client, app):
    iid = make_immobilie(client, bezeichnung='Haus Alt')
    iid2 = make_immobilie(client, bezeichnung='Haus Neu')
    eid = make_einheit(client, iid2)
    make_einheit(client, iid2, einheit_bezeichnung='WE 2')
    eid3 = make_einheit(client, iid)
    make_vertrag(client, eid3, beginn='2020-01-01', ende='2020-12-31')
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 302
    html = client.get('/').get_data(as_text=True)
    assert 'Haus Alt' not in html and 'Haus Neu' in html and 'id="archiv-anzeigen"' in html
    assert '<span>Einheiten: 1</span>' in html  # nur aktive Einheiten
    html = client.get('/?archiv=1').get_data(as_text=True)
    assert re.search(r'class="immobilie-karte archiviert">.*Haus Alt.*Archiviert', html, re.S)
    assert html.count('immobilie-karte archiviert') == 1
    # Einheitentabelle
    html = client.get(f'/immobilien/{iid2}').get_data(as_text=True)
    assert 'WE 2' in html and 'class="archiviert"' not in html and 'id="archiv-anzeigen"' in html
    html = client.get(f'/immobilien/{iid2}?archiv=1').get_data(as_text=True)
    assert html.count('class="archiviert"') == 1
    # Tabelle erscheint mit archiv=1, auch wenn nur archivierte Einheiten existieren
    assert archivieren(client, f'/einheiten/{make_einheit(client, iid2, einheit_bezeichnung="X")}/archivieren')
    iid3 = make_immobilie(client, bezeichnung='Haus Nur')
    nur = make_einheit(client, iid3)
    archivieren(client, f'/einheiten/{nur}/archivieren')
    assert 'id="einheiten"' not in client.get(f'/immobilien/{iid3}').get_data(as_text=True)
    assert 'id="einheiten"' in client.get(f'/immobilien/{iid3}?archiv=1').get_data(as_text=True)
    # Mieterliste
    assert archivieren(client, f'/mieter/{mieter_id(app)}/archivieren').status_code == 302
    html = client.get('/mieter').get_data(as_text=True)
    assert 'Mustermann' not in html and 'id="archiv-anzeigen"' in html
    html = client.get('/mieter?archiv=1').get_data(as_text=True)
    assert 'Mustermann' in html and 'class="archiviert"' in html and 'Archiviert' in html


def test_csrf_und_methoden(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    make_vertrag(client, eid, beginn='2024-01-01', ende='2024-12-31')
    mid = mieter_id(app)
    for pfad in (f'/immobilien/{iid}/archivieren', f'/einheiten/{eid}/archivieren', f'/mieter/{mid}/archivieren'):
        assert client.post(pfad, data=archiv_daten()).status_code == 400
    assert row(app, 'SELECT COUNT(*) FROM immobilie WHERE archiviert_am IS NOT NULL')[0] == 0
    with sqlite3.connect(app.config['DATABASE']) as db:
        db.execute("UPDATE immobilie SET archiviert_am = '2026-01-01'")
        db.execute("UPDATE mieter SET archiviert_am = '2026-01-01'")
        db.execute("UPDATE wohneinheit SET archiviert_am = '2026-01-01'")
    for art, i in (('immobilien', iid), ('mieter', mid), ('einheiten', eid)):
        assert client.post(f'/{art}/{i}/reaktivieren').status_code == 400
        assert client.get(f'/{art}/{i}/reaktivieren').status_code == 405
    assert row(app, 'SELECT COUNT(*) FROM immobilie WHERE archiviert_am IS NOT NULL')[0] == 1
    assert row(app, 'SELECT COUNT(*) FROM mieter WHERE archiviert_am IS NOT NULL')[0] == 1
    assert row(app, 'SELECT COUNT(*) FROM wohneinheit WHERE archiviert_am IS NOT NULL')[0] == 1


def test_einheit_archivieren_oberflaeche(client, app):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    html = client.get(f'/einheiten/{eid}/bearbeiten').get_data(as_text=True)
    assert 'id="einheit-archivieren"' in html and 'id="einheit-speichern"' in html
    r = archivieren(client, f'/einheiten/{eid}/archivieren')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}')
    html = client.get(f'/einheiten/{eid}/bearbeiten').get_data(as_text=True)
    assert 'id="archiv-status"' in html and 'id="reaktivieren"' in html and 'id="einheit-speichern"' not in html
