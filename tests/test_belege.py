import sqlite3
from datetime import date

from app import create_app
from tests.test_app import make_einheit, make_immobilie, post, token
from tests.test_archiv import archivieren

JAHR = date.today().year


def beleg_daten(**extra):
    return {'kostenart': 'grundsteuer', 'abrechnungsjahr': '2026', 'datum': '2026-02-15', 'betrag': '480,00',
            'lieferant': 'Stadtkasse', 'beschreibung': '', 'wohneinheit': '', **extra}


def neu(client, iid, **extra):
    return post(client, f'/immobilien/{iid}/belege/neu', beleg_daten(**extra))


def sql(app, query, *args):
    with sqlite3.connect(app.config['DATABASE']) as db:
        return db.execute(query, args).fetchall()


def test_schema_bestehende_datenbank(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.executescript(
            'CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL, '
            'plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL);'
            "INSERT INTO immobilie VALUES (1,'Altbau','Weg 1','10115','Berlin',0,NULL);")
    cfg = {'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad)}
    for _ in range(2):
        create_app(cfg)
        with sqlite3.connect(pfad) as db:
            assert db.execute('SELECT bezeichnung FROM immobilie').fetchall() == [('Altbau',)]
            assert db.execute('SELECT COUNT(*) FROM beleg').fetchone() == (0,)
            assert db.execute("SELECT name FROM sqlite_master WHERE name = 'idx_beleg_immobilie_jahr'").fetchone()


def test_anmeldepflicht(app, client):
    iid = make_immobilie(client)
    neu(client, iid)
    anon = app.test_client()
    for pfad in (f'/immobilien/{iid}/belege', f'/immobilien/{iid}/belege/neu', '/belege/1/bearbeiten'):
        r = anon.get(pfad)
        assert r.status_code == 302 and '/anmelden' in r.headers['Location']
    assert anon.post(f'/immobilien/{iid}/belege/neu', data=beleg_daten()).status_code in (302, 400)
    assert len(sql(app, 'SELECT id FROM beleg')) == 1


def test_csrf(app, client):
    iid = make_immobilie(client)
    assert client.post(f'/immobilien/{iid}/belege/neu', data=beleg_daten()).status_code == 400
    neu(client, iid)
    assert client.post('/belege/1/bearbeiten', data=beleg_daten(betrag='1')).status_code == 400
    assert sql(app, 'SELECT betrag_cent FROM beleg') == [(48000,)]


def test_anlegen_und_weiterleitung(app, client):
    iid = make_immobilie(client)
    r = neu(client, iid, abrechnungsjahr='2025', datum='2025-03-01')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}/belege?jahr=2025')
    assert sql(app, 'SELECT kostenart, betrag_cent, lieferant, beschreibung, wohneinheit_id FROM beleg') \
        == [('grundsteuer', 48000, 'Stadtkasse', None, None)]
    html = client.get(f'/immobilien/{iid}/belege/neu').get_data(as_text=True)
    assert f'id="abrechnungsjahr" name="abrechnungsjahr" inputmode="numeric" value="{JAHR}"' in html
    assert 'Ganze Immobilie' in html and 'value="sonstiges"' in html
    assert 'id="belege-link"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)


def test_validierung(app, client):
    iid = make_immobilie(client)
    anderes = make_immobilie(client, bezeichnung='Haus B')
    fremd = make_einheit(client, anderes)
    r = neu(client, iid, lieferant=' ', betrag='')
    t = r.get_data(as_text=True)
    assert r.status_code == 400 and 'Rechnungssteller ist ein Pflichtfeld.' in t and 'Betrag ist ein Pflichtfeld.' in t
    assert 'Der Betrag muss größer als 0 sein.' in neu(client, iid, betrag='0').get_data(as_text=True)
    assert 'Der Betrag muss größer als 0 sein.' in neu(client, iid, betrag='-5').get_data(as_text=True)
    assert neu(client, iid, betrag='abc').status_code == 400
    assert neu(client, iid, kostenart='gibtsnicht').status_code == 400
    assert neu(client, iid, abrechnungsjahr='1999').status_code == 400
    assert neu(client, iid, abrechnungsjahr='2101').status_code == 400
    assert neu(client, iid, datum='').status_code == 400
    assert neu(client, iid, datum='kein-datum').status_code == 400
    r = neu(client, iid, wohneinheit=str(fremd))
    assert r.status_code == 400 and 'Die Wohneinheit gehört nicht zu dieser Immobilie.' in r.get_data(as_text=True)
    assert neu(client, iid, wohneinheit='999').status_code == 400
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(0,)]
    assert 'value="Fehler"' in neu(client, iid, betrag='0', lieferant='Fehler').get_data(as_text=True)
    assert neu(client, iid, lieferant='Gültig').status_code == 302


