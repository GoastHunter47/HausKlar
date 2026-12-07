import re
import sqlite3

import pytest
from werkzeug.security import check_password_hash

from app import auth, create_app
from tests.conftest import ADMIN_PW
from tests.test_app import post, token

# Schema der Datenbank im Stand von Commit 8205319 (vor der Benutzertabelle).
LEGACY_SCHEMA = '''
CREATE TABLE IF NOT EXISTS factory_metadata(version INTEGER);
CREATE TABLE IF NOT EXISTS immobilie(
    id INTEGER PRIMARY KEY,
    bezeichnung TEXT NOT NULL,
    strasse TEXT NOT NULL,
    plz TEXT NOT NULL,
    ort TEXT NOT NULL,
    ist_weg INTEGER NOT NULL DEFAULT 0 CHECK (ist_weg IN (0, 1)),
    gesamt_mea REAL CHECK (gesamt_mea IS NULL OR gesamt_mea >= 0)
);
CREATE TABLE IF NOT EXISTS wohneinheit(
    id INTEGER PRIMARY KEY,
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    bezeichnung TEXT NOT NULL,
    lage TEXT,
    wohnflaeche REAL NOT NULL CHECK (wohnflaeche > 0),
    mea REAL CHECK (mea IS NULL OR mea >= 0)
);
CREATE TABLE IF NOT EXISTS mieter(
    id INTEGER PRIMARY KEY,
    vorname TEXT NOT NULL,
    nachname TEXT NOT NULL,
    email TEXT,
    telefon TEXT
);
CREATE TABLE IF NOT EXISTS mietvertrag(
    id INTEGER PRIMARY KEY,
    wohneinheit_id INTEGER NOT NULL REFERENCES wohneinheit(id),
    mieter_id INTEGER NOT NULL REFERENCES mieter(id),
    beginn TEXT NOT NULL,
    ende TEXT,
    kaltmiete_cent INTEGER NOT NULL CHECK (kaltmiete_cent >= 0),
    nk_vorauszahlung_cent INTEGER NOT NULL CHECK (nk_vorauszahlung_cent >= 0),
    personen INTEGER NOT NULL CHECK (personen >= 1),
    CHECK (ende IS NULL OR ende >= beginn)
);
CREATE INDEX IF NOT EXISTS idx_wohneinheit_immobilie ON wohneinheit(immobilie_id);
CREATE INDEX IF NOT EXISTS idx_vertrag_einheit ON mietvertrag(wohneinheit_id);
'''

PW = 'Zweites-Passwort-2026'


def rows(app, sql, *args):
    with sqlite3.connect(app.config['DATABASE']) as db:
        return db.execute(sql, args).fetchall()


def login(app, name, pw):
    c = app.test_client()
    return c, post(c, '/anmelden', {'benutzername': name, 'passwort': pw})


def add_user(client, name, pw=PW, admin=False):
    data = {'benutzername': name, 'passwort': pw, 'passwort_wiederholung': pw}
    if admin:
        data['ist_admin'] = '1'
    return post(client, '/benutzer/neu', data)


def user_id(app, name):
    return rows(app, 'SELECT id FROM benutzer WHERE benutzername = ?', name)[0][0]


