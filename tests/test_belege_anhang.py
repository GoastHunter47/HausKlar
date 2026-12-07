import io
import sqlite3

from pypdf import PdfReader, PdfWriter
from PIL import Image

from app import belege_anhang
from tests.test_app import make_einheit, post
from tests.test_belege import beleg_daten, neu
from tests.test_belegdateien import upload
from tests.test_ist_vorauszahlung import aufbau


def pdf_bytes(seiten, verschluesselt=False):
    w = PdfWriter()
    for _ in range(seiten):
        w.add_blank_page(200, 200)
    if verschluesselt:
        w.encrypt('geheim')
    puffer = io.BytesIO()
    w.write(puffer)
    return puffer.getvalue()


def bild_bytes(format_='PNG', groesse=(300, 100)):
    puffer = io.BytesIO()
    Image.new('RGB', groesse, (200, 30, 30)).save(puffer, format_)
    return puffer.getvalue()


def text(r):
    return ' '.join(' '.join(s.extract_text() for s in PdfReader(io.BytesIO(r.data)).pages).split())


def eigene_mit_liste(client, vid):
    """Seitenzahl des PDFs mit Belegliste, aber ohne angehängte Dateien (Beleg ohne Datei als Referenz)."""
    return len([s for s in PdfReader(io.BytesIO(abruf(client, vid).data)).pages if 'Seite ' in s.extract_text()])


def abruf(client, vid, belege=True):
    r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026' + ('&belege=1' if belege else ''))
    assert r.status_code == 200
    return r


def seitenzahl(r):
    return len(PdfReader(io.BytesIO(r.data)).pages)


def test_ohne_parameter_unveraendert(client):
    iid, vid = aufbau(client)
    upload(client, 1, pdf_bytes(2), 'a.pdf')
    ohne = abruf(client, vid, belege=False).data
    assert b'Belegliste' not in ohne
    assert client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026&belege=2').data == ohne
    assert client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026&belege=').data == ohne


def test_anhang_seiten_liste_und_determinismus(client):
    iid, vid = aufbau(client)
    eigener = seitenzahl(abruf(client, vid, belege=False))
    upload(client, 1, pdf_bytes(2), 'a.pdf')
    upload(client, 1, bild_bytes('PNG'), 'foto.png')
    upload(client, 1, bild_bytes('JPEG', (100, 400)), 'scan.jpg')
    r = abruf(client, vid)
    t = text(r)
    assert 'Belegliste' in t and 'Anlage 1' in t and 'Anlage 2' in t and 'Anlage 3' in t
    assert 'a.pdf' in t and 'foto.png' in t and t.count('angehängt') >= 3
    assert 'Anlage 2: foto.png' in t and 'Anlage 3: scan.jpg' in t
    leser = PdfReader(io.BytesIO(r.data))
    assert len(leser.pages) == eigener + 2 + 2
    assert abruf(client, vid).data == r.data


def test_ausgewaehlte_belege(client):
    iid, vid = aufbau(client)
    zweite = make_einheit(client, iid, einheit_bezeichnung='WE 2')
    neu(client, iid, wohneinheit='1', lieferant='Eigene Einheit', betrag='11,00')
    neu(client, iid, wohneinheit=str(zweite), lieferant='Fremde Einheit', betrag='12,00')
    neu(client, iid, kostenart='instandhaltung', lieferant='Nicht umlagefaehig', betrag='13,00')
    neu(client, iid, abrechnungsjahr='2025', datum='2025-05-05', lieferant='Anderes Jahr', betrag='14,00')
    t = text(abruf(client, vid))
    assert 'Stadtkasse' in t and 'Eigene Einheit' in t and 'WE 1' in t and 'Immobilie' in t
    assert 'ohne Datei' in t
    for fremd in ('Fremde Einheit', 'Nicht umlagefaehig', 'Anderes Jahr'):
        assert fremd not in t


def test_keine_belege(client):
    iid, vid = aufbau(client)
    sql = sqlite3.connect(client.application.config['DATABASE'])
    sql.execute('DELETE FROM beleg')
    sql.commit()
    assert 'Keine Belege vorhanden.' in text(abruf(client, vid))


def test_nicht_lesbare_dateien(client):
    iid, vid = aufbau(client)
    upload(client, 1, pdf_bytes(1, verschluesselt=True), 'zu.pdf')
    upload(client, 1, b'%PDF-1.4\nkaputt\n%%EOF\n', 'kaputt.pdf')
    upload(client, 1, b'\x89PNG\r\n\x1a\n' + b'\x00' * 20, 'kaputt.png')
    upload(client, 1, pdf_bytes(1), 'fehlt.pdf')
    pfad = client.application.config['BELEG_DATEIEN']
    sql = sqlite3.connect(client.application.config['DATABASE'])
    name = sql.execute("SELECT speichername FROM beleg_datei WHERE dateiname = 'fehlt.pdf'").fetchone()[0]
    import os
    os.remove(os.path.join(pfad, name))
    r = abruf(client, vid)
    assert text(r).count('nicht angehängt (Datei nicht lesbar)') == 4
    assert seitenzahl(r) == eigene_mit_liste(client, vid)  # keine Anlagenseiten


def test_groessengrenze(client, monkeypatch):
    iid, vid = aufbau(client)
    gross, klein = pdf_bytes(3), pdf_bytes(1)
    assert len(klein) < len(gross)
    upload(client, 1, klein, 'erste.pdf')
    upload(client, 1, gross, 'gross.pdf')
    upload(client, 1, klein, 'zweite.pdf')
    monkeypatch.setattr(belege_anhang, 'MAX_GESAMT_BYTES', len(klein) * 2 + 1)
    r = abruf(client, vid)
    t = text(r)
    assert t.count('nicht angehängt (Größengrenze)') == 1
    assert seitenzahl(r) == eigene_mit_liste(client, vid) + 1 + 1


def test_seitenzahl_nur_eigener_teil(client):
    iid, vid = aufbau(client)
    upload(client, 1, pdf_bytes(3), 'a.pdf')
    r = abruf(client, vid)
    seiten = [s.extract_text() for s in PdfReader(io.BytesIO(r.data)).pages]
    gesamt = len(seiten)
    mit_zaehler = [i for i, s in enumerate(seiten) if 'Seite ' in s and ' von ' in s]
    assert mit_zaehler == list(range(gesamt - 3))
    assert f'Seite 1 von {gesamt - 3}' in seiten[0]


def test_link_in_einzelabrechnung(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert f'id="pdf-mit-belegen" class="button pdf-link" href="/vertraege/{vid}/abrechnung.pdf?jahr=2026&amp;belege=1"' in html
    assert 'PDF mit Belegen' in html
    assert f'href="/vertraege/{vid}/abrechnung.pdf?jahr=2026"' in html
    assert post(client, f'/immobilien/{iid}/abrechnung/festschreiben', {'jahr': '2026'},
                form_path=f'/immobilien/{iid}/abrechnung?jahr=2026').status_code == 302
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert f'href="/vertraege/{vid}/abrechnung.pdf?jahr=2026&amp;belege=1"' in html
    assert abruf(client, vid).status_code == 200
