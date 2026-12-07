import re
import sqlite3
from datetime import date, timedelta

from tests.test_app import post
from tests.test_belege import sql
from tests.test_ist_vorauszahlung import aufbau, zahle

IBAN = 'DE89 3704 0044 0532 0130 00'
GUELTIG = {'vm_name': 'Erika Mustermann', 'vm_strasse': 'Hauptstraße 1', 'vm_plz': '12345', 'vm_ort': 'Musterstadt',
           'vm_telefon': '0123 456789', 'vm_email': 'vermieter@example.org', 'vm_kontoinhaber': 'Erika Mustermann',
           'vm_iban': IBAN, 'vm_bank': 'Musterbank', 'vm_zahlungsfrist': '14',
           'vm_anschreiben': 'Hallo {jahr}.\n\nZweiter Absatz.'}


def speichern(client, **extra):
    return post(client, '/vermieter', {**GUELTIG, **extra})


def pdf_text(data):
    """Text der Anzeigeoperatoren aus dem unkomprimierten PDF (WinAnsi, oktal maskiert)."""
    teile = []
    for m in re.finditer(rb'\(((?:\\.|[^\\)])*)\) Tj', data):
        roh = re.sub(rb'\\([0-7]{3})', lambda x: bytes([int(x.group(1), 8)]), m.group(1))
        roh = re.sub(rb'\\(.)', rb'\1', roh)
        teile.append(roh.decode('cp1252'))
    return ' '.join(' '.join(teile).split())


def pdf(client, vid):
    r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    assert r.status_code == 200
    return r.data, pdf_text(r.data)


def test_zugriff(app, anon, client):
    assert client.get('/vermieter').status_code == 200
    assert anon.get('/vermieter').status_code == 302
    html = client.get('/vermieter').get_data(as_text=True)
    assert 'id="nav-vermieter"' in html and 'Vermieterdaten' in html
    assert 'id="vm_zahlungsfrist"' in html and 'value="30"' in html and 'anbei erhalten Sie die' in html
    # Nicht-Administrator
    post(client, '/benutzer/neu', {'benutzername': 'normal', 'passwort': 'Normal-Passwort-12',
                                   'passwort_wiederholung': 'Normal-Passwort-12'})
    c = app.test_client()
    t = re.search(r'name="csrf_token" value="([^"]+)"', c.get('/anmelden').get_data(as_text=True)).group(1)
    c.post('/anmelden', data={'csrf_token': t, 'benutzername': 'normal', 'passwort': 'Normal-Passwort-12'})
    assert c.get('/vermieter').status_code == 403
    assert 'nav-vermieter' not in c.get('/').get_data(as_text=True)
    assert c.post('/vermieter', data={}).status_code in (400, 403)


def test_speichern_und_anzeige(app, client):
    r = speichern(client)
    assert r.status_code == 302 and r.headers['Location'].endswith('/vermieter')
    zeile = sql(app, 'SELECT id, name, iban, zahlungsfrist_tage, email FROM vermieter')
    assert zeile == [(1, 'Erika Mustermann', 'DE89370400440532013000', 14, 'vermieter@example.org')]
    html = client.get('/vermieter').get_data(as_text=True)
    assert 'Vermieterdaten gespeichert.' in html and IBAN in html and 'value="14"' in html
    speichern(client, vm_name='Max Neu', vm_iban='de89370400440532013000')
    assert sql(app, 'SELECT COUNT(*), MAX(name) FROM vermieter') == [(1, 'Max Neu')]


