import re

from tests.test_abrechnung_15e import aufbau, seite


def regeln(css, selektor):
    return [m.group(1) for m in re.finditer(re.escape(selektor) + r'\s*\{([^}]*)\}', css)]


def test_container_hat_breite_klasse(client):
    html = seite(client, aufbau(client)[1])
    assert re.search(r'<form id="bemerkungen-form" class="abrechnung-breit"', html)
    assert re.search(r'<div class="table-wrap abrechnung-breit"><table id="abrechnung-kosten">', html)


def test_css_volle_breite_ohne_max_width(client):
    css = client.get('/static/style.css').get_data(as_text=True).replace(' ', '')
    klasse = ''.join(regeln(css, '.abrechnung-breit'))
    assert 'width:100%' in klasse and 'max-width:none' in klasse
    tabelle = ''.join(regeln(css, '#abrechnung-kosten'))
    assert 'width:100%' in tabelle and 'max-width' not in tabelle.replace('max-width:none', '')
    assert 'overflow-x:auto' in ''.join(regeln(css, '.table-wrap'))
    assert '@media(max-width:480px)' in css
