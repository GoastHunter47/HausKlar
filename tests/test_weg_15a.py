import re
import sqlite3

import pytest

from app import create_app
from tests.test_app import make_einheit, make_immobilie, post


def zeile(app, sql, *args):
    with sqlite3.connect(app.config['DATABASE']) as db:
        return db.execute(sql, args).fetchall()


def test_weg_ohne_gesamtwohnflaeche_abgelehnt(client, app):
    data = {'bezeichnung': 'Haus W', 'strasse': 'Weg 1', 'plz': '01234', 'ort': 'Musterstadt', 'weg': '1'}
    r = post(client, '/immobilien/neu', data)
    assert r.status_code == 400
    assert 'Bitte die Gesamtwohnfläche der WEG angeben.' in r.get_data(as_text=True)
    assert zeile(app, 'SELECT COUNT(*) FROM immobilie') == [(0,)]


def test_weg_speichert_fest_100_und_zeigt_angaben(client, app):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='480,5')
    assert zeile(app, 'SELECT gesamt_mea, gesamt_wohnflaeche FROM immobilie') == [(100, 480.5)]
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert 'Gesamt-MEA: 100 %' in html and 'Gesamtwohnfläche: 480,50 m²' in html
    form = client.get(f'/immobilien/{iid}/bearbeiten').get_data(as_text=True)
    assert 'id="gesamt_mea"' not in form and 'Gesamt-MEA: 100 %' in form
    assert 'id="gesamt_wohnflaeche"' in form and 'required' not in re.search(r'<input id="gesamt_wohnflaeche"[^>]*>', form).group(0)


def test_nicht_weg_ohne_flaeche_moeglich(client, app):
    make_immobilie(client, gesamt_wohnflaeche='99')
    assert zeile(app, 'SELECT ist_weg, gesamt_mea, gesamt_wohnflaeche FROM immobilie') == [(0, None, None)]


@pytest.mark.parametrize('wert,ok', [('0', True), ('100', True), ('25,5', True), ('-1', False),
                                     ('100,01', False), ('x', False)])
def test_mea_grenzen(client, app, wert, ok):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    r = post(client, f'/immobilien/{iid}/einheiten/neu', {'einheit_bezeichnung': 'WE', 'wohnflaeche': '50', 'mea': wert})
    assert (r.status_code == 302) == ok
    if not ok:
        assert 'Der MEA muss zwischen 0 und 100 % liegen.' in r.get_data(as_text=True)


def test_mea_komma_und_anzeige(client, app):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    make_einheit(client, iid, mea='25,5')
    assert zeile(app, 'SELECT mea FROM wohneinheit') == [(25.5,)]
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert '25,50 %' in html and 'id="mea-hinweis"' not in html
    assert 'MEA (%)' in client.get(f'/immobilien/{iid}/einheiten/neu').get_data(as_text=True)


def test_fehlende_gesamtwohnflaeche_hinweis(client, app):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    with sqlite3.connect(app.config['DATABASE']) as db:
        db.execute('UPDATE immobilie SET gesamt_wohnflaeche = NULL')
    assert 'id="wohnflaeche-hinweis"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)


def alte_db(pfad, immobilien, einheiten):
    with sqlite3.connect(pfad) as db:
        db.executescript(
            'CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL, '
            'plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL);'
            'CREATE TABLE wohneinheit(id INTEGER PRIMARY KEY, immobilie_id INTEGER NOT NULL, bezeichnung TEXT NOT NULL, '
            'lage TEXT, wohnflaeche REAL NOT NULL, mea REAL);')
        db.executemany("INSERT INTO immobilie VALUES (?,'H','S','1','O',?,?)", immobilien)
        db.executemany("INSERT INTO wohneinheit VALUES (?,?,'WE',NULL,50,?)", einheiten)


def test_migration_umrechnung_idempotent(tmp_path):
    pfad = tmp_path / 'alt.db'
    alte_db(pfad, [(1, 1, 1000), (2, 1, 100), (3, 1, None), (4, 1, 0), (5, 0, None)],
            [(1, 1, 250), (2, 1, 333), (3, 1, None), (4, 2, 40), (5, 3, 150), (6, 4, 30)])
    cfg = {'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad)}
    ergebnis = []
    for _ in range(3):
        create_app(cfg)
        with sqlite3.connect(pfad) as db:
            ergebnis.append((db.execute('SELECT id, gesamt_mea FROM immobilie ORDER BY id').fetchall(),
                             db.execute('SELECT id, mea FROM wohneinheit ORDER BY id').fetchall()))
    assert ergebnis[0] == ergebnis[1] == ergebnis[2]
    immo, we = ergebnis[0]
    assert immo == [(1, 100), (2, 100), (3, 100), (4, 100), (5, None)]
    assert we == [(1, 25.0), (2, 33.3), (3, None), (4, 40.0), (5, 150.0), (6, 30.0)]


def test_migration_ueber_100_wird_gemeldet(tmp_path):
    pfad = tmp_path / 'alt.db'
    alte_db(pfad, [(1, 1, None)], [(1, 1, 150)])
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad)})
    c = app.test_client()
    html = c.get('/einrichtung', follow_redirects=True).get_data(as_text=True)
    t = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    c.post('/einrichtung', data={'csrf_token': t, 'benutzername': 'admin', 'passwort': 'Test-Admin-Passwort-1',
                                 'passwort_wiederholung': 'Test-Admin-Passwort-1'})
    assert 'id="mea-hinweis"' in c.get('/immobilien/1').get_data(as_text=True)
