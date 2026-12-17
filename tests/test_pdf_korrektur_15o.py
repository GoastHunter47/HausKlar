import re

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.units import mm

from tests.test_app import post
from tests.test_belege import neu
from tests.test_neue_vorauszahlung_pdf_15m import SATZ, aufbau, speichern
from tests.test_vermieter import pdf_text, speichern as vermieter_speichern

PRAEFIX = 'Ihre neue monatliche Vorauszahlung'


def pdf_daten(client, vid):
    return client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025').data


def richte_ein(client, v1, v2, iid, b1='75,50', b2='88,00'):
    vermieter_speichern(client)
    speichern(client, iid, {'neue_vorauszahlung': '1', f'betrag-{v1}': b1, f'betrag-{v2}': b2})


def test_gleichheit_ohne_satz_abweichung_mit_satz(client):
    iid, (v1, v2) = aufbau(client)
    richte_ein(client, v1, v2, iid, b1='50,00', b2='88,00')
    einzel1 = client.get(f'/vertraege/{v1}/abrechnung?jahr=2025').get_data(as_text=True)
    uebersicht = re.sub(r'<[^>]+>', ' ', client.get(f'/immobilien/{iid}/abrechnung?jahr=2025').get_data(as_text=True))
    assert PRAEFIX not in einzel1 and PRAEFIX not in pdf_text(pdf_daten(client, v1))
    assert f'{SATZ}50,00 EUR.' not in ' '.join(uebersicht.split())
    assert f'{SATZ}88,00 EUR.' in ' '.join(uebersicht.split())
    assert f'{SATZ}88,00 EUR.' in pdf_text(pdf_daten(client, v2))
    assert f'{SATZ}88,00 EUR.' in client.get(f'/vertraege/{v2}/abrechnung?jahr=2025').get_data(as_text=True)


def test_festgeschrieben_liest_aktuelle_einstellung(client):
    iid, (v1, v2) = aufbau(client)
    richte_ein(client, v1, v2, iid)
    post(client, f'/immobilien/{iid}/abrechnung/festschreiben', {'jahr': '2025'},
         form_path=f'/immobilien/{iid}/abrechnung?jahr=2025')
    assert f'{SATZ}75,50 EUR.' in pdf_text(pdf_daten(client, v1))
    speichern(client, iid, {'neue_vorauszahlung': '1', f'betrag-{v1}': '50,00', f'betrag-{v2}': '90,00'})
    assert PRAEFIX not in pdf_text(pdf_daten(client, v1))
    assert f'{SATZ}90,00 EUR.' in pdf_text(pdf_daten(client, v2))


def test_leerzeile_vor_kontoinhaber(client):
    iid, (v1, v2) = aufbau(client)
    richte_ein(client, v1, v2, iid)
    inhalt = pdf_daten(client, v1).decode('latin-1')

    def unterkante(text):
        m = re.search(r'1 0 0 1 [\d.]+ ([\d.]+) cm\nq\n0 0 0 rg\nBT [^\n]*\(' + re.escape(text), inhalt)
        return float(m.group(1))

    zahlung = unterkante('Bitte \\374berweisen')
    konto = unterkante('Kontoinhaber:')
    iban = unterkante('IBAN:')
    assert zahlung - konto > (konto - iban) + 8


def test_kostentabelle_ausrichtung_und_wortumbruch(client):
    iid, (v1, v2) = aufbau(client)
    neu(client, iid, abrechnungsjahr='2025', datum='2025-04-01', betrag='80,00', kostenart='schornstein')
    richte_ein(client, v1, v2, iid)
    daten = pdf_daten(client, v1)
    assert 'Schornsteinreinigung' in pdf_text(daten)
    inhalt = daten.decode('latin-1')
    breiten = {'Gesamt': 19, 'Verteilerschl\xfcssel': 27, 'Gesamtwert': 16, 'Wert Mieter': 16, 'Einheit': 14,
               'Kosten Mieter': 19}
    for kopf, breite in breiten.items():
        muster = re.escape(kopf).replace('\xfc', r'\\374')
        m = re.search(r'/F2 6\.5 Tf 8 TL ([\d.]+) 0 Td \(' + muster + r'\) Tj', inhalt)
        assert m, kopf
        assert abs(float(m.group(1)) + stringWidth(kopf, 'Helvetica-Bold', 6.5) - (breite * mm - 4)) < 0.05
    assert re.search(r'/F2 6\.5 Tf 8 TL \((Kostenart|Bemerkung)\) Tj', inhalt)
    assert re.search(r'/F2 6\.5 Tf 8 TL 0 0 Td \(Kostenart\)', inhalt) is None


def test_keine_soll_vorauszahlung_im_pdf(client):
    iid, (v1, v2) = aufbau(client)
    richte_ein(client, v1, v2, iid)
    text = pdf_text(pdf_daten(client, v1))
    assert 'Soll' not in text and 'Gezahlte Vorauszahlungen (Ist)' in text
