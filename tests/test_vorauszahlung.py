import sqlite3
from datetime import date

import pytest

from app.abrechnung import nk_betrag_im_monat, vorauszahlung_soll, vorschlag_vorauszahlung
from app.mietkonto import ist_vorauszahlung, mietkonto, soll_monate
from tests.test_app import make_einheit, make_immobilie, post, token
from tests.test_archiv import archivieren
from tests.test_belege import neu, sql
from tests.test_festschreiben import festschreiben, seite
from tests.test_mietkonto import vertrag, zahle

AEND = [('2026-03-01', 15000), ('2026-06-01', 20000)]


# --- reine Funktionen ---

def test_vorschlag_formel():
    assert vorschlag_vorauszahlung(123456, 365, 365) == 10300      # Beispiel der Anforderung
    assert vorschlag_vorauszahlung(120000, 365, 365) == 10000      # genau 100,00 -> keine Aufrundung
    assert vorschlag_vorauszahlung(120001, 365, 365) == 10100      # jeder Cent darüber rundet auf
    # Teiljahr: 600,00 € in 182 von 365 Tagen -> 1203,30 € Jahr -> 100,28 € -> 101,00 €
    assert vorschlag_vorauszahlung(60000, 365, 182) == 10100
    assert vorschlag_vorauszahlung(0, 365, 365) == 0


def test_monatsermittlung_mehrere_aenderungen():
    f = lambda j, m: nk_betrag_im_monat(10000, AEND, j, m)  # noqa: E731
    assert f(2026, 2) == 10000
    assert f(2026, 3) == 15000 and f(2026, 5) == 15000
    assert f(2026, 6) == 20000 and f(2030, 1) == 20000
    assert nk_betrag_im_monat(10000, list(reversed(AEND)), 2026, 4) == 15000
    assert nk_betrag_im_monat(10000, [], 2026, 4) == 10000


def test_soll_ohne_aenderungen_unveraendert():
    assert vorauszahlung_soll(10000, date(2026, 1, 16), date(2026, 2, 14)) == \
        vorauszahlung_soll(10000, date(2026, 1, 16), date(2026, 2, 14), ())


def test_mietkonto_soll_vor_und_nach_gueltig_ab():
    monate = soll_monate('2026-01-01', None, 10000, date(2026, 7, 10), AEND, 50000)
    assert [s for _, _, s in monate] == [60000, 60000, 65000, 65000, 65000, 70000, 70000]
    k = mietkonto('2026-01-01', None, 50000, 10000, [], date(2026, 4, 10), AEND)
    assert [m['nk_soll'] for m in k['monate']] == [10000, 10000, 15000, 15000]
    assert k['soll'] == 60000 * 2 + 65000 * 2


def test_teilmonat_mit_aenderung():
    # Änderung ab 01.03.; Vertragsende 14.03. -> halber Monat nach neuem Betrag (14/31)
    monate = soll_monate('2026-03-01', '2026-03-14', 10000, date(2026, 12, 4), AEND)
    assert monate[0][2] == round(15000 * 14 / 31)


def test_ist_mit_wechselndem_betrag():
    zahlungen = [{'id': 1, 'datum': '2026-01-01', 'betrag_cent': 60000 * 2 + 65000}]
    # Jan, Feb voll, März voll bezahlt; April offen
    ist = ist_vorauszahlung(2026, '2026-01-01', None, 50000, 10000, zahlungen, date(2026, 4, 10), AEND)
    assert ist == 10000 + 10000 + 15000
    ohne = ist_vorauszahlung(2026, '2026-01-01', None, 50000, 10000, zahlungen, date(2026, 4, 10))
    assert ohne == 30000 + 833    # 5.000 von 60.000 des Aprils getilgt


# --- Web ---

def aufbau(client, **extra):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid, wohnflaeche='60')
    vid = vertrag(client, iid, eid, beginn='2025-01-01', ende='', nk_vorauszahlung='100,00', **extra)
    neu(client, iid, betrag='1234,56', abrechnungsjahr='2025', datum='2025-03-01', kostenart='grundsteuer')
    return iid, vid


