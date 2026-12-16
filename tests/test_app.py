import re
import sqlite3

import pytest

from app import create_app
from tests.conftest import ADMIN_PW  # noqa: F401
from app.formatting import format_area, format_eur, format_number, parse_cents, parse_decimal


def count(app, table):
    with sqlite3.connect(app.config['DATABASE']) as db:
        return db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]


def token(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def post(client, path, data, form_path=None):
    data = dict(data, csrf_token=token(client, form_path or path))
    return client.post(path, data=data)


def make_immobilie(client, **extra):
    data = {'bezeichnung': 'Haus A', 'strasse': 'Weg 1', 'plz': '10115', 'ort': 'Berlin', **extra}
    r = post(client, '/immobilien/neu', data)
    assert r.status_code == 302
    return int(r.headers['Location'].rsplit('/', 1)[1])


def make_einheit(client, iid, **extra):
    data = {'einheit_bezeichnung': 'WE 1', 'wohnflaeche': '72,5', **extra}
    r = post(client, f'/immobilien/{iid}/einheiten/neu', data)
    assert r.status_code == 302
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute('SELECT MAX(id) FROM wohneinheit').fetchone()[0]


VERTRAG = {'vorname': 'Erika', 'nachname': 'Mustermann', 'beginn': '2026-01-01', 'kaltmiete': '650',
           'nk_vorauszahlung': '180', 'personen': '2'}


def test_startseite_and_sqlite(tmp_path):
    database = tmp_path / 'test.db'
    cfg = {'TESTING': True, 'SECRET_KEY': 'test-only', 'DATABASE': str(database)}
    assert create_app(cfg).test_client().get('/').status_code == 302  # ohne Konto -> Ersteinrichtung
    assert database.is_file()
    assert create_app(cfg).test_client().get('/einrichtung').status_code == 200  # Schema idempotent


def test_formatierung():
    assert format_eur(65000) == '650,00 €'
    assert format_eur(123456789) == '1.234.567,89 €'
    assert format_area(72.5) == '72,5 m²'
    assert format_area(58.0) == '58 m²'
    assert format_number(1000) == '1.000'
    assert parse_cents('520,50') == 52050 and parse_cents('520.50') == 52050
    assert parse_cents('0,1') == 10
    assert parse_decimal('abc') is None and parse_decimal('') is None and parse_decimal('nan') is None


def test_volle_anlage_und_anzeige(client, app):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='480')
    detail = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert 'id="immobilie-titel"' in detail and 'Haus A' in detail
    assert 'Gesamt-MEA: 100 %' in detail and '480,00 m²' in detail
    eid = make_einheit(client, iid, mea='25', lage='EG links')
    detail = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert '72,5 m²' in detail and 'Leerstand' in detail and '25,00 %' in detail
    assert 'class="neuer-vertrag"' in detail
    r = post(client, f'/einheiten/{eid}/vertraege/neu', {**VERTRAG, 'email': 'e@example.org'})
    assert r.status_code == 302
    vertrag = client.get(r.headers['Location']).get_data(as_text=True)
    for text in ('Mustermann', '650,00 €', '180,00 €', '01.01.2026', 'unbefristet', 'e@example.org'):
        assert text in vertrag
    assert 'id="zur-immobilie"' in vertrag
    mieter = client.get('/mieter').get_data(as_text=True)
    assert 'Mustermann' in mieter and 'WE 1' in mieter
    assert 'Mustermann' in client.get(f'/immobilien/{iid}').get_data(as_text=True)
    assert 'Leerstand' not in client.get(f'/immobilien/{iid}').get_data(as_text=True)


def test_cent_speicherung(client, app):
    eid = make_einheit(client, make_immobilie(client))
    post(client, f'/einheiten/{eid}/vertraege/neu', {**VERTRAG, 'kaltmiete': '520,50', 'nk_vorauszahlung': '140.5'})
    with sqlite3.connect(app.config['DATABASE']) as db:
        assert db.execute('SELECT kaltmiete_cent, nk_vorauszahlung_cent FROM mietvertrag').fetchone() == (52050, 14050)


def test_immobilie_ohne_weg_speichert_gesamt_mea(client, app):
    iid = make_immobilie(client, gesamt_mea='500')
    with sqlite3.connect(app.config['DATABASE']) as db:
        assert db.execute('SELECT ist_weg, gesamt_mea FROM immobilie WHERE id=?', (iid,)).fetchone() == (0, 500.0)


@pytest.mark.parametrize('felder', [{'bezeichnung': ''}, {'strasse': ' '}, {'plz': ''}, {'ort': ''},
                                    {'weg': '1'}, {'weg': '1', 'gesamt_wohnflaeche': 'x'},
                                    {'weg': '1', 'gesamt_wohnflaeche': '0'}])
def test_immobilie_ungueltig(client, app, felder):
    data = {'bezeichnung': 'Haus A', 'strasse': 'Weg 1', 'plz': '10115', 'ort': 'Berlin', **felder}
    r = post(client, '/immobilien/neu', data)
    assert r.status_code == 400
    assert 'id="fehler"' in r.get_data(as_text=True)
    assert count(app, 'immobilie') == 0


@pytest.mark.parametrize('felder,text', [
    ({'einheit_bezeichnung': ''}, 'Bezeichnung'),
    ({'wohnflaeche': ''}, 'Pflichtfeld'),
    ({'wohnflaeche': '0'}, 'größer als 0'),
    ({'wohnflaeche': '-5'}, 'größer als 0'),
    ({'wohnflaeche': 'abc'}, 'Zahl'),
    ({'mea': '-1'}, 'zwischen 0 und 100 %')])
