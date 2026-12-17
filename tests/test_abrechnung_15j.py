from tests.test_ist_vorauszahlung import aufbau
from tests.test_vermieter import pdf, speichern


def test_ansicht_rechenweg_zugeklappt(client):
    iid, vid = aufbau(client)
    speichern(client)
    html = client.get(f'/immobilien/{iid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert '<details id="rechenweg"><summary>Rechenweg und Vorauszahlungen je Monat</summary>' in html
    assert 'id="rechenweg" open' not in html and 'Januar' in html


def test_pdf_ohne_rechenweg_mit_jahressumme(client):
    iid, vid = aufbau(client)
    speichern(client)
    _, text = pdf(client, vid)
    assert 'Rechenweg' not in text and 'Vorauszahlungen je Monat' not in text and 'Januar' not in text
    assert 'Vorauszahlungen (Soll)' not in text and 'Gezahlte Vorauszahlungen (Ist)' in text


def test_abrechnungsseite_ohne_mieter(client):
    html = client.get('/immobilien/neu').get_data(as_text=True)
    import re
    t = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = client.post('/immobilien/neu', data={'csrf_token': t, 'bezeichnung': 'Musterhaus Lindenweg',
                                             'strasse': 'Lindenweg 5', 'plz': '01234', 'ort': 'Musterstadt'})
    assert r.status_code == 302
    seite = client.get('/immobilien/1').get_data(as_text=True)
    assert 'id="abrechnung-link"' in seite and 'Nebenkostenabrechnung' in seite
    r = client.get('/immobilien/1/abrechnung')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'id="rechenweg"' in html and 'Keine Daten' in html
