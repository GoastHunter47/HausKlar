import re
from pathlib import Path

import app as app_paket
from app import create_app, lese_version

VERSION_DATEI = Path(app_paket.__file__).parent / 'VERSION'
CSS = (Path(app_paket.__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')


def test_version_aus_datei():
    inhalt = VERSION_DATEI.read_text(encoding='utf-8').strip()
    assert re.fullmatch(r'\d+\.\d+\.\d+', inhalt) and inhalt == '1.15.0'
    assert lese_version() == inhalt


def test_version_fehlt_zeigt_unbekannt(tmp_path, monkeypatch):
    monkeypatch.setattr(app_paket, '__file__', str(tmp_path / '__init__.py'))
    assert lese_version() == 'unbekannt'


def test_fusszeile_auf_anmeldung_einrichtung_und_innenseite(app, client, anon):
    muster = r'<footer id="fusszeile"><span id="fusszeile-version">HausKlar 1\.15\.0</span></footer>'
    assert re.search(muster, anon.get('/anmelden').get_data(as_text=True))
    assert re.search(muster, client.get('/').get_data(as_text=True))
    frisch = create_app({'DATABASE': str(Path(app.config['DATABASE']).parent / 'neu' / 'x.db'),
                         'BELEG_DATEIEN': str(Path(app.config['DATABASE']).parent / 'neu' / 'b'), 'SECRET_KEY': 'k'})
    assert re.search(muster, frisch.test_client().get('/einrichtung', follow_redirects=True).get_data(as_text=True))


def _regel(selektor):
    return ''.join(m.group(2) for m in re.finditer(r'([^{}]+)\{([^}]*)\}', CSS)
                   if selektor in [t.strip() for t in m.group(1).split(',')])


def test_button_farbwerte():
    assert '--verlauf-start:#10b981' in CSS and '--verlauf-ende:#06b6d4' in CSS
    assert '--verlauf-start-hover:#059669' in CSS and '--verlauf-ende-hover:#0891b2' in CSS
    assert 'linear-gradient(90deg,var(--verlauf-start),var(--verlauf-ende))' in _regel('.button')
    assert '--farbe-sekundaer:#0e7490' in CSS
    assert 'var(--farbe-sekundaer)' in _regel('#aktionsleiste a:visited')
    dunkel = re.search(r'\nhtml\[data-modus=dunkel\]\{(.*?)\}', CSS, re.S).group(1)
    assert 'verlauf-' not in dunkel and 'farbe-button-schrift' not in dunkel


def test_fusszeile_css():
    assert 'text-align:center' in _regel('#fusszeile') and 'font-size:.8rem' in _regel('#fusszeile')
