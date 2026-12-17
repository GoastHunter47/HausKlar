import re

from tests.test_app import make_einheit, make_immobilie, post
from tests.test_belege import neu
from tests.test_vermieter import pdf_text, speichern as vermieter_speichern

SATZ = 'Ihre neue monatliche Vorauszahlung beträgt ab dem 01.01.2027: '


def aufbau(client):
    iid = make_immobilie(client, bezeichnung='Musterhaus Lindenweg', ort='Musterstadt')
    e1 = make_einheit(client, iid, einheit_bezeichnung='Wohnung A', wohnflaeche='60')
    e2 = make_einheit(client, iid, einheit_bezeichnung='Wohnung B', wohnflaeche='40')
    vids = []
    for einheit, vorname, nachname in ((e1, 'Max', 'Musterfrau'), (e2, 'Erika', 'Mustermann')):
        r = post(client, f'/einheiten/{einheit}/vertraege/neu',
                 {'vorname': vorname, 'nachname': nachname, 'beginn': '2025-01-01', 'kaltmiete': '500,00',
                  'nk_vorauszahlung': '50,00', 'personen': '1'})
        vids.append(int(r.headers['Location'].rsplit('/', 1)[1]))
    neu(client, iid, abrechnungsjahr='2025', datum='2025-03-01', betrag='1000,50')
    vermieter_speichern(client)
    return iid, vids


def speichern(client, iid, daten):
    return post(client, f'/immobilien/{iid}/abrechnung/neue-vorauszahlung', {'jahr': '2025', **daten},
                form_path=f'/immobilien/{iid}/abrechnung?jahr=2025')


def ansichten(client, iid, vids):
    """Abrechnungsansicht, Einzelabrechnungen und PDFs (Text) der Verträge."""
    seiten = {'uebersicht': client.get(f'/immobilien/{iid}/abrechnung?jahr=2025').get_data(as_text=True)}
    for vid in vids:
        seiten[f'einzel{vid}'] = client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').get_data(as_text=True)
        seiten[f'pdf{vid}'] = pdf_text(client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').data)
    return seiten


def test_satz_je_mieter_in_ansicht_einzelabrechnung_und_pdf(client):
    iid, (v1, v2) = aufbau(client)
    r = speichern(client, iid, {'neue_vorauszahlung': '1', f'betrag-{v1}': '75,50', f'betrag-{v2}': '88,00'})
    assert r.status_code == 302
    seiten = ansichten(client, iid, (v1, v2))
    for vid, betrag in ((v1, '75,50'), (v2, '88,00')):
        erwartet = f'{SATZ}{betrag} EUR.'
        assert erwartet in seiten[f'einzel{vid}']
        assert erwartet in seiten[f'pdf{vid}']
        uebersicht = re.sub(r'<[^>]+>', ' ', seiten['uebersicht'])
        assert erwartet in ' '.join(uebersicht.split())
    assert f'{SATZ}88,00 EUR.' not in seiten[f'pdf{v1}']


def test_satz_bei_inaktiver_option_nirgends(client):
    iid, (v1, v2) = aufbau(client)
    speichern(client, iid, {'neue_vorauszahlung': '1', f'betrag-{v1}': '75,50', f'betrag-{v2}': '88,00'})
    speichern(client, iid, {f'betrag-{v1}': '75,50', f'betrag-{v2}': '88,00'})
    for text in ansichten(client, iid, (v1, v2)).values():
        assert 'Ihre neue monatliche Vorauszahlung' not in text