def test_validierung(app, client):
    faelle = [{'vm_name': ''}, {'vm_strasse': ''}, {'vm_plz': ''}, {'vm_ort': ''}, {'vm_kontoinhaber': ''},
              {'vm_iban': ''}, {'vm_iban': 'DE89 3704 0044 0532 0130 01'}, {'vm_iban': 'DE89'}, {'vm_plz': '1234'},
              {'vm_plz': '12a45'}, {'vm_zahlungsfrist': '0'}, {'vm_zahlungsfrist': '91'},
              {'vm_zahlungsfrist': 'x'}, {'vm_anschreiben': 'x' * 2001}, {'vm_name': 'x' * 201},
              {'vm_email': 'a@@b.de'}, {'vm_email': 'a@b'}, {'vm_email': 'ohne.at'}]
    for extra in faelle:
        r = speichern(client, **extra)
        html = r.get_data(as_text=True)
        assert r.status_code == 400 and 'id="fehler"' in html, extra
        assert 'Erika Mustermann' in html or 'vm_name' in extra
    assert sql(app, 'SELECT COUNT(*) FROM vermieter') == [(0,)]
    assert speichern(client, vm_email='', vm_telefon='', vm_bank='', vm_zahlungsfrist='90').status_code == 302


def test_ohne_vermieterdaten_kein_anschreiben(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'id="vermieterdaten-fehlen"' in html and 'Für ein Anschreiben im PDF fehlen die Vermieterdaten.' in html
    assert 'href="/vermieter"' in html
    _, text = pdf(client, vid)
    assert 'Guten Tag' not in text and 'Seite 1 von' in text and 'Abrechnungszeitraum' in text
    speichern(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert 'vermieterdaten-fehlen' not in html


def test_anschreiben_nachzahlung(client):
    iid, vid = aufbau(client)  # Nachzahlung 5,00 €
    speichern(client)
    daten, text = pdf(client, vid)
    faellig = (date(2026, 12, 4) + timedelta(days=14)).strftime('%d.%m.%Y')
    assert faellig == '18.12.2026'
    for erwartet in ('Erika Mustermann · Hauptstraße 1 · 12345 Musterstadt', 'Erika Beispiel', 'Weg 1', '04.12.2026',
                     'Nebenkostenabrechnung 2026 – WE 1, Weg 1', 'Guten Tag Erika Beispiel,', 'Hallo 2026.',
                     'Zweiter Absatz.', 'Nachzahlung von 5,00 €', f'bis zum {faellig}',
                     f'Erika Mustermann, {IBAN}, Musterbank', 'Verwendungszweck „NK 2026 Beispiel“',
                     'Mit freundlichen Grüßen', 'Telefon 0123 456789 · E-Mail vermieter@example.org',
                     'Bankverbindung:', 'Seite 1 von', 'Seite 2 von'):
        assert erwartet in text, erwartet
    assert text.index('Guten Tag') < text.index('Abrechnungszeitraum 01.01.–31.12.2026')
    assert text.count('Bankverbindung:') == 1
    assert 'Rechenweg' in text and '{jahr}' not in text


def test_anschreiben_guthaben_und_ausgeglichen(client):
    iid, vid = aufbau(client, zahlungen=(('2026-01-03', '1800,00'),))
    speichern(client)
    _, text = pdf(client, vid)
    assert 'ein Guthaben von 120,00 €' in text and 'Wir überweisen Ihnen den Betrag in den nächsten Tagen.' in text
    assert 'Verwendungszweck' not in text
    iid, vid = aufbau(client, zahlungen=(('2026-01-03', '600,00'), ('2026-02-05', '480,00')))
    _, text = pdf(client, vid)
    assert 'Die Abrechnung ist ausgeglichen; es ist nichts zu zahlen.' in text and 'Ergebnis: Ausgeglichen' in text


def test_monatstabelle_und_entfall(client):
    iid, vid = aufbau(client)
    speichern(client)
    daten, text = pdf(client, vid)
    assert 'Vorauszahlungen je Monat' in text and 'Januar 100,00 € 100,00 € Februar 100,00 € 75,00 € März 100,00 € 0,00 € Summe 300,00 € 175,00 €' in text
    assert 'Die Monatsaufstellung entfällt' not in text
    # Zahlung nach Festschreibung: Fassung stimmt nicht mehr mit den Zahlungsdaten überein
    post(client, f'/immobilien/{iid}/abrechnung/festschreiben', {'jahr': '2026'},
         form_path=f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Die Monatsaufstellung entfällt' not in pdf(client, vid)[1]
    assert zahle(client, vid, '2026-03-05', '300,00').status_code == 302
    _, text = pdf(client, vid)
    assert 'Die Monatsaufstellung entfällt, weil sich die Zahlungsdaten seit der Festschreibung geändert haben.' in text
    assert 'Januar' not in text and 'Summe Kostenanteil' in text


def test_determinismus_und_keine_belegdateien(client):
    iid, vid = aufbau(client)
    speichern(client)
    a, _ = pdf(client, vid)
    b, _ = pdf(client, vid)
    assert a == b and b'/Filter' not in a


def test_bestehende_db_ohne_vermieter(tmp_path):
    from app import create_app
    pfad = tmp_path / 'x.db'
    cfg = {'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad), 'BELEG_DATEIEN': str(tmp_path / 'b')}
    create_app(cfg)
    with sqlite3.connect(pfad) as db:
        db.execute("INSERT INTO immobilie(bezeichnung, strasse, plz, ort) VALUES ('A','B','1','C')")
    create_app(cfg)
    with sqlite3.connect(pfad) as db:
        assert db.execute('SELECT COUNT(*) FROM immobilie').fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM vermieter').fetchone()[0] == 0


def _seite1_positionen(data):
    """(absolutes y, Text) aller Textanzeigen der ersten Seite bis einschließlich 'Seite 1 von'."""
    eintraege, stapel, cm_y = [], [], 0.0
    muster = (rb'(?m)^(q)$|^(Q)$|^1 0 0 1 [\d.]+ ([\d.]+) cm$|'
              rb'^BT 1 0 0 1 [\d.]+ ([\d.]+) Tm .*?\(((?:\\.|[^\\)])*)\) Tj')
    for m in re.finditer(muster, data):
        if m.group(1):
            stapel.append(cm_y)
        elif m.group(2):
            cm_y = stapel.pop()
        elif m.group(3):
            cm_y += float(m.group(3))
        else:
            text = re.sub(rb'\\([0-7]{3})', lambda x: bytes([int(x.group(1), 8)]), m.group(5))
            text = re.sub(rb'\\(.)', rb'\1', text).decode('cp1252')
            eintraege.append((cm_y + float(m.group(4)), text))
            if text.startswith('Seite 1 von'):
                break
    return eintraege


def test_fusszeile_ueberlappt_nie_den_text(client):
    iid, vid = aufbau(client)
    lang = 'a\n\n' * 665
    speichern(client, vm_anschreiben=lang[:1995], vm_bank='B' * 190, vm_kontoinhaber='K' * 190,
              vm_telefon='7' * 190, vm_email='x' * 150 + '@example.org')
    daten, text = pdf(client, vid)
    eintraege = _seite1_positionen(daten)
    fuss = [(y, t) for y, t in eintraege if t.startswith(('Telefon', 'Bankverbindung', 'B', 'K', '7', 'x', 'DE89'))
            and y < 80]
    koerper = [y for y, t in eintraege if t == 'a' or t.startswith('Guten Tag')]
    assert fuss and koerper
    assert min(koerper) > max(y for y, _ in fuss) + 4
    # Lange Fußzeilen werden umgebrochen: keine Zeile breiter als die Satzbreite, IBAN bleibt lesbar
    from app.pdf import FUSS_BREITE, _fuss_umbrochen
    from reportlab.pdfbase.pdfmetrics import stringWidth
    zeilen = _fuss_umbrochen(['Bankverbindung: ' + 'K' * 190 + ', IBAN ' + IBAN + ', ' + 'B' * 190])
    assert all(stringWidth(z, 'Helvetica', 8) <= FUSS_BREITE for z in zeilen)
    assert 'B' * 190 == ''.join(z for z in zeilen if set(z) == {'B'})
    assert IBAN in ' '.join(zeilen)