def speichern(client, vid, betrag='103,00', ab='2027-01-01', jahr='2025'):
    return post(client, f'/vertraege/{vid}/vorauszahlung',
                {'va_betrag': betrag, 'va_gueltig_ab': ab, 'grundlage_jahr': jahr},
                form_path=f'/vertraege/{vid}/vorauszahlung')


def aenderung_id(client):
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute('SELECT MAX(id) FROM nk_vorauszahlung_aenderung').fetchone()[0]


def test_schema_und_unveraenderte_berechnung(client):
    iid, vid = aufbau(client)
    assert sql(client.application, 'SELECT COUNT(*) FROM nk_vorauszahlung_aenderung')[0][0] == 0
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert 'id="summe-vorauszahlungen">1.200,00 €' in html


def test_vorschlag_und_formular_vorbelegt(client):
    iid, vid = aufbau(client)
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert 'id="vorauszahlung-vorschlag"' in html and 'Vorschlag neue monatliche Vorauszahlung: <strong class="betrag">103,00 €' in html
    assert 'id="vorauszahlung-aktuell" class="betrag">100,00 €' in html
    assert 'id="vorauszahlung-anpassen"' in html
    form = seite(client, f'/vertraege/{vid}/vorauszahlung?betrag=103,00&grundlage_jahr=2025')
    assert 'id="va_betrag"' in form and 'value="103,00"' in form and 'value="2027-01-01"' in form
    assert 'name="grundlage_jahr" value="2025"' in form and 'id="va-speichern"' in form


def test_kein_vorschlag_bei_fehler_oder_ende(client):
    iid, vid = aufbau(client)
    # Vertrag endet im aktuellen Monat -> kein Vorschlag
    iid2 = make_immobilie(client)
    eid2 = make_einheit(client, iid2, wohnflaeche='60')
    vid2 = vertrag(client, iid2, eid2, beginn='2025-01-01', ende='2026-12-31')
    neu(client, iid2, betrag='1234,56', abrechnungsjahr='2025', datum='2025-03-01', kostenart='grundsteuer')
    assert 'vorauszahlung-vorschlag' not in seite(client, f'/vertraege/{vid2}/abrechnung?jahr=2025')
    # Rechenfehler (Verbrauchsschlüssel ohne Zähler) -> kein Vorschlag
    neu(client, iid, betrag='500,00', abrechnungsjahr='2025', datum='2025-03-01', kostenart='heizung')
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute("INSERT INTO umlageschluessel(immobilie_id, kostenart, schluessel) VALUES (?, 'heizung', 'verbrauch')",
                   (iid,))
    assert 'id="abrechnung-fehler"' in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert 'vorauszahlung-vorschlag' not in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')


def test_speichern_und_anzeige(client):
    iid, vid = aufbau(client)
    r = speichern(client, vid)
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/vertraege/{vid}')
    html = seite(client, f'/vertraege/{vid}')
    assert 'Vorauszahlung gespeichert.' in html and 'id="vorauszahlungen"' in html
    assert '01.01.2027' in html and '103,00 €' in html and 'Abrechnung 2025' in html
    assert '01.01.2025' in html and 'vorauszahlung-bearbeiten' in html and 'id="vorauszahlung-neu"' in html
    # aktuell weiterhin 100,00 €
    assert '<dt>Nebenkostenvorauszahlung</dt><dd>100,00 €</dd>' in html


