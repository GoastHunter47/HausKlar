import sqlite3

from app import create_app
from app.abrechnung import berechne
from tests.test_abrechnung import ARTEN, beleg, einheit, vertrag
from tests.test_app import make_einheit, make_immobilie, post
from tests.test_belege import neu
from tests.test_vermieter import pdf_text


def rechne(es, schluessel=None, **gesamt):
    return berechne(2025, es, [vertrag(1, 1, beginn='2025-07-01')], [beleg(100000)], schluessel or {}, ARTEN,
                    gesamtwerte=gesamt or None)


def position(r):
    return r['vertraege'][0]['positionen'][0]


def spalten(app):
    with sqlite3.connect(app.config['DATABASE']) as db:
        return {r[1]: r[2] for r in db.execute('PRAGMA table_info(immobilie)')}


def test_migration_additiv(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.executescript("""
            CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL,
                plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL);
            INSERT INTO immobilie VALUES (1, 'Altbau', 'Weg 1', '01234', 'Musterstadt', 0, NULL);
            INSERT INTO immobilie VALUES (2, 'Alt-WEG', 'Weg 2', '01234', 'Musterstadt', 1, 100);
        """)
    for _ in range(2):
        app = create_app({'TESTING': True, 'DATABASE': str(pfad), 'SECRET_KEY': 'x', 'WTF_CSRF_ENABLED': False,
                          'BELEG_DATEIEN': str(tmp_path / 'b'), 'ICON_DATEIEN': str(tmp_path / 'i')})
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT id, bezeichnung, ist_weg, gesamt_mea, gesamt_wohneinheiten FROM immobilie '
                          'ORDER BY id').fetchall() == [(1, 'Altbau', 0, None, None), (2, 'Alt-WEG', 1, 100, None)]
        assert {r[1] for r in db.execute('PRAGMA table_info(immobilie)')} >= {
            'gesamt_mea', 'gesamt_wohnflaeche', 'gesamt_wohneinheiten'}


def test_formular_speichert_gesamtwerte_mit_komma(client, app):
    iid = make_immobilie(client, gesamt_mea='1.000,5', gesamt_wohnflaeche='200,25', gesamt_wohneinheiten='4')
    with sqlite3.connect(app.config['DATABASE']) as db:
        assert db.execute('SELECT gesamt_mea, gesamt_wohnflaeche, gesamt_wohneinheiten FROM immobilie').fetchall() \
            == [(1000.5, 200.25, 4)]
    html = client.get(f'/immobilien/{iid}/bearbeiten').get_data(as_text=True)
    for text in ('id="gesamt_mea"', 'id="gesamt_wohnflaeche"', 'id="gesamt_wohneinheiten"',
                 'Gesamt-MEA des Hauses', 'Gesamtwohnfläche des Hauses (m²)', 'Wohneinheiten im Haus',
                 'value="200,25"', 'value="4"'):
        assert text in html


def test_formular_leer_und_ungueltig(client, app):
    make_immobilie(client)
    with sqlite3.connect(app.config['DATABASE']) as db:
        assert db.execute('SELECT gesamt_mea, gesamt_wohnflaeche, gesamt_wohneinheiten FROM immobilie').fetchall() \
            == [(None, None, None)]
    r = post(client, '/immobilien/neu', {'bezeichnung': 'X', 'strasse': 'Y', 'plz': '1', 'ort': 'Z',
                                         'gesamt_wohneinheiten': '2,5'})
    assert r.status_code == 400


def test_weg_leere_gesamt_mea_ist_100(client, app):
    make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    with sqlite3.connect(app.config['DATABASE']) as db:
        assert db.execute('SELECT gesamt_mea FROM immobilie').fetchall() == [(100,)]


def test_berechnung_mit_gesamtwohnflaeche():
    r = rechne([einheit(1, 60)], wohnflaeche=200)
    p = position(r)
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit'], p['betrag_cent']) == ('200,00', '60,00', 'm²', 15123)


def test_berechnung_weg_mea_100():
    es = [einheit(1, 60, mea=30)]
    p = position(rechne(es, {'grundsteuer': 'mea'}, mea=100))
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit'], p['betrag_cent']) == ('100', '30', '%', 15123)


def test_berechnung_mit_gesamt_wohneinheiten():
    p = position(rechne([einheit(1, 60)], {'grundsteuer': 'einheiten'}, einheiten=4))
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit'], p['betrag_cent']) == ('4', '1', 'Einheiten', 12603)


def test_fallback_ohne_gesamtwert():
    es = [einheit(1, 60, mea=30), einheit(2, 40, mea=70)]
    p = position(rechne(es))
    assert (p['gesamtwert'], p['betrag_cent']) == ('100,00', 30247)
    assert position(rechne(es, wohnflaeche=None))['betrag_cent'] == p['betrag_cent']
    assert position(rechne(es, {'grundsteuer': 'einheiten'}))['gesamtwert'] == '2'


def aufbau(client):
    iid = make_immobilie(client, gesamt_wohnflaeche='200', gesamt_wohneinheiten='4')
    e1 = make_einheit(client, iid, einheit_bezeichnung='Wohnung A', wohnflaeche='60')
    r = post(client, f'/einheiten/{e1}/vertraege/neu',
             {'vorname': 'Max', 'nachname': 'Musterfrau', 'beginn': '2025-07-01', 'kaltmiete': '500,00',
              'nk_vorauszahlung': '50,00', 'personen': '1'})
    vid = int(r.headers['Location'].rsplit('/', 1)[1])
    neu(client, iid, abrechnungsjahr='2025', datum='2025-03-01', betrag='1000,00')
    return iid, vid


def test_seite_pdf_und_vorschlag_nutzen_gesamtwert(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').get_data(as_text=True)
    assert 'id="summe-kosten-mieter">151,23 €' in html and '200,00' in html and 'HausKlar 1.23.5' in html
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025')
    assert pdf.status_code == 200 and '151,23' in pdf_text(pdf.data)


def test_rechtspruefung_gelb_bei_zu_kleinem_gesamtwert(client):
    iid, _vid = aufbau(client)
    seite = client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025').get_data(as_text=True)
    assert 'Gesamtwert kleiner als Wert des Mieters' not in seite
    post(client, f'/immobilien/{iid}/bearbeiten', {'bezeichnung': 'Haus A', 'strasse': 'Weg 1', 'plz': '10115',
                                                   'ort': 'Berlin', 'gesamt_wohnflaeche': '50'})
    seite = client.get(f'/immobilien/{iid}/abrechnung/pruefung?jahr=2025').get_data(as_text=True)
    assert 'Gesamtwert kleiner als Wert des Mieters' in seite
