import re
from datetime import date

from app.anschreiben import anschreiben_daten
from tests.test_ist_vorauszahlung import aufbau
from tests.test_vermieter import IBAN, GUELTIG, pdf, speichern

HEUTE = date(2026, 12, 4)
IMMOBILIE = {'strasse': 'Weg 1', 'plz': '12345', 'ort': 'Musterstadt'}
VERMIETER = {'name': 'Erika Mustermann', 'strasse': 'Hauptstraße 1', 'plz': '12345', 'ort': 'Musterstadt',
             'telefon': None, 'email': None, 'kontoinhaber': 'Erika Mustermann', 'iban': IBAN.replace(' ', ''),
             'bank': 'Musterbank', 'zahlungsfrist_tage': None, 'anschreiben_text': ''}


def vertrag(ist=0):
    return {'vorname': 'Max', 'nachname': 'Musterfrau', 'einheit': 'Wohnung A', 'von': '2026-01-01',
            'bis': '2026-12-31', 'vorauszahlung_cent': 60000, 'vorauszahlung_ist_cent': ist}


def daten(ist=0, kosten=50000, **vm):
    return anschreiben_daten(2026, vertrag(ist), IMMOBILIE, dict(VERMIETER, **vm), HEUTE, kosten)


def test_nachzahlung():
    d = daten(ist=20000)
    assert d['uebersicht'] == [('Ihr Anteil an den Betriebskosten', '500,00 €'),
                               ('Abzüglich geleistete Vorauszahlungen', '200,00 €')]
    assert (d['ergebnis_label'], d['ergebnis_betrag']) == ('Nachzahlung', '300,00 €')
    assert d['zahlung'] == 'Bitte überweisen Sie den Betrag von 300,00 € bis zum 03.01.2027 auf folgendes Konto:'
    assert ('IBAN', 'DE89 3704 0044 0532 0130 00') in d['konto'] and ('Bank', 'Musterbank') in d['konto']
    assert d['betreff'] == 'Nebenkostenabrechnung 2026 für Wohnung A, Weg 1'
    assert d['anrede'] == 'Sehr geehrte/r Max Musterfrau,' and d['ort_datum'] == 'Musterstadt, 04.12.2026'
    assert d['empfaenger'] == ['Max Musterfrau', 'Weg 1', 'Wohnung A', '12345 Musterstadt']
    assert d['absender_zeile'] == 'Erika Mustermann · Hauptstraße 1 · 12345 Musterstadt'
    assert d['belegeinsicht'] == 'Die Belege können nach Vereinbarung eingesehen werden.'


def test_guthaben():
    d = daten(ist=70000, zahlungsfrist_tage=10)
    assert (d['ergebnis_label'], d['ergebnis_betrag']) == ('Guthaben', '200,00 €')
    assert d['zahlung'] == ('Das Guthaben von 200,00 € erstatten wir Ihnen bis zum 14.12.2026 '
                            'bzw. verrechnen es mit der nächsten Miete.')
    assert d['konto'] is None


def test_ergebnis_null():
    d = daten(ist=50000)
    assert d['ergebnis_betrag'] == '0,00 €'
    assert d['zahlung'] == 'Es ergibt sich weder eine Nachzahlung noch ein Guthaben.' and d['konto'] is None


def test_faelligkeit_standard_und_gesetzt():
    assert '03.01.2027' in daten(ist=0)['zahlung']
    assert '18.12.2026' in daten(ist=0, zahlungsfrist_tage=14)['zahlung']


def test_einleitung_eigener_text_und_standardtext():
    assert daten(anschreiben_text='Hallo {jahr}.\n\nZweitens.')['einleitung'] == ['Hallo 2026.', 'Zweitens.']
    assert daten()['einleitung'] == [
        'anbei erhalten Sie die Nebenkostenabrechnung für den Zeitraum 01.01.2026 bis 31.12.2026.']


def test_pdf_erste_seite_mit_betreff_und_zahlungsbitte(client):
    iid, vid = aufbau(client)
    speichern(client)
    _, text = pdf(client, vid)
    seite1 = text.split('Seite 1 von')[0]
    assert 'Nebenkostenabrechnung 2026 für WE 1, Weg 1' in seite1
    assert 'Bitte überweisen Sie den Betrag von 5,00 €' in seite1 and IBAN in seite1
    assert 'Ihr Anteil an den Betriebskosten' in seite1 and 'Abzüglich geleistete Vorauszahlungen' in seite1
    assert seite1.index('Sehr geehrte/r') < text.index('Abrechnungszeitraum 01.01.–31.12.2026')
    r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026&belege=1')
    assert r.status_code == 200 and b'Sehr geehrte/r' in r.data


def test_ohne_vermieterdaten_kein_anschreiben(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'id="anschreiben-vorschau"' not in html and 'id="vermieterdaten-fehlen"' in html
    _, text = pdf(client, vid)
    assert 'Sehr geehrte/r' not in text


def test_vorschau_auf_der_seite(client):
    iid, vid = aufbau(client)
    speichern(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'id="anschreiben-vorschau"' in html and 'id="anschreiben-uebersicht"' in html
    assert 'Ihr Anteil an den Betriebskosten' in html and 'Nachzahlung' in html
    assert 'Bitte überweisen Sie den Betrag von 5,00 €' in html and IBAN in html
    assert 'vermieterdaten-fehlen' not in html


def test_rechenweg_liste_entfernt(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'id="rechenweg"' not in html and 'Rechenweg' not in html and 'id="abrechnung-kosten"' in html


def test_kostentabelle_volle_breite_und_fusszeile_fixiert():
    from tests.test_fussleiste_14c import CSS, regel
    assert re.search(r'main:has\(#abrechnung-kosten\)\{max-width:80rem', CSS)
    r = regel('#fusszeile')
    assert 'position:fixed' in r and 'sticky' not in r
    assert GUELTIG['vm_iban'] == IBAN
