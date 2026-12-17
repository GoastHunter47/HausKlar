import re

from tests.test_app import post
from tests.test_neue_vorauszahlung_pdf_15m import SATZ, aufbau, speichern as immobilie_speichern
from tests.test_vermieter import pdf_text

PRAEFIX = 'Ihre neue monatliche Vorauszahlung'


def einzel_seite(client, vid):
    return client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').get_data(as_text=True)


def pdf(client, vid):
    return pdf_text(client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').data)


def speichern(client, vid, aktiv=True, betrag=None):
    daten = {'betrag': betrag} if betrag is not None else {}
    if aktiv:
        daten['neue_vorauszahlung'] = '1'
    return post(client, f'/vertraege/{vid}/abrechnung/neue-vorauszahlung', daten,
                form_path=f'/vertraege/{vid}/abrechnung?jahr=2025')


def vorschau(html):
    m = re.search(r'<section id="anschreiben-vorschau".*?</section>', html, re.S)
    return ' '.join(re.sub(r'<[^>]+>', ' ', m.group(0)).split())


def test_felder_auf_einzelabrechnungsseite_vorbelegt(client):
    iid, (v1, v2) = aufbau(client)
    html = einzel_seite(client, v1)
    assert re.search(r'<input type="checkbox" id="neue-vorauszahlung-haken"[^>]*>', html)
    assert 'checked' not in re.search(r'<input type="checkbox" id="neue-vorauszahlung-haken"[^>]*>', html).group(0)
    assert 'Neue Vorauszahlung im Anschreiben ausweisen' in html
    assert 'id="neue-vorauszahlung-speichern"' in html
    assert re.search(r'id="neue-vorauszahlung-betrag"[^>]*value="51,00"', html)


def test_speichern_satz_im_anschreiben_vor_kostenaufstellung(client):
    iid, (v1, v2) = aufbau(client)
    r = speichern(client, v1, betrag='75,50')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/vertraege/{v1}/abrechnung?jahr=2025')
    html = einzel_seite(client, v1)
    assert re.search(r'id="neue-vorauszahlung-haken"[^>]* checked', html)
    assert re.search(r'id="neue-vorauszahlung-betrag"[^>]*value="75,50"', html)
    assert f'{SATZ}75,50 EUR.' in vorschau(html)
    assert html.count(PRAEFIX) == 1
    text = pdf(client, v1)
    assert f'{SATZ}75,50 EUR.' in text
    assert text.index(PRAEFIX) < text.index('Kostenart') and text.index(PRAEFIX) < text.index('Abrechnungszeitraum:')
    assert text.index('IBAN') < text.index(PRAEFIX)
    assert PRAEFIX not in pdf(client, v2)
    assert PRAEFIX not in einzel_seite(client, v2)


def test_wirkt_auf_immobilienseite_und_umgekehrt(client):
    iid, (v1, v2) = aufbau(client)
    speichern(client, v1, betrag='75,50')
    uebersicht = ' '.join(re.sub(r'<[^>]+>', ' ', client.get(f'/immobilien/{iid}/abrechnung?jahr=2025')
                                 .get_data(as_text=True)).split())
    assert f'{SATZ}75,50 EUR.' in uebersicht
    immobilie_speichern(client, iid, {'neue_vorauszahlung': '1', f'betrag-{v1}': '80,00', f'betrag-{v2}': '90,00'})
    assert f'{SATZ}80,00 EUR.' in pdf(client, v1) and f'{SATZ}90,00 EUR.' in pdf(client, v2)
    assert re.search(r'id="neue-vorauszahlung-betrag"[^>]*value="80,00"', einzel_seite(client, v1))


def test_kein_satz_ohne_haken_oder_bei_gleichem_betrag(client):
    iid, (v1, v2) = aufbau(client)
    speichern(client, v1, aktiv=False, betrag='75,50')
    assert PRAEFIX not in einzel_seite(client, v1) and PRAEFIX not in pdf(client, v1)
    speichern(client, v1, aktiv=True, betrag='50,00')
    assert PRAEFIX not in einzel_seite(client, v1) and PRAEFIX not in pdf(client, v1)
    speichern(client, v1, aktiv=True, betrag='50,01')
    assert f'{SATZ}50,01 EUR.' in pdf(client, v1)


def test_ungueltiger_betrag_und_csrf(client):
    iid, (v1, v2) = aufbau(client)
    speichern(client, v1, betrag='abc')
    assert PRAEFIX not in pdf(client, v1)
    r = client.post(f'/vertraege/{v1}/abrechnung/neue-vorauszahlung', data={'neue_vorauszahlung': '1'})
    assert r.status_code == 400
    assert PRAEFIX not in pdf(client, v1)


def test_festgeschriebene_abrechnung(client):
    iid, (v1, v2) = aufbau(client)
    post(client, f'/immobilien/{iid}/abrechnung/festschreiben', {'jahr': '2025'},
         form_path=f'/immobilien/{iid}/abrechnung?jahr=2025')
    speichern(client, v1, betrag='75,50')
    html = einzel_seite(client, v1)
    assert 'Festgeschrieben' in html and f'{SATZ}75,50 EUR.' in vorschau(html)
    text = pdf(client, v1)
    assert 'Festgeschrieben' in text and f'{SATZ}75,50 EUR.' in text
    assert text.index(PRAEFIX) < text.index('Kostenart')
