import re
from pathlib import Path

from tests.test_app import make_einheit, make_immobilie
from tests.test_belege import beleg_daten, neu
from tests.test_bearbeiten import make_vertrag
from tests.test_ist_vorauszahlung import aufbau

CSS = (Path(__file__).resolve().parent.parent / 'app' / 'static' / 'style.css').read_text()


def test_leerstand_neutral_und_warnung(client):
    iid = make_immobilie(client)
    e1 = make_einheit(client, iid)
    make_einheit(client, iid, einheit_bezeichnung='OG')
    leer = make_immobilie(client, bezeichnung='Leer')
    html = client.get('/').get_data(as_text=True)
    k = re.search(rf'<article id="immobilie-karte-{iid}".*?</article>', html, re.S).group(0)
    assert re.search(r'<p class="leerstand leerstand-warnung">.*Leerstand: 2', k, re.S)
    make_vertrag(client, e1, beginn='2020-01-01')
    make_vertrag(client, make_einheit(client, leer), beginn='2020-01-01')
    html = client.get('/').get_data(as_text=True)
    k = re.search(rf'<article id="immobilie-karte-{leer}".*?</article>', html, re.S).group(0)
    assert '<p class="leerstand">' in k and 'leerstand-warnung' not in k and 'Leerstand: 0' in k
    k = re.search(rf'<article id="immobilie-karte-{iid}".*?</article>', html, re.S).group(0)
    assert 'leerstand-warnung' in k and 'Leerstand: 1' in k


def test_beleg_formular_aktionsbereiche(client):
    iid = make_immobilie(client)
    html = client.get(f'/immobilien/{iid}/belege/neu').get_data(as_text=True)
    assert re.search(r'<div class="formular-aktionen"><button id="beleg-speichern"', html)
    neu(client, iid)
    html = client.get('/belege/1/bearbeiten').get_data(as_text=True)
    assert re.search(r'<div class="formular-aktionen"><button id="beleg-speichern"', html)
    assert re.search(r'<div class="formular-aktionen"><button id="datei-hochladen"', html)


def test_kopfzeile_passwort_icon(client):
    html = client.get('/').get_data(as_text=True)
    m = re.search(r'<a id="passwort-aendern"[^>]*>.*?</a>', html, re.S).group(0)
    assert 'title="Passwort ändern"' in m and 'svg class="icon"' in m
    assert '<span class="link-text">Passwort ändern</span>' in m


def test_einzelabrechnung_download_icon(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    a = re.search(r'<a id="pdf-herunterladen".*?</a>', html, re.S).group(0)
    assert 'svg class="icon"' in a and 'PDF herunterladen' in a


def test_css_regeln_7c():
    assert '.leerstand-warnung' in CSS and '.formular-aktionen' in CSS
    assert '@media (min-width:1000px)' in CSS and '@media (min-width:1200px)' in CSS


def _regeln(selektor):
    return [m for m in re.finditer(r'([^{}]+)\{([^}]*)\}', CSS)
            if selektor in [t.strip() for t in m.group(1).split(',')]]


def test_button_zustaende_9a():
    for sel in ('a.button:hover', 'a.button:focus-visible', 'a.button:active', 'a.button:visited',
                'button:hover', 'button:focus-visible', 'button:active'):
        regeln = _regeln(sel)
        assert any(re.search(r'color:var\(--farbe-button-schrift\)', r.group(2)) for r in regeln), sel
    assert '--farbe-button-schrift:#0f172a' in CSS
    assert any('var(--verlauf-start-hover),var(--verlauf-ende-hover)' in r.group(2) for r in _regeln('a.button:hover'))
    assert any('outline:' in r.group(2) for r in _regeln('a.button:focus-visible'))
    # allgemeine Link-Hover-Regel (0,1,1) wird von a.button:hover (0,2,1) uebertrumpft
    assert _regeln('a:hover') and _regeln('a.button:hover')


def test_button_kontrast_9a():
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
        return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
    for var in ('--verlauf-start', '--verlauf-ende', '--verlauf-start-hover', '--verlauf-ende-hover'):
        bg = re.search(var + r':(#[0-9a-f]{6})', CSS).group(1)
        assert (lum(bg) + .05) / (lum('#0f172a') + .05) >= 4.5
