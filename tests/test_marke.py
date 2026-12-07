import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
SYMBOL = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512"><defs><linearGradient id="gB" x1="120" y1="0" x2="392" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#34D399"/><stop offset="1" stop-color="#22D3EE"/></linearGradient></defs><rect width="512" height="512" rx="128" fill="#0F172A"/><polyline points="124,246 256,138 388,246" fill="none" stroke="url(#gB)" stroke-width="36" stroke-linecap="round" stroke-linejoin="round"/><rect x="152" y="280" width="208" height="32" rx="16" fill="#FFFFFF"/><rect x="152" y="330" width="148" height="32" rx="16" fill="#FFFFFF" opacity="0.55"/><rect x="152" y="380" width="88" height="32" rx="16" fill="url(#gB)"/></svg>'
LOGO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 360" width="1200" height="360"><defs><linearGradient id="gB" x1="120" y1="0" x2="392" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#34D399"/><stop offset="1" stop-color="#22D3EE"/></linearGradient><linearGradient id="gT" x1="640" y1="0" x2="900" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#10B981"/><stop offset="1" stop-color="#06B6D4"/></linearGradient></defs><g transform="translate(52,52) scale(0.5)"><rect width="512" height="512" rx="128" fill="#0F172A"/><polyline points="124,246 256,138 388,246" fill="none" stroke="url(#gB)" stroke-width="36" stroke-linecap="round" stroke-linejoin="round"/><rect x="152" y="280" width="208" height="32" rx="16" fill="#FFFFFF"/><rect x="152" y="330" width="148" height="32" rx="16" fill="#FFFFFF" opacity="0.55"/><rect x="152" y="380" width="88" height="32" rx="16" fill="url(#gB)"/></g><text x="350" y="200" font-family="\'Segoe UI\', \'Helvetica Neue\', Arial, sans-serif" font-size="128" font-weight="700" letter-spacing="-4" fill="#0F172A">haus<tspan fill="url(#gT)">klar</tspan></text><text x="356" y="258" font-family="\'Segoe UI\', \'Helvetica Neue\', Arial, sans-serif" font-size="34" letter-spacing="0.5" fill="#64748B">Immobilien verwalten · Nebenkosten abrechnen</text></svg>'


def test_svg_dateien_unveraendert():
    marke = WURZEL / 'app' / 'static' / 'marke'
    assert (marke / 'hausklar-symbol.svg').read_text(encoding='utf-8').strip() == SYMBOL
    assert (marke / 'hausklar-logo-hell.svg').read_text(encoding='utf-8').strip() == LOGO


def test_seiten_tragen_marke(client):
    for pfad in ('/', '/mieter', '/immobilien/neu'):
        html = client.get(pfad).get_data(as_text=True)
        assert re.search(r'<link rel="icon" type="image/svg\+xml" href="[^"]*hausklar-symbol\.svg">', html), pfad
        assert re.search(r'<img id="kopf-logo" src="[^"]*hausklar-symbol\.svg" alt=""', html), pfad
        assert re.search(r'<[^>]*id="kopf-marke"[^>]*>Haus<span class="klar">Klar</span>', html), pfad
        assert re.search(r'<title>[^<]*HausKlar</title>', html), pfad
        assert 'Immobilienverwaltung' not in html
    assert client.get('/static/marke/hausklar-symbol.svg').status_code == 200


def test_auth_seiten_zeigen_volles_logo(app):
    anon = app.test_client()
    for pfad in ('/anmelden', '/einrichtung'):
        html = anon.get(pfad, follow_redirects=True).get_data(as_text=True)
        assert re.search(r'<img id="anmelde-logo" src="[^"]*hausklar-logo-hell\.svg" alt="HausKlar"', html), pfad


def test_templates_ohne_alten_produktnamen_und_farbe():
    for datei in (WURZEL / 'app' / 'templates').glob('*.html'):
        assert 'Immobilienverwaltung' not in datei.read_text(encoding='utf-8'), datei.name
    css = (WURZEL / 'app' / 'static' / 'style.css').read_text(encoding='utf-8').lower()
    for alt in ('#1f4d45', '#1f6f5f', '#173b35', '#2f7a68'):
        assert alt not in css
