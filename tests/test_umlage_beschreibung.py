import re

from app.umlage_beschreibung import STANDARDTEXTE
from tests.test_app import make_immobilie, post, token
from tests.test_auth import PW, add_user, login

URL = '/umlageschluessel/beschreibungen'


def alle(**extra):
    return {**{f'beschreibung_{k}': t for k, t in STANDARDTEXTE.items()}, **extra}


def zelle(html, art):
    return re.search(rf'<td[^>]*id="erlaeuterung-{art}"[^>]*>(.*?)</td>', html, re.S).group(1)


def test_standardtext_ohne_eintrag(client):
    html = client.get(URL).get_data(as_text=True)
    for k, t in STANDARDTEXTE.items():
        assert re.search(rf'<textarea id="beschreibung-{k}"[^>]*>{re.escape(t)}</textarea>', html)
    iid = make_immobilie(client)
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert 'Wohnfläche Ihrer Wohnung' in zelle(html, 'grundsteuer')


def test_aendern_zeigen_und_zuruecksetzen(client):
    iid = make_immobilie(client)
    r = post(client, URL, alle(beschreibung_wohnflaeche='Neuer Text'))
    assert r.status_code == 302
    assert 'Beschreibungen gespeichert' in client.get(URL).get_data(as_text=True)
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert zelle(html, 'grundsteuer').strip() == 'Neuer Text'
    # Anzeige folgt dem gespeicherten Schlüssel
    post(client, f'/immobilien/{iid}/umlageschluessel', {'schluessel_grundsteuer': 'einheiten'})
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert zelle(html, 'grundsteuer').strip() == STANDARDTEXTE['einheiten']
    r = post(client, f'{URL}/wohnflaeche/zuruecksetzen', {}, URL)
    assert r.status_code == 302
    html = client.get(URL).get_data(as_text=True)
    assert STANDARDTEXTE['wohnflaeche'] in html and 'Neuer Text' not in html
    assert 'id="zuruecksetzen-wohnflaeche"' in html and 'id="beschreibungen-speichern"' in html
    assert post(client, f'{URL}/unbekannt/zuruecksetzen', {}, URL).status_code == 404


def test_nur_admin(client, app):
    add_user(client, 'zweite')
    c, _ = login(app, 'zweite', PW)
    assert c.get(URL).status_code == 403
    t = token(c, '/konto/passwort')
    assert c.post(URL, data={**alle(), 'csrf_token': t}).status_code == 403
    assert c.post(f'{URL}/mea/zuruecksetzen', data={'csrf_token': t}).status_code == 403
    iid = make_immobilie(client)
    html = c.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    assert 'beschreibungen-bearbeiten' not in html and 'erlaeuterung-grundsteuer' in html
    assert 'id="beschreibungen-bearbeiten"' in client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)


def test_validierung(client):
    for text in ('', '   ', 'x' * 1001):
        r = post(client, URL, alle(beschreibung_mea=text), URL)
        assert r.status_code == 400
        assert 'id="fehler"' in r.get_data(as_text=True)
    r = post(client, URL, alle(beschreibung_mea='x' * 1001, beschreibung_personen='Behalten'), URL)
    assert 'Behalten' in r.get_data(as_text=True)
    assert post(client, URL, alle(beschreibung_mea='x' * 1000)).status_code == 302


def test_csrf_erforderlich(client):
    assert client.post(URL, data=alle()).status_code == 400
    assert client.post(f'{URL}/mea/zuruecksetzen').status_code == 400


def test_tabelle_vier_spalten(client):
    iid = make_immobilie(client)
    html = client.get(f'/immobilien/{iid}/umlageschluessel').get_data(as_text=True)
    kopf = re.search(r'<thead>(.*?)</thead>', html, re.S).group(1)
    assert re.findall(r'<th>(.*?)</th>', kopf) == ['Kostenart', 'Umlageschlüssel', 'Verbrauchsanteil', 'Beschreibung']
    zeilen = {re.search(r'id="erlaeuterung-(\w+)"', z).group(1): re.findall(r'<td.*?</td>', z, re.S)
              for z in re.findall(r'<tr>.*?</tr>', html, re.S) if 'erlaeuterung-' in z}
    assert all(len(tds) == 4 for tds in zeilen.values())
    tds = zeilen['heizung']
    assert 'id="schluessel-heizung"' in tds[1] and 'id="anteil-heizung"' not in tds[1]
    assert 'id="anteil-heizung"' in tds[2]
    assert '–' in zeilen['grundsteuer'][2]