def test_migration_keeps_legacy_data(tmp_path):
    path = tmp_path / 'alt.db'
    with sqlite3.connect(path) as db:
        db.executescript(LEGACY_SCHEMA)
        db.execute("INSERT INTO immobilie(id,bezeichnung,strasse,plz,ort) VALUES (1,'Altbau','Weg 1','10115','Berlin')")
        db.execute("INSERT INTO wohneinheit(id,immobilie_id,bezeichnung,wohnflaeche) VALUES (1,1,'WE 1',60)")
        db.execute("INSERT INTO mieter(id,vorname,nachname) VALUES (1,'Max','Muster')")
        db.execute("INSERT INTO mietvertrag(wohneinheit_id,mieter_id,beginn,kaltmiete_cent,nk_vorauszahlung_cent,personen)"
                   " VALUES (1,1,'2025-01-01',50000,10000,2)")
    cfg = {'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(path)}
    create_app(cfg)
    app = create_app(cfg)  # idempotent
    assert rows(app, 'SELECT bezeichnung FROM immobilie') == [('Altbau',)]
    assert rows(app, 'SELECT kaltmiete_cent, personen FROM mietvertrag') == [(50000, 2)]
    assert rows(app, 'SELECT COUNT(*) FROM wohneinheit, mieter') == [(1,)]
    assert rows(app, 'SELECT COUNT(*) FROM benutzer') == [(0,)]
    cols = [r[1] for r in rows(app, 'PRAGMA table_info(benutzer)')]
    assert cols == ['id', 'benutzername', 'passwort_hash', 'ist_admin', 'aktiv', 'fehlversuche', 'gesperrt_bis']


def test_ersteinrichtung_and_lock(app):
    c = app.test_client()
    for path in ('/', '/mieter', '/benutzer', '/anmelden', '/immobilien/neu', '/gibt-es-nicht'):
        r = c.get(path)
        assert r.status_code == 302 and r.headers['Location'].endswith('/einrichtung'), path
    assert c.get('/static/style.css').status_code == 200
    page = c.get('/einrichtung').get_data(as_text=True)
    for ident in ('benutzername', 'passwort', 'passwort_wiederholung', 'einrichten'):
        assert f'id="{ident}"' in page
    r = post(c, '/einrichtung', {'benutzername': 'a', 'passwort': 'kurz', 'passwort_wiederholung': 'kurz'})
    assert r.status_code == 400 and count_users(app) == 0
    r = post(c, '/einrichtung', {'benutzername': 'a', 'passwort': PW, 'passwort_wiederholung': PW})
    assert r.status_code == 302 and r.headers['Location'] == '/'
    assert 'id="angemeldet"' in c.get('/').get_data(as_text=True)
    assert rows(app, 'SELECT ist_admin, aktiv FROM benutzer') == [(1, 1)]
    other = app.test_client()
    r = other.get('/einrichtung')
    assert r.status_code == 302 and r.headers['Location'].endswith('/anmelden')
    r = post(other, '/einrichtung', {'benutzername': 'b', 'passwort': PW, 'passwort_wiederholung': PW},
             form_path='/anmelden')
    assert r.status_code == 403 and count_users(app) == 1


def count_users(app):
    return rows(app, 'SELECT COUNT(*) FROM benutzer')[0][0]


@pytest.mark.parametrize('path', ['/', '/immobilien/neu', '/immobilien/1', '/immobilien/1/einheiten/neu',
                                  '/einheiten/1/vertraege/neu', '/mieter', '/vertraege/1', '/benutzer',
                                  '/benutzer/neu', '/konto/passwort', '/unbekannt'])
def test_login_required(client, app, path):
    anon = app.test_client()
    r = anon.get(path)
    assert r.status_code == 302 and r.headers['Location'].endswith('/anmelden')


def test_post_routes_require_login(client, app):
    anon = app.test_client()
    t = token(anon, '/anmelden')
    for path in ('/immobilien/neu', '/benutzer/neu', '/konto/passwort', '/benutzer/1/aktiv'):
        r = anon.post(path, data={'csrf_token': t, 'bezeichnung': 'x'})
        assert r.status_code == 302 and r.headers['Location'].endswith('/anmelden')


def test_login_success_wrong_password_and_cookie(client, app):
    c, r = login(app, 'admin', 'falsches-passwort')
    assert r.status_code == 401
    assert 'Benutzername oder Passwort ist falsch.' in r.get_data(as_text=True)
    assert 'id="fehler"' in r.get_data(as_text=True)
    c, r = login(app, 'unbekannt', 'falsches-passwort')
    assert r.status_code == 401
    c, r = login(app, 'admin', ADMIN_PW)
    assert r.status_code == 302
    cookie = r.headers['Set-Cookie']
    assert 'HttpOnly' in cookie and 'SameSite=Lax' in cookie
    assert 'id="hauptnavigation"' in c.get('/').get_data(as_text=True)


def test_lockout_after_five_failures(client, app, monkeypatch):
    now = [1_000_000]
    monkeypatch.setattr(auth, 'jetzt', lambda: now[0])
    c = app.test_client()
    for _ in range(5):
        assert post(c, '/anmelden', {'benutzername': 'admin', 'passwort': 'falsch-falsch-1'}).status_code == 401
    assert rows(app, 'SELECT gesperrt_bis FROM benutzer')[0][0] == now[0] + 300
    assert post(c, '/anmelden', {'benutzername': 'admin', 'passwort': ADMIN_PW}).status_code == 401  # gesperrt
    now[0] += 301
    assert post(c, '/anmelden', {'benutzername': 'admin', 'passwort': ADMIN_PW}).status_code == 302
    assert rows(app, 'SELECT fehlversuche, gesperrt_bis FROM benutzer') == [(0, None)]


def test_failed_attempts_reset_on_success(client, app):
    for _ in range(4):
        login(app, 'admin', 'falsch-falsch-1')
    login(app, 'admin', ADMIN_PW)
    assert rows(app, 'SELECT fehlversuche FROM benutzer') == [(0,)]


def test_disabled_account_rejected(client, app):
    add_user(client, 'zweite')
    assert post(client, f'/benutzer/{user_id(app, "zweite")}/aktiv', {'aktiv': '0'}, '/benutzer').status_code == 302
    c, r = login(app, 'zweite', PW)
    assert r.status_code == 401 and 'Benutzername oder Passwort ist falsch.' in r.get_data(as_text=True)


def test_disabling_ends_existing_session(client, app):
    add_user(client, 'zweite')
    c, _ = login(app, 'zweite', PW)
    assert c.get('/').status_code == 200
    post(client, f'/benutzer/{user_id(app, "zweite")}/aktiv', {'aktiv': '0'}, '/benutzer')
    assert c.get('/').status_code == 302


def test_non_admin_gets_403(client, app):
    add_user(client, 'zweite')
    c, _ = login(app, 'zweite', PW)
    html = c.get('/').get_data(as_text=True)
    assert '/benutzer' not in html
    assert c.get('/benutzer').status_code == 403
    assert c.get('/benutzer/neu').status_code == 403
    t = token(c, '/konto/passwort')
    for path, data in (('/benutzer/neu', {'benutzername': 'x', 'passwort': PW, 'passwort_wiederholung': PW}),
                       (f'/benutzer/{user_id(app, "admin")}/aktiv', {'aktiv': '0'}),
                       (f'/benutzer/{user_id(app, "admin")}/admin', {'ist_admin': '0'}),
                       (f'/benutzer/{user_id(app, "admin")}/passwort', {'passwort': PW, 'passwort_wiederholung': PW})):
        assert c.post(path, data=dict(data, csrf_token=t)).status_code == 403
    assert count_users(app) == 2
    assert '/benutzer' in client.get('/').get_data(as_text=True)


def test_admin_manages_accounts(client, app):
    r = add_user(client, 'zweite')
    assert r.status_code == 302
    html = client.get('/benutzer').get_data(as_text=True)
    assert 'id="benutzer-liste"' in html and 'zweite' in html and 'id="neuer-benutzer"' in html
    uid = user_id(app, 'zweite')
    assert post(client, f'/benutzer/{uid}/admin', {'ist_admin': '1'}, '/benutzer').status_code == 302
    assert rows(app, 'SELECT ist_admin FROM benutzer WHERE id = ?', uid) == [(1,)]
    assert post(client, f'/benutzer/{uid}/admin', {'ist_admin': '0'}, '/benutzer').status_code == 302
    assert rows(app, 'SELECT ist_admin FROM benutzer WHERE id = ?', uid) == [(0,)]
    neu = 'Neues-Passwort-4711'
    assert post(client, f'/benutzer/{uid}/passwort', {'passwort': neu, 'passwort_wiederholung': neu}).status_code == 302
    assert login(app, 'zweite', PW)[1].status_code == 401
    assert login(app, 'zweite', neu)[1].status_code == 302
    post(client, f'/benutzer/{uid}/aktiv', {'aktiv': '0'}, '/benutzer')
    post(client, f'/benutzer/{uid}/aktiv', {'aktiv': '1'}, '/benutzer')
    assert rows(app, 'SELECT aktiv FROM benutzer WHERE id = ?', uid) == [(1,)]


def test_reset_clears_lockout(client, app):
    add_user(client, 'zweite')
    for _ in range(5):
        login(app, 'zweite', 'falsch-falsch-1')
    neu = 'Neues-Passwort-4711'
    post(client, f'/benutzer/{user_id(app, "zweite")}/passwort', {'passwort': neu, 'passwort_wiederholung': neu})
    assert login(app, 'zweite', neu)[1].status_code == 302


def test_last_active_admin_stays(client, app):
    aid = user_id(app, 'admin')
    post(client, f'/benutzer/{aid}/aktiv', {'aktiv': '0'}, '/benutzer')
    post(client, f'/benutzer/{aid}/admin', {'ist_admin': '0'}, '/benutzer')
    assert rows(app, 'SELECT ist_admin, aktiv FROM benutzer') == [(1, 1)]
    # Ein inaktiver zweiter Admin zählt nicht
    add_user(client, 'zweite', admin=True)
    zid = user_id(app, 'zweite')
    post(client, f'/benutzer/{zid}/aktiv', {'aktiv': '0'}, '/benutzer')
    post(client, f'/benutzer/{aid}/admin', {'ist_admin': '0'}, '/benutzer')
    post(client, f'/benutzer/{aid}/aktiv', {'aktiv': '0'}, '/benutzer')
    assert rows(app, 'SELECT ist_admin, aktiv FROM benutzer WHERE id = ?', aid) == [(1, 1)]
    # Mit einem weiteren aktiven Admin ist es erlaubt
    post(client, f'/benutzer/{zid}/aktiv', {'aktiv': '1'}, '/benutzer')
    post(client, f'/benutzer/{aid}/admin', {'ist_admin': '0'}, '/benutzer')
    assert rows(app, 'SELECT ist_admin FROM benutzer WHERE id = ?', aid) == [(0,)]


@pytest.mark.parametrize('pw, wdh, name', [
    ('kurz', 'kurz', 'x1'), ('123456789', '123456789', 'x2'),
    (PW, PW + 'x', 'x3'), (PW, PW, 'admin'), (PW, PW, 'ADMIN'), (PW, PW, '  ')])
def test_new_user_validation(client, app, pw, wdh, name):
    r = post(client, '/benutzer/neu', {'benutzername': name, 'passwort': pw, 'passwort_wiederholung': wdh})
    assert r.status_code == 400 and 'id="fehler"' in r.get_data(as_text=True)
    assert count_users(app) == 1
    assert pw not in r.get_data(as_text=True)


def test_ten_char_password_accepted(client, app):
    assert add_user(client, 'kurz10', pw='0123456789').status_code == 302


def test_only_hash_stored(client, app):
    add_user(client, 'zweite')
    for name, pw in (('admin', ADMIN_PW), ('zweite', PW)):
        h = rows(app, 'SELECT passwort_hash FROM benutzer WHERE benutzername = ?', name)[0][0]
        assert pw not in h and check_password_hash(h, pw)
    with open(app.config['DATABASE'], 'rb') as f:
        raw = f.read()
    assert ADMIN_PW.encode() not in raw and PW.encode() not in raw


def test_change_own_password(client, app):
    neu = 'Brandneues-Passwort-9'
    r = post(client, '/konto/passwort', {'altes_passwort': 'falsch', 'passwort': neu, 'passwort_wiederholung': neu})
    assert r.status_code == 400
    r = post(client, '/konto/passwort', {'altes_passwort': ADMIN_PW, 'passwort': 'kurz', 'passwort_wiederholung': 'kurz'})
    assert r.status_code == 400
    r = post(client, '/konto/passwort', {'altes_passwort': ADMIN_PW, 'passwort': neu, 'passwort_wiederholung': 'anders'})
    assert r.status_code == 400
    r = post(client, '/konto/passwort', {'altes_passwort': ADMIN_PW, 'passwort': neu, 'passwort_wiederholung': neu})
    assert r.status_code == 302
    assert client.get('/').status_code == 200  # eigene Sitzung bleibt gültig
    assert login(app, 'admin', ADMIN_PW)[1].status_code == 401
    assert login(app, 'admin', neu)[1].status_code == 302


def test_old_sessions_end_after_password_change(client, app):
    add_user(client, 'zweite')
    c, _ = login(app, 'zweite', PW)
    neu = 'Neues-Passwort-4711'
    post(client, f'/benutzer/{user_id(app, "zweite")}/passwort', {'passwort': neu, 'passwort_wiederholung': neu})
    assert c.get('/').status_code == 302


def test_logout_post_only(client):
    assert client.get('/abmelden').status_code == 405
    r = post(client, '/abmelden', {}, '/')
    assert r.status_code == 302 and r.headers['Location'].endswith('/anmelden')
    assert client.get('/').status_code == 302


def test_header_elements(client):
    html = client.get('/').get_data(as_text=True)
    assert re.search(r'id="angemeldet">admin<', html)
    assert 'Passwort ändern' in html and 'id="abmelden"' in html


def test_csrf_on_new_post_routes(client, app):
    add_user(client, 'zweite')
    uid = user_id(app, 'zweite')
    for path in ('/benutzer/neu', f'/benutzer/{uid}/passwort', f'/benutzer/{uid}/aktiv', f'/benutzer/{uid}/admin',
                 '/konto/passwort', '/abmelden'):
        assert client.post(path, data={}).status_code == 400, path
    anon = app.test_client()
    assert anon.post('/anmelden', data={'benutzername': 'admin', 'passwort': ADMIN_PW}).status_code == 400
    assert count_users(app) == 2


def test_csrf_on_setup(app):
    c = app.test_client()
    assert c.post('/einrichtung', data={'benutzername': 'a', 'passwort': PW, 'passwort_wiederholung': PW}).status_code == 400
    assert rows(app, 'SELECT COUNT(*) FROM benutzer') == [(0,)]
