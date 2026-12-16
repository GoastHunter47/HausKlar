import re
import sqlite3
from pathlib import Path

import app as app_paket
from tests.test_app import post
from tests.test_zaehler import ablesung, setup

CSS = (Path(app_paket.__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')


def regel(selektor):
    return ''.join(re.findall(r'(?m)^' + re.escape(selektor) + r'\{([^}]*)\}', CSS))


def zaehler_anlegen(client, eid):
    post(client, f'/einheiten/{eid}/zaehler', {'zaehler_art': 'kaltwasser', 'zaehler_nummer': 'K-1'})
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute('SELECT MAX(id) FROM zaehler').fetchone()[0]


def test_bearbeiten_speichert_standort_und_pruefziffer_ablesungen_unveraendert(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    ablesung(client, zid, '2026-01-01', '10,5')
    pfad = client.application.config['DATABASE']
    with sqlite3.connect(pfad) as db:
        vorher = db.execute('SELECT * FROM zaehlerstand').fetchall()
    html = client.get(f'/zaehler/{zid}/bearbeiten').get_data(as_text=True)
    for text in ('id="zaehler_art"', 'id="zaehler_einheit"', 'id="zaehler_nummer"', 'id="zaehler_standort"',
                 'id="zaehler_pruefziffer"'):
        assert text in html
    r = post(client, f'/zaehler/{zid}/bearbeiten', {
        'zaehler_art': 'kaltwasser', 'zaehler_nummer': 'K-2', 'zaehler_standort': 'Keller', 'zaehler_pruefziffer': '77'})
    assert r.status_code == 302
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT art, nummer, standort, pruefziffer FROM zaehler').fetchall() == [
            ('kaltwasser', 'K-2', 'Keller', '77')]
        assert db.execute('SELECT * FROM zaehlerstand').fetchall() == vorher
    assert 'value="Keller"' in client.get(f'/zaehler/{zid}/bearbeiten').get_data(as_text=True)


def test_bearbeiten_ungueltig_aendert_nichts(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    assert post(client, f'/zaehler/{zid}/bearbeiten', {'zaehler_art': 'kaltwasser', 'zaehler_nummer': ''}).status_code == 400
    assert post(client, f'/zaehler/{zid}/bearbeiten', {'zaehler_art': 'hkv', 'zaehler_nummer': 'x',
                                                       'zaehler_einheit': 'm3'}).status_code == 400
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        assert db.execute('SELECT art, nummer FROM zaehler').fetchall() == [('kaltwasser', 'K-1')]


def test_liste_hat_bearbeiten_link_und_breite_klasse(client):
    _, eid = setup(client)
    zid = zaehler_anlegen(client, eid)
    html = client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    assert f'class="zaehler-bearbeiten" href="/zaehler/{zid}/bearbeiten">Bearbeiten</a>' in html
    assert 'class="table-wrap abrechnung-breit"' in html and 'id="zaehler-liste" class="abrechnung-breit"' in html
    assert 'main:has(#zaehler-liste){max-width:80rem}' in CSS
    assert 'overflow-x:auto' in regel('.table-wrap.abrechnung-breit')


def test_fusszeile_fixiert_mit_inhaltsabstand():
    r = regel('#fusszeile')
    assert 'position:fixed' in r and 'bottom:0' in r and 'width:100%' in r and 'background:var(--flaeche)' in r
    assert re.search(r'(?m)^body\{padding-bottom:calc\(var\(--fussleiste-hoehe\)', CSS)
