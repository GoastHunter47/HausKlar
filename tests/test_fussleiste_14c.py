import re
from pathlib import Path

import app as app_paket
from app import create_app

CSS = (Path(app_paket.__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
FUSS = 'HausKlar 1.23.2'


def regel(selektor):
    return ''.join(re.findall(r'(?m)^' + re.escape(selektor) + r'\{([^}]*)\}', CSS))


def test_fusszeile_auf_anmeldung_einrichtung_und_uebersicht(app, client, anon):
    assert FUSS in anon.get('/anmelden').get_data(as_text=True)
    assert FUSS in client.get('/immobilien').get_data(as_text=True)
    frisch = create_app({'DATABASE': str(Path(app.config['DATABASE']).parent / 'neu' / 'x.db'),
                         'BELEG_DATEIEN': str(Path(app.config['DATABASE']).parent / 'neu' / 'b'), 'SECRET_KEY': 'k'})
    text = frisch.test_client().get('/einrichtung', follow_redirects=True).get_data(as_text=True)
    assert 'id="fusszeile-version">' + FUSS in text


def test_stylesheet_fusszeile_fixiert():
    r = regel('#fusszeile')
    assert 'position:fixed' in r and 'bottom:0' in r and 'sticky' not in r
    assert re.search(r'(?m)^body\{padding-bottom', CSS)


def test_fusszeile_beim_drucken_ausgeblendet():
    assert re.search(r'@media print\{#fusszeile\{display:none\}', CSS)
