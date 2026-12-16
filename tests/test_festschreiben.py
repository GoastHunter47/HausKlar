import json
import sqlite3

from app import create_app
from tests.test_abrechnung import aufbau
from tests.test_app import make_immobilie, post, token
from tests.test_belege import neu, sql


def festschreiben(client, iid, jahr='2026'):
    return post(client, f'/immobilien/{iid}/abrechnung/festschreiben', {'jahr': jahr},
                form_path=f'/immobilien/{iid}/abrechnung?jahr={jahr}')


def seite(client, pfad):
    return client.get(pfad).get_data(as_text=True)


def test_schema_idempotent_bestehende_db(tmp_path):
    pfad = tmp_path / 'alt.db'
    app = create_app({'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad), 'BELEG_DATEIEN': str(tmp_path / 'b')})
    with sqlite3.connect(pfad) as db:
        db.execute("INSERT INTO immobilie(bezeichnung, strasse, plz, ort) VALUES ('A','B','1','C')")
    create_app({'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad), 'BELEG_DATEIEN': str(tmp_path / 'b')})
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT COUNT(*) FROM immobilie').fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM nk_abrechnung').fetchone()[0] == 0
    assert app


def test_festschreiben_fassungen_und_abweichung(client):
    iid = aufbau(client)
    url = f'/immobilien/{iid}/abrechnung?jahr=2026'
    html = seite(client, url)
    assert 'Vorläufig (aus aktuellen Daten berechnet)' in html and 'Abrechnung festschreiben' in html
    assert 'abweichung-hinweis' not in html
    r = festschreiben(client, iid)
    assert r.status_code == 302 and r.headers['Location'].endswith(url)
    html = seite(client, url)
    assert 'Abrechnung festgeschrieben (Fassung 1).' in html
    assert 'Fassung 1)' in html and 'Festgeschrieben am' in html and 'Neu festschreiben' in html
    assert 'abweichung-hinweis' not in html and 'Guthaben 600,00 €' in html
    # Änderung von Beleg und Schlüssel: Fassung 1 bleibt, Hinweis erscheint
    neu(client, iid, betrag='500,00')
    gespeichert = sql(client.application, 'SELECT daten FROM nk_abrechnung')[0][0]
    html = seite(client, url)
    assert 'Die aktuellen Daten weichen von der festgeschriebenen Fassung ab.' in html
    assert 'Guthaben 600,00 €' in html and 'Guthaben 300,00 €' not in html
    post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': 'einheiten'})
    assert sql(client.application, 'SELECT daten FROM nk_abrechnung')[0][0] == gespeichert
    assert festschreiben(client, iid).status_code == 302
    html = seite(client, url)
    assert 'Fassung 2)' in html and 'abweichung-hinweis' not in html
    assert sql(client.application, 'SELECT fassung FROM nk_abrechnung ORDER BY fassung') == [(1,), (2,)]
    assert json.loads(gespeichert)['gesamt_cent'] == 150000 - 50000


def test_einzelabrechnung_fassung_und_live(client):
    iid = aufbau(client)
    vid = sql(client.application, 'SELECT id FROM mietvertrag')[0][0]
    pfad = f'/vertraege/{vid}/abrechnung?jahr=2026'
    html = seite(client, pfad)
    assert 'Vorläufig' in html and 'pdf-herunterladen' in html
    festschreiben(client, iid)
    neu(client, iid, betrag='500,00')
    html = seite(client, pfad)
    assert 'Fassung 1)' in html and 'Guthaben: 600,00 €' in html and 'abweichung-hinweis' in html
    # neuer Vertrag, nicht in Fassung 1 enthalten: Live-Berechnung
    e2 = sql(client.application, 'SELECT id FROM wohneinheit ORDER BY id')[1][0]
    post(client, f'/einheiten/{e2}/vertraege/neu',
         {'vorname': 'Max', 'nachname': 'Neu', 'beginn': '2026-01-01', 'kaltmiete': '500',
          'nk_vorauszahlung': '100', 'personen': '1'})
    vid2 = sql(client.application, 'SELECT id FROM mietvertrag ORDER BY id')[1][0]
    html = seite(client, f'/vertraege/{vid2}/abrechnung?jahr=2026')
    assert 'Vorläufig' in html and 'Fassung' not in html.split('id="abrechnung-status"')[1].split('</div>')[0]


def test_festschreiben_fehlerfaelle(client):
    iid = make_immobilie(client)
    assert festschreiben(client, iid).status_code == 400
    iid2 = aufbau(client)
    assert festschreiben(client, iid2, 'abc').status_code == 400
    assert festschreiben(client, iid2, '2025').status_code == 400  # keine Kosten/Verträge
    assert client.get(f'/immobilien/{iid2}/abrechnung/festschreiben').status_code == 405
    assert client.post('/immobilien/999/abrechnung/festschreiben', data={'jahr': '2026'}).status_code in (400, 404)
    # MEA-Rechenfehler
    iid3 = make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    from tests.test_app import make_einheit
    e = make_einheit(client, iid3)
    post(client, f'/einheiten/{e}/vertraege/neu', {'vorname': 'A', 'nachname': 'B', 'beginn': '2026-01-01',
                                                  'kaltmiete': '1', 'nk_vorauszahlung': '1', 'personen': '1'})
    neu(client, iid3, betrag='100,00')
    post(client, f'/immobilien/{iid3}/umlageschluessel', {'schluessel_grundsteuer': 'mea'})
    assert festschreiben(client, iid3).status_code == 400
    assert 'festschreiben-form' not in seite(client, f'/immobilien/{iid3}/abrechnung?jahr=2026')
    assert sql(client.application, 'SELECT COUNT(*) FROM nk_abrechnung') == [(0,)]


def test_festschreiben_archiviert_409(client):
    iid = aufbau(client)
    festschreiben(client, iid)
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute("UPDATE immobilie SET archiviert_am = '2027-01-01' WHERE id = ?", (iid,))
    assert festschreiben(client, iid).status_code == 409
    assert sql(client.application, 'SELECT COUNT(*) FROM nk_abrechnung') == [(1,)]
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'festschreiben-form' not in html and 'Fassung 1)' in html


def test_pdf(client):
    iid = aufbau(client)
    vid = sql(client.application, 'SELECT id FROM mietvertrag')[0][0]
    r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    assert r.status_code == 200 and r.data.startswith(b'%PDF-')
    assert r.headers['Content-Type'] == 'application/pdf'
    assert r.headers['Content-Disposition'] == f'attachment; filename="nebenkostenabrechnung-2026-vertrag-{vid}.pdf"'
    assert r.headers['Cache-Control'] == 'private, no-store' and r.headers['X-Content-Type-Options'] == 'nosniff'
    assert b'(Vorl\\344ufig' in r.data
    assert r.data == client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026').data
    festschreiben(client, iid)
    r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    for text in (b'Nebenkostenabrechnung 2026', b'Erika Beispiel', b'Guthaben: 600,00 \\200', b'Fassung 1',
                 b'Haus A, Weg 1, 10115 Berlin'):
        assert text in r.data, text
    assert client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').status_code == 404
    assert client.get('/vertraege/999/abrechnung.pdf').status_code == 404


def test_anmeldung_und_csrf(app, anon, client):
    iid = aufbau(client)
    vid = sql(app, 'SELECT id FROM mietvertrag')[0][0]
    assert anon.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026').status_code == 302
    r = anon.post(f'/immobilien/{iid}/abrechnung/festschreiben', data={'jahr': '2026'})
    assert r.status_code in (302, 400) and sql(app, 'SELECT COUNT(*) FROM nk_abrechnung') == [(0,)]
    assert client.post(f'/immobilien/{iid}/abrechnung/festschreiben', data={'jahr': '2026'}).status_code == 400
    assert sql(app, 'SELECT COUNT(*) FROM nk_abrechnung') == [(0,)]


def test_altfassung_ohne_fehler_art_zeigt_keinen_abweichungshinweis(client):
    iid = aufbau(client)
    festschreiben(client, iid)
    app = client.application
    daten = json.loads(sql(app, 'SELECT daten FROM nk_abrechnung')[0][0])
    daten.pop('fehler_art', None)
    with sqlite3.connect(app.config['DATABASE']) as db:
        db.execute('UPDATE nk_abrechnung SET daten = ?', (json.dumps(daten),))
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Festgeschrieben am' in html and 'abweichung-hinweis' not in html
