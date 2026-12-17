import re
import sqlite3
from datetime import date

from app import create_app
from app.db import init_schema
from app.neue_vorauszahlung import gueltig_ab, satz
from tests.test_app import make_einheit, make_immobilie, post
from tests.test_belege import neu
from tests.test_vermieter import pdf_text, speichern as vermieter_speichern

SATZ = 'Ihre neue monatliche Vorauszahlung beträgt ab dem 01.01.2027: '


def aufbau(client):
    iid = make_immobilie(client, bezeichnung='Musterhaus Lindenweg')
    e1 = make_einheit(client, iid, einheit_bezeichnung='Wohnung A', wohnflaeche='60')
    make_einheit(client, iid, einheit_bezeichnung='Wohnung B', wohnflaeche='40')
    r = post(client, f'/einheiten/{e1}/vertraege/neu',
             {'vorname': 'Erika', 'nachname': 'Mustermann', 'beginn': '2025-01-01', 'kaltmiete': '500,00',
              'nk_vorauszahlung': '50,00', 'personen': '1'})
    vid = int(r.headers['Location'].rsplit('/', 1)[1])
    neu(client, iid, abrechnungsjahr='2025', datum='2025-03-01', betrag='1000,50')
    vermieter_speichern(client)
    return iid, vid


def seite(client, iid):
    return client.get(f'/immobilien/{iid}/abrechnung?jahr=2025').get_data(as_text=True)


def speichern(client, iid, **daten):
    daten = {'jahr': '2025', **daten}
    return post(client, f'/immobilien/{iid}/abrechnung/neue-vorauszahlung', daten,
                form_path=f'/immobilien/{iid}/abrechnung?jahr=2025')


def einzel(client, vid):
    return client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').get_data(as_text=True)


def test_vorschlag_kosten_durch_12_aufgerundet(client):
    iid, vid = aufbau(client)
    html = seite(client, iid)
    assert 'id="neue-vorauszahlung"' in html and 'Neue Vorauszahlung ausweisen' in html
    # 600,30 € Kostenanteil / 12 = 50,025 -> 51 €
    assert f'id="betrag-{vid}" name="betrag-{vid}" value="51,00"' in html


def test_datum_01_01_folgejahr_der_ausstellung():
    assert gueltig_ab(date(2026, 12, 4)) == '2027-01-01'
    assert gueltig_ab(date(2027, 1, 1)) == '2028-01-01'
    assert satz(date(2026, 12, 4), 123456) == SATZ + '1.234,56 EUR.'


def test_speichern_und_laden_geaenderter_betrag(client):
    iid, vid = aufbau(client)
    r = speichern(client, iid, neue_vorauszahlung='1', **{f'betrag-{vid}': '75,50'})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/immobilien/{iid}/abrechnung?jahr=2025')
    html = seite(client, iid)
    assert re.search(r'id="neue-vorauszahlung" name="neue_vorauszahlung" value="1" checked', html)
    assert f'id="betrag-{vid}" name="betrag-{vid}" value="75,50"' in html
    assert SATZ + '75,50 EUR.' in einzel(client, vid)


def test_satz_nur_bei_aktiver_option_in_ansicht_und_pdf(client):
    iid, vid = aufbau(client)
    pdf_url = f'/vertraege/{vid}/abrechnung.pdf?jahr=2025'
    assert 'Ihre neue monatliche' not in einzel(client, vid)
    assert 'Ihre neue monatliche' not in pdf_text(client.get(pdf_url).data)
    speichern(client, iid, neue_vorauszahlung='1')
    assert SATZ + '51,00 EUR.' in einzel(client, vid)
    assert SATZ + '51,00 EUR.' in pdf_text(client.get(pdf_url).data)
    speichern(client, iid, **{f'betrag-{vid}': '60,00'})
    assert 'Ihre neue monatliche' not in einzel(client, vid)
    assert 'Ihre neue monatliche' not in pdf_text(client.get(pdf_url).data)
    html = seite(client, iid)
    assert 'checked' not in re.search(r'<input type="checkbox" id="neue-vorauszahlung"[^>]*>', html).group(0)
    assert f'name="betrag-{vid}" value="60,00"' in html


def test_datum_folgt_injiziertem_heute(client):
    iid, vid = aufbau(client)
    speichern(client, iid, neue_vorauszahlung='1')
    client.application.config['HEUTE'] = '2027-02-01'
    assert 'ab dem 01.01.2028: 51,00 EUR.' in einzel(client, vid)


def test_ungueltiger_betrag_aendert_nichts(client):
    iid, vid = aufbau(client)
    r = speichern(client, iid, neue_vorauszahlung='1', **{f'betrag-{vid}': 'abc'})
    assert r.status_code == 302
    assert 'Neue Vorauszahlung ausweisen' in seite(client, iid)
    assert 'Ihre neue monatliche' not in einzel(client, vid)


def test_seite_ohne_mieter_und_speichern(client):
    iid = make_immobilie(client, bezeichnung='Musterhaus Lindenweg')
    html = client.get(f'/immobilien/{iid}/abrechnung').get_data(as_text=True)
    assert 'id="neue-vorauszahlung"' in html and 'id="neue-vorauszahlung-speichern"' in html
    assert 'Keine Mietverträge' in html
    r = post(client, f'/immobilien/{iid}/abrechnung/neue-vorauszahlung',
             {'jahr': '2025', 'neue_vorauszahlung': '1'}, form_path=f'/immobilien/{iid}/abrechnung')
    assert r.status_code == 302
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert re.search(r'id="neue-vorauszahlung" name="neue_vorauszahlung" value="1" checked', html)


def test_speichern_ohne_csrf_abgelehnt(client):
    iid, _ = aufbau(client)
    r = client.post(f'/immobilien/{iid}/abrechnung/neue-vorauszahlung', data={'jahr': '2025'})
    assert r.status_code == 400


def test_migration_erhaelt_bestehende_daten(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.executescript("CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL,"
                         " plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL);"
                         "INSERT INTO immobilie(bezeichnung, strasse, plz, ort) VALUES ('Musterhaus', 'Lindenweg 5', '01234', 'Musterstadt');")
    init_schema(str(pfad))
    init_schema(str(pfad))
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT bezeichnung, ort FROM immobilie').fetchall() == [('Musterhaus', 'Musterstadt')]
        tabellen = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {'nk_neue_vorauszahlung_option', 'nk_neue_vorauszahlung_betrag'} <= tabellen
