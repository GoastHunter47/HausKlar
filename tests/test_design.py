import re

from tests.test_app import make_einheit, make_immobilie
from tests.test_bearbeiten import make_vertrag


def test_startseite_kacheln_mit_zaehlung(client):
    a = make_immobilie(client, bezeichnung='Lindenweg 4')
    b = make_immobilie(client, bezeichnung='Rosenhof')
    e1 = make_einheit(client, a)
    make_einheit(client, a, einheit_bezeichnung='OG')
    make_vertrag(client, e1, beginn='2020-01-01')
    html = client.get('/').get_data(as_text=True)
    assert 'id="start-banner"' in html and 'id="neue-immobilie"' in html and 'id="immobilien"' in html
    assert f'id="immobilie-karte-{a}"' in html and f'id="immobilie-karte-{b}"' in html
    karte = re.search(rf'<article id="immobilie-karte-{a}".*?</article>', html, re.S).group(0)
    assert 'class="immobilie-karte' in karte and 'Lindenweg 4' in karte
    assert 'Einheiten: 2' in karte and 'Leerstand: 1' in karte and 'Mietobjekt' in karte
    karte_b = re.search(rf'<article id="immobilie-karte-{b}".*?</article>', html, re.S).group(0)
    assert 'Einheiten: 0' in karte_b and 'Leerstand: 0' in karte_b
    assert '<table' not in html


def test_auth_seiten_haben_motiv_wrapper(anon, client):
    assert 'id="auth-seite"' in anon.get('/anmelden').get_data(as_text=True)
    anon2 = client.application.test_client()
    html = anon2.get('/anmelden').get_data(as_text=True)
    assert 'id="auth-seite"' in html and 'id="anmelden"' in html
    assert 'id="auth-seite"' not in client.get('/').get_data(as_text=True)


def test_einrichtung_hat_motiv_wrapper(app):
    html = app.test_client().get('/einrichtung', follow_redirects=True).get_data(as_text=True)
    assert 'id="auth-seite"' in html and 'id="einrichten"' in html


def test_aktionsleiste_und_icons(client):
    iid = make_immobilie(client)
    e = make_einheit(client, iid)
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    leiste = re.search(r'<div id="aktionsleiste".*?</div>', html, re.S).group(0)
    for i in ('belege-link', 'abrechnung-link', 'umlageschluessel-link', 'immobilie-bearbeiten', 'immobilie-archivieren'):
        assert re.search(rf'<a id="{i}"[^>]*>\s*<svg class="icon"[^>]*aria-hidden="true"', leiste)
    assert 'class="neuer-vertrag"' in html and 'id="einheiten"' in html
    nav = re.search(r'<nav id="hauptnavigation".*?</nav>', html, re.S).group(0)
    assert nav.count('<svg class="icon"') == 5 and 'aria-hidden="true"' in nav
    assert re.search(r'<a id="nav-offene-posten"[^>]*><svg class="icon"', nav)


def test_motiv_und_lizenz_ausgeliefert(client):
    r = client.get('/static/img/hausreihe.svg')
    assert r.status_code == 200 and b'<svg' in r.data and b'http://www.w3.org' in r.data
    assert b'href=' not in r.data and b'url(http' not in r.data
    r = client.get('/static/icons/LICENSE-lucide.txt')
    assert r.status_code == 200 and b'ISC License' in r.data


def test_stylesheet_hover_fokus_und_keine_externen_ressourcen(client):
    css = client.get('/static/style.css').get_data(as_text=True)
    for sel in ('a:hover', '.button:hover', 'tbody tr:hover', '.immobilie-karte:hover', '#aktionsleiste a:hover'):
        assert sel in css
    assert ':focus-visible' in css and 'prefers-reduced-motion' in css and '.icon{' in css
    assert 'http' not in css and '@import' not in css