def test_einheit_ungueltig(client, app, felder, text):
    iid = make_immobilie(client)
    data = {'einheit_bezeichnung': 'WE 1', 'wohnflaeche': '50', 'lage': 'Keller', **felder}
    r = post(client, f'/immobilien/{iid}/einheiten/neu', data)
    body = r.get_data(as_text=True)
    assert r.status_code == 400 and text in body and 'id="fehler"' in body
    assert 'value="Keller"' in body  # Eingaben bleiben erhalten
    assert count(app, 'wohneinheit') == 0


@pytest.mark.parametrize('felder,text', [
    ({'vorname': ''}, 'Vorname'), ({'nachname': ''}, 'Nachname'), ({'beginn': ''}, 'Beginn'),
    ({'kaltmiete': ''}, 'Kaltmiete'), ({'nk_vorauszahlung': ''}, 'Nebenkostenvorauszahlung'),
    ({'personen': ''}, 'Personenzahl'), ({'personen': '0'}, 'mindestens 1'),
    ({'kaltmiete': '-1'}, 'mindestens 0'), ({'kaltmiete': 'abc'}, 'Kaltmiete'),
    ({'ende': '2025-12-31'}, 'nicht vor dem Beginn')])
def test_vertrag_ungueltig(client, app, felder, text):
    eid = make_einheit(client, make_immobilie(client))
    r = post(client, f'/einheiten/{eid}/vertraege/neu', {**VERTRAG, **felder})
    body = r.get_data(as_text=True)
    assert r.status_code == 400 and text in body and 'id="fehler"' in body
    assert 'value="Mustermann"' in body or felder.get('nachname') == ''
    assert count(app, 'mietvertrag') == 0 and count(app, 'mieter') == 0


def test_ueberschneidung(client, app):
    eid = make_einheit(client, make_immobilie(client))
    url = f'/einheiten/{eid}/vertraege/neu'
    assert post(client, url, {**VERTRAG, 'beginn': '2026-01-01', 'ende': '2026-06-30'}).status_code == 302
    for beginn, ende in (('2026-06-30', ''), ('2025-12-01', '2026-01-01'), ('2026-02-01', '2026-03-01'),
                         ('2025-01-01', '')):
        r = post(client, url, {**VERTRAG, 'nachname': 'Konflikt', 'beginn': beginn, 'ende': ende})
        assert r.status_code == 400 and 'überschneidet' in r.get_data(as_text=True), (beginn, ende)
    assert count(app, 'mietvertrag') == 1 and count(app, 'mieter') == 1
    # angrenzend ist erlaubt; andere Einheit ist unabhängig
    assert post(client, url, {**VERTRAG, 'nachname': 'Neu', 'beginn': '2026-07-01'}).status_code == 302
    assert post(client, url, {**VERTRAG, 'beginn': '2027-01-01'}).status_code == 400  # offenes Ende kollidiert
    eid2 = make_einheit(client, 1, einheit_bezeichnung='WE 2')
    assert post(client, f'/einheiten/{eid2}/vertraege/neu', VERTRAG).status_code == 302


def test_weg_mea_hinweis(client):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    make_einheit(client, iid, mea='60')
    assert 'Summe der erfassten MEA' not in client.get(f'/immobilien/{iid}').get_data(as_text=True)
    make_einheit(client, iid, mea='60')
    assert 'id="mea-hinweis"' in client.get(f'/immobilien/{iid}').get_data(as_text=True)


@pytest.mark.parametrize('path', ['/immobilien/neu', '/immobilien/1/einheiten/neu', '/einheiten/1/vertraege/neu'])
def test_csrf_ohne_token(client, app, path):
    iid = make_immobilie(client)
    make_einheit(client, iid)
    before = [count(app, t) for t in ('immobilie', 'wohneinheit', 'mieter', 'mietvertrag')]
    data = {**VERTRAG, 'bezeichnung': 'X', 'strasse': 'X', 'plz': '1', 'ort': 'X',
            'einheit_bezeichnung': 'X', 'wohnflaeche': '10'}
    assert client.post(path, data=data).status_code == 400
    assert [count(app, t) for t in ('immobilie', 'wohneinheit', 'mieter', 'mietvertrag')] == before


def test_unbekannte_ids(client):
    for path in ('/immobilien/9', '/vertraege/9', '/immobilien/9/einheiten/neu', '/einheiten/9/vertraege/neu'):
        assert client.get(path).status_code == 404


def test_mobile_meta_und_navigation(client):
    html = client.get('/').get_data(as_text=True)
    assert 'name="viewport"' in html and 'id="hauptnavigation"' in html and 'id="neue-immobilie"' in html


def test_schrift_lokal_eingebunden_und_ausgeliefert(client):
    import re
    css = client.get('/static/style.css').get_data(as_text=True)
    m = re.search(r'body\{[^}]*font-family:"([^"]+)"', css)
    assert m
    assert re.search(r'@font-face\{font-family:"%s"[^}]*font-weight:400' % m.group(1), css)
    assert re.search(r'@font-face\{font-family:"%s"[^}]*font-weight:700' % m.group(1), css)
    assert 'http' not in ''.join(re.findall(r'url\([^)]*\)', css))
    for name in ('DejaVuSans.woff2', 'DejaVuSans-Bold.woff2', 'LICENSE-DejaVu.txt'):
        r = client.get('/static/fonts/' + name)
        assert r.status_code == 200 and len(r.data) > 1000