def test_wirkung_auf_konto_abrechnung_und_ist(client, app):
    iid, vid = aufbau(client)
    speichern(client, vid, betrag='130,00', ab='2027-01-01')
    # heute 2026-12 -> Soll bis Dezember unverändert
    assert 'Rückstand: ' in seite(client, f'/vertraege/{vid}/konto')
    app.config['HEUTE'] = '2027-02-10'
    html = seite(client, f'/vertraege/{vid}/konto')
    assert '630,00 €' in html and '600,00 €' in html
    # Abrechnung 2027: Soll 12 × 130,00 €
    assert 'id="summe-vorauszahlungen">1.560,00 €' in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2027')
    # Abrechnung 2025 unverändert
    assert 'id="summe-vorauszahlungen">1.200,00 €' in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    # Ist: 630,00 € zahlen Januar 2027 komplett (Kaltmiete 500 + 130 NK); Rückstände 2025/2026 werden zuerst getilgt
    app.config['HEUTE'] = '2027-01-20'
    zahle(client, vid, '2025-01-02', str(24 * 600 + 630).replace('.', ',') + ',00')
    assert 'id="summe-vorauszahlungen-ist">130,00 €' in seite(client, f'/vertraege/{vid}/abrechnung?jahr=2027')


def test_festschreibung_bleibt_unveraendert(client):
    iid, vid = aufbau(client)
    festschreiben(client, iid, '2025')
    speichern(client, vid, betrag='130,00')
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert 'Festgeschrieben am' in html and 'abweichung-hinweis' not in html
    assert 'id="vorauszahlung-vorschlag"' in html and '103,00 €' in html


@pytest.mark.parametrize('betrag,ab,text', [
    ('103,00', '2026-11-01', 'künftigen Monats'),     # vergangen
    ('103,00', '2026-12-01', 'künftigen Monats'),     # aktueller Monat
    ('103,00', '2027-01-15', 'künftigen Monats'),     # kein Monatserster
    ('103,00', '', 'Pflichtfeld'), ('103,00', 'abc', 'kein gültiges Datum'),
    ('', '2027-01-01', 'Pflichtfeld'), ('-1', '2027-01-01', 'Betrag'), ('abc', '2027-01-01', 'Betrag'),
    ('10,001', '2027-01-01', 'Betrag')])
def test_validierung(client, betrag, ab, text):
    iid, vid = aufbau(client)
    r = speichern(client, vid, betrag, ab)
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and 'id="fehler"' in html and text in html
    assert 'id="va_betrag"' in html
    assert sql(client.application, 'SELECT COUNT(*) FROM nk_vorauszahlung_aenderung')[0][0] == 0


def test_betrag_null_erlaubt(client):
    iid, vid = aufbau(client)
    assert speichern(client, vid, '0', '2027-01-01').status_code == 302


def test_nach_vertragsende_und_doppelt(client):
    iid, vid = aufbau(client)
    iid2 = make_immobilie(client)
    eid2 = make_einheit(client, iid2)
    vid2 = vertrag(client, iid2, eid2, beginn='2025-01-01', ende='2027-02-28')
    r = speichern(client, vid2, ab='2027-03-01')
    assert r.status_code == 400 and 'Vertragsende' in r.get_data(as_text=True)
    assert speichern(client, vid2, ab='2027-02-01').status_code == 302
    r = speichern(client, vid2, ab='2027-02-01')
    assert r.status_code == 400 and 'bereits eine Änderung' in r.get_data(as_text=True)
    assert speichern(client, vid, ab='2027-02-01').status_code == 302   # anderer Vertrag ist erlaubt


def test_archiviert_409(client, app):
    iid, vid = aufbau(client)
    speichern(client, vid)
    aid = aenderung_id(client)
    iid2 = make_immobilie(client)
    eid2 = make_einheit(client, iid2)
    vid2 = vertrag(client, iid2, eid2, beginn='2025-01-01', ende='2026-06-30')
    assert archivieren(client, f'/immobilien/{iid2}/archivieren', archiv_datum='2026-07-01').status_code == 302
    assert speichern(client, vid2).status_code == 409
    # Mieter archivieren (Vertrag beendet)
    iid3 = make_immobilie(client)
    eid3 = make_einheit(client, iid3)
    vid3 = vertrag(client, iid3, eid3, beginn='2025-01-01', ende='2026-06-30')
    mid = sql(app, 'SELECT mieter_id FROM mietvertrag WHERE id = ?', vid3)[0][0]
    assert archivieren(client, f'/mieter/{mid}/archivieren', archiv_datum='2026-07-01').status_code == 302
    assert speichern(client, vid3).status_code == 409
    assert 'archiviert' in seite(client, f'/vertraege/{vid3}/vorauszahlung')
    # Bearbeiten bei archivierter Einheit
    with sqlite3.connect(app.config['DATABASE']) as db:
        db.execute('UPDATE immobilie SET archiviert_am = ? WHERE id = ?', ('2026-07-01', iid))
    r = post(client, f'/vorauszahlungen/{aid}/bearbeiten', {'va_betrag': '1', 'va_gueltig_ab': '2027-01-01'},
             form_path=f'/vorauszahlungen/{aid}/bearbeiten')
    assert r.status_code == 409


