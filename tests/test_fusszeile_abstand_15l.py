import re
from pathlib import Path

import app as app_paket

BASIS = Path(app_paket.__file__).parent
CSS = (BASIS / 'static' / 'style.css').read_text(encoding='utf-8')


def regel(selektor):
    return ''.join(re.findall(r'(?m)^' + re.escape(selektor) + r'\{([^}]*)\}', CSS))


def test_version_1_23_2():
    assert (BASIS / 'VERSION').read_text(encoding='utf-8').strip() == '1.23.4'


def test_fusszeile_bleibt_fixiert():
    assert 'position:fixed' in regel('#fusszeile')


def test_hauptinhalt_unten_mit_fusszeilenhoehe_und_safe_area():
    r = regel('main')
    m = re.search(r'padding-bottom:calc\(([^;]*)\)', r)
    assert m, r
    assert 'var(--fussleiste-hoehe)' in m.group(1)
    assert 'env(safe-area-inset-bottom' in m.group(1)


def test_fusszeilenhoehe_deckt_inhalt_der_fusszeile():
    assert 'min-height:var(--fussleiste-hoehe)' in regel('#fusszeile')
    assert re.search(r'--fussleiste-hoehe:\s*3\.25rem', CSS)