def test_summen_und_sortierung(app, client):
    iid = make_immobilie(client)
    neu(client, iid, datum='2026-03-10', kostenart='instandhaltung', betrag='250,00', lieferant='Maler')
    neu(client, iid, datum='2026-02-15', kostenart='grundsteuer', betrag='480,00')
    neu(client, iid, datum='2026-05-01', kostenart='grundsteuer', betrag='20,50', lieferant='Nachtrag')
    html = client.get(f'/immobilien/{iid}/belege?jahr=2026').get_data(as_text=True)
    assert html.count('class="beleg-bearbeiten"') == 3
    assert html.index('Stadtkasse') < html.index('Maler') < html.index('Nachtrag')
    assert 'id="summe-umlagefaehig">500,50 €' in html
    assert 'id="summe-nicht-umlagefaehig">250,00 €' in html
    assert html.count('class="nicht-umlagefaehig"') == 1 and 'nicht umlagefähig</span>' in html
    summen = html.split('id="summen"')[1]
    assert 'Grundsteuer</td><td data-label="Summe">500,50 €' in summen
    assert 'Instandhaltung/Reparaturen</td><td data-label="Summe">250,00 €' in summen
    assert 'Ganze Immobilie' in html


def test_jahresfilter_und_standardjahr(app, client):
    iid = make_immobilie(client)
    leer = client.get(f'/immobilien/{iid}/belege').get_data(as_text=True)
    assert f'Noch keine Belege für {JAHR} erfasst.' in leer
    neu(client, iid, abrechnungsjahr='2023', datum='2023-01-01', betrag='10')
    neu(client, iid, abrechnungsjahr='2024', datum='2024-01-01', betrag='20', lieferant='Lief24')
    html = client.get(f'/immobilien/{iid}/belege').get_data(as_text=True)
    assert 'Lief24' in html and 'Belege und Kosten: Haus A 2024' in html
    auswahl = html.split('id="jahr-auswahl"')[1].split('</p>')[0]
    assert 'jahr=2023' in auswahl and str(JAHR) in auswahl
    html = client.get(f'/immobilien/{iid}/belege?jahr=2023').get_data(as_text=True)
    assert 'Lief24' not in html and '10,00 €' in html
    assert 'Noch keine Belege für 2022 erfasst.' in client.get(f'/immobilien/{iid}/belege?jahr=2022').get_data(as_text=True)


def test_bearbeiten(app, client):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    neu(client, iid)
    html = client.get('/belege/1/bearbeiten').get_data(as_text=True)
    assert 'value="480,00"' in html and 'value="Stadtkasse"' in html and 'value="2026-02-15"' in html
    r = post(client, '/belege/1/bearbeiten', beleg_daten(betrag='500,00', wohneinheit=str(eid), abrechnungsjahr='2027',
                                                         kostenart='muell', beschreibung='Tonnen'))
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}/belege?jahr=2027')
    assert sql(app, 'SELECT kostenart, betrag_cent, wohneinheit_id, abrechnungsjahr, beschreibung FROM beleg') \
        == [('muell', 50000, eid, 2027, 'Tonnen')]
    assert post(client, '/belege/1/bearbeiten', beleg_daten(betrag='0')).status_code == 400
    assert client.get('/belege/99/bearbeiten').status_code == 404
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(1,)]


def test_archivierte_einheit_und_immobilie(app, client):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid)
    neu(client, iid, wohneinheit=str(eid))
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 302
    form = client.get(f'/immobilien/{iid}/belege/neu').get_data(as_text=True)
    assert f'value="{eid}"' not in form
    assert f'value="{eid}" selected' in client.get('/belege/1/bearbeiten').get_data(as_text=True)
    assert neu(client, iid, wohneinheit=str(eid)).status_code == 400
    assert 'WE 1' in client.get(f'/immobilien/{iid}/belege?jahr=2026').get_data(as_text=True)
    assert post(client, '/belege/1/bearbeiten', beleg_daten(betrag='1')).status_code == 302

    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    html = client.get(f'/immobilien/{iid}/belege?jahr=2026').get_data(as_text=True)
    assert 'Stadtkasse' in html and 'id="neuer-beleg"' not in html and 'beleg-bearbeiten' not in html
    assert client.get(f'/immobilien/{iid}/belege/neu').status_code == 409
    t = token(client, '/')
    assert client.post(f'/immobilien/{iid}/belege/neu', data=dict(beleg_daten(), csrf_token=t)).status_code == 409
    assert client.post('/belege/1/bearbeiten', data=dict(beleg_daten(betrag='9'), csrf_token=t)).status_code == 409
    assert sql(app, 'SELECT betrag_cent FROM beleg') == [(100,)]