def test_bearbeiten_nur_kuenftig(client, app):
    iid, vid = aufbau(client)
    speichern(client, vid, ab='2027-01-01')
    aid = aenderung_id(client)
    form = seite(client, f'/vorauszahlungen/{aid}/bearbeiten')
    assert 'value="103,00"' in form and 'value="2027-01-01"' in form
    r = post(client, f'/vorauszahlungen/{aid}/bearbeiten', {'va_betrag': '110,00', 'va_gueltig_ab': '2027-02-01'},
             form_path=f'/vorauszahlungen/{aid}/bearbeiten')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/vertraege/{vid}')
    assert sql(app, 'SELECT gueltig_ab, betrag_cent, grundlage_jahr FROM nk_vorauszahlung_aenderung') == \
        [('2027-02-01', 11000, 2025)]
    for ab in ('2026-12-01', '2027-01-10'):
        r = post(client, f'/vorauszahlungen/{aid}/bearbeiten', {'va_betrag': '110,00', 'va_gueltig_ab': ab},
                 form_path=f'/vorauszahlungen/{aid}/bearbeiten')
        assert r.status_code == 400
    # eigenes Datum bleibt erlaubt (kein Doppelt-Fehler gegen sich selbst)
    r = post(client, f'/vorauszahlungen/{aid}/bearbeiten', {'va_betrag': '111,00', 'va_gueltig_ab': '2027-02-01'},
             form_path=f'/vorauszahlungen/{aid}/bearbeiten')
    assert r.status_code == 302
    # nun gültig: Zeit läuft weiter -> fest
    app.config['HEUTE'] = '2027-02-10'
    assert client.get(f'/vorauszahlungen/{aid}/bearbeiten').status_code == 409
    r = post(client, f'/vorauszahlungen/{aid}/bearbeiten', {'va_betrag': '1', 'va_gueltig_ab': '2027-03-01'},
             form_path=f'/vertraege/{vid}')
    assert r.status_code == 409
    assert 'vorauszahlung-bearbeiten' not in seite(client, f'/vertraege/{vid}')
    assert '<dt>Nebenkostenvorauszahlung</dt><dd>111,00 €</dd>' in seite(client, f'/vertraege/{vid}')
    assert client.get('/vorauszahlungen/999/bearbeiten').status_code == 404


def test_csrf_und_anmeldung(client, anon, app):
    iid, vid = aufbau(client)
    r = client.post(f'/vertraege/{vid}/vorauszahlung', data={'va_betrag': '1', 'va_gueltig_ab': '2027-01-01'})
    assert r.status_code == 400
    speichern(client, vid)
    aid = aenderung_id(client)
    r = client.post(f'/vorauszahlungen/{aid}/bearbeiten', data={'va_betrag': '1', 'va_gueltig_ab': '2027-01-01'})
    assert r.status_code == 400
    assert sql(app, 'SELECT betrag_cent FROM nk_vorauszahlung_aenderung')[0][0] == 10300
    assert anon.get(f'/vertraege/{vid}/vorauszahlung').status_code in (302, 401)
    assert anon.get(f'/vorauszahlungen/{aid}/bearbeiten').status_code in (302, 401)


def test_vertragsformular_beschriftung(client):
    iid, vid = aufbau(client)
    assert 'Nebenkostenvorauszahlung monatlich in € (ab Vertragsbeginn)' in seite(client, f'/vertraege/{vid}/bearbeiten')
