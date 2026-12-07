import sqlite3
from datetime import date

import pytest

from app import create_app, db as appdb
from app.mietkonto import mietkonto, soll_monate
from tests.test_app import VERTRAG, make_einheit, make_immobilie, post, token
from tests.test_archiv import archivieren

HEUTE = date(2026, 3, 15)


def z(i, datum, cent):
    return {'id': i, 'datum': datum, 'betrag_cent': cent}


def test_soll_ganze_monate_mitten_im_jahr():
    monate = soll_monate('2026-01-01', '2026-03-31', 60000, date(2026, 12, 4))
    assert [(m, s) for _, m, s in monate] == [(1, 60000), (2, 60000), (3, 60000)]


def test_soll_teilmonate():
    monate = soll_monate('2026-01-16', '2026-02-14', 62000, date(2026, 12, 4))
    assert [s for _, _, s in monate] == [32000, 14 * 62000 // 28]


def test_soll_unbefristet_bis_heute_und_zukunft():
    assert len(soll_monate('2025-11-01', None, 100, date(2026, 2, 10))) == 4
    assert soll_monate('2026-06-01', None, 100, date(2026, 2, 10)) == []


def test_verrechnung_aelteste_zuerst_teil_und_ueberzahlung():
    k = mietkonto('2026-01-01', None, 50000, 10000, [z(1, '2026-01-03', 30000)], HEUTE)
    assert [(m['getilgt'], m['offen']) for m in k['monate']] == [(30000, 30000), (0, 60000), (0, 60000)]
    assert k['saldo'] == 150000 and k['aeltester_offener_monat'] == 'Januar 2026'
    k = mietkonto('2026-01-01', None, 50000, 10000, [z(2, '2026-02-01', 70000), z(1, '2026-01-01', 100000)], HEUTE)
    assert [m['offen'] for m in k['monate']] == [0, 0, 10000] and k['rueckstand'] == 10000
    k = mietkonto('2026-01-01', None, 50000, 10000, [z(1, '2026-01-01', 200000)], HEUTE)
    assert k['guthaben'] == 20000 and k['rueckstand'] == 0 and k['aeltester_offener_monat'] is None


@pytest.fixture
def kapp(tmp_path):
    return create_app({'TESTING': True, 'SECRET_KEY': 'test-only', 'DATABASE': str(tmp_path / 'k.db'),
                       'BELEG_DATEIEN': str(tmp_path / 'b'), 'HEUTE': '2026-12-04'})


@pytest.fixture
def kclient(kapp):
    from tests.conftest import ADMIN_PW
    import re
    c = kapp.test_client()
    html = c.get('/einrichtung', follow_redirects=True).get_data(as_text=True)
    t = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    c.post('/einrichtung', data={'csrf_token': t, 'benutzername': 'admin', 'passwort': ADMIN_PW,
                                 'passwort_wiederholung': ADMIN_PW})
    return c


def vertrag(client, iid=None, eid=None, **extra):
    iid = iid or make_immobilie(client)
    eid = eid or make_einheit(client, iid)
    data = {**VERTRAG, 'beginn': '2026-01-01', 'ende': '2026-03-31', 'kaltmiete': '500,00',
            'nk_vorauszahlung': '100,00', **extra}
    r = post(client, f'/einheiten/{eid}/vertraege/neu', data)
    assert r.status_code == 302
    return int(r.headers['Location'].rsplit('/', 1)[1])


def zahle(client, vid, datum, betrag, notiz=''):
    return post(client, f'/vertraege/{vid}/zahlungen',
                {'zahlung_datum': datum, 'zahlung_betrag': betrag, 'zahlung_notiz': notiz},
                form_path=f'/vertraege/{vid}/konto')


def zahlung_id(client):
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute('SELECT MAX(id) FROM zahlung').fetchone()[0]


def test_konto_und_bearbeiten(kclient):
    vid = vertrag(kclient)
    assert 'id="mietkonto-link"' in kclient.get(f'/vertraege/{vid}').get_data(as_text=True)
    assert 'Ausgeglichen' not in kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    r = zahle(kclient, vid, '2026-01-03', '600,00', 'Jan')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/vertraege/{vid}/konto')
    html = kclient.get(r.headers['Location']).get_data(as_text=True)
    assert 'Zahlung gespeichert.' in html and 'Rückstand: 1.200,00 €' in html and 'Januar 2026' in html
    zahle(kclient, vid, '2026-02-05', '1000,00')
    html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert 'Rückstand: 200,00 €' in html and 'März 2026' in html and 'zahlung-bearbeiten' in html
    zid = zahlung_id(kclient)
    form = kclient.get(f'/zahlungen/{zid}/bearbeiten').get_data(as_text=True)
    assert 'value="1000,00"' in form and 'value="2026-02-05"' in form
    r = post(kclient, f'/zahlungen/{zid}/bearbeiten', {'zahlung_datum': '2026-02-05', 'zahlung_betrag': '1300,00',
                                                       'zahlung_notiz': ''})
    assert r.status_code == 302
    assert 'Guthaben: 100,00 €' in kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert 'Keine offenen Posten.' in kclient.get('/offene-posten').get_data(as_text=True)


@pytest.mark.parametrize('datum,betrag,notiz', [
    ('', '10', ''), ('2026-13-40', '10', ''), ('2026-01-01', '', ''), ('2026-01-01', '0', ''),
    ('2026-01-01', '-5', ''), ('2026-01-01', 'abc', ''), ('2026-01-01', '10,001', ''),
    ('2026-01-01', '10', 'x' * 201)])
def test_validierung(kclient, datum, betrag, notiz):
    vid = vertrag(kclient)
    r = zahle(kclient, vid, datum, betrag, notiz)
    assert r.status_code == 400 and 'id="zahlung-fehler"' in r.get_data(as_text=True)
    zahle(kclient, vid, '2026-01-01', '5')
    r = post(kclient, f'/zahlungen/{zahlung_id(kclient)}/bearbeiten',
             {'zahlung_datum': datum, 'zahlung_betrag': betrag, 'zahlung_notiz': notiz})
    assert r.status_code == 400 and 'id="zahlung-fehler"' in r.get_data(as_text=True)


def test_archiv_409(kclient):
    iid = make_immobilie(kclient)
    eid = make_einheit(kclient, iid)
    vid = vertrag(kclient, iid, eid)
    zahle(kclient, vid, '2026-01-01', '5')
    zid = zahlung_id(kclient)
    with sqlite3.connect(kclient.application.config['DATABASE']) as db:
        db.execute("UPDATE wohneinheit SET archiviert_am = '2026-06-01' WHERE id = ?", (eid,))
    assert zahle(kclient, vid, '2026-01-02', '5').status_code == 409
    assert post(kclient, f'/zahlungen/{zid}/bearbeiten', {'zahlung_datum': '2026-01-01', 'zahlung_betrag': '6'},
                form_path=f'/vertraege/{vid}/konto').status_code == 409
    assert kclient.get(f'/vertraege/{vid}/konto').status_code == 200
    assert kclient.get(f'/zahlungen/{zid}/bearbeiten').status_code == 200


def test_offene_posten_sortierung(kclient):
    iid = make_immobilie(kclient)
    klein = vertrag(kclient, iid, make_einheit(kclient, iid, einheit_bezeichnung='A'), kaltmiete='100', nk_vorauszahlung='0')
    gross = vertrag(kclient, iid, make_einheit(kclient, iid, einheit_bezeichnung='B'), nachname='Gross',
                    ende='', beginn='2026-11-01', kaltmiete='1000', nk_vorauszahlung='0')
    ok = vertrag(kclient, iid, make_einheit(kclient, iid, einheit_bezeichnung='C'), nachname='Fertig',
                 kaltmiete='100', nk_vorauszahlung='0')
    zahle(kclient, ok, '2026-01-01', '300')
    html = kclient.get('/offene-posten').get_data(as_text=True)
    assert 'id="offene-posten"' in html and 'Fertig' not in html
    assert html.index('Gross') < html.index('Mustermann')
    assert '2.300,00 €' in html and 'id="offene-posten-summe"' in html and 'November 2026' in html
    assert 'id="nav-offene-posten"' in html and klein and gross


def test_schema_idempotent(tmp_path):
    pfad = tmp_path / 'a.db'
    appdb.init_schema(pfad)
    appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT COUNT(*) FROM zahlung').fetchone()[0] == 0


def test_csrf(kclient):
    vid = vertrag(kclient)
    assert kclient.post(f'/vertraege/{vid}/zahlungen', data={'zahlung_datum': '2026-01-01',
                                                              'zahlung_betrag': '5'}).status_code == 400
    zahle(kclient, vid, '2026-01-01', '5')
    assert kclient.post(f'/zahlungen/{zahlung_id(kclient)}/bearbeiten',
                        data={'zahlung_datum': '2026-01-01', 'zahlung_betrag': '5'}).status_code == 400
