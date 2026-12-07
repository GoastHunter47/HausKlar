import json
import sqlite3
import re
from datetime import date

from app.mietkonto import ist_vorauszahlung
from tests.test_app import make_einheit, make_immobilie
from tests.test_belege import neu, sql
from tests.test_festschreiben import festschreiben, seite
from tests.test_mietkonto import vertrag, zahle

HEUTE = date(2026, 12, 4)


def z(i, datum, cent):
    return {'id': i, 'datum': datum, 'betrag_cent': cent}


def ist(zahlungen, beginn='2026-01-01', ende=None, kalt=50000, nk=10000, jahr=2026, heute=HEUTE):
    return ist_vorauszahlung(jahr, beginn, ende, kalt, nk, zahlungen, heute)


# --- reine Berechnung ---

def test_voll_bezahlt():
    assert ist([z(1, '2026-01-01', 720000)]) == 120000


def test_unbezahlt():
    assert ist([]) == 0


def test_teilzahlung_anteilig_mit_rundung():
    # Januar: 10001 von 60000 getilgt, NK-Anteil 10001 × 10000 / 60000 = 1666,83 -> 1667
    assert ist([z(1, '2026-01-01', 10001)], heute=date(2026, 1, 15)) == 1667
    # Halbe Cent werden kaufmännisch aufgerundet: 3 × 1 / 6 = 0,5 -> 1
    assert ist([z(1, '2026-01-01', 3)], kalt=5, nk=1, heute=date(2026, 1, 15)) == 1
    # je Monat gerundet: zwei Monate mit je 0,5 -> 2
    assert ist([z(1, '2026-01-01', 9)], kalt=5, nk=1, heute=date(2026, 2, 15)) == 2


def test_ueberzahlung_zaehlt_nicht():
    assert ist([z(1, '2026-01-01', 5000000)]) == 120000
    assert ist([z(1, '2026-01-01', 5000000)], ende='2026-03-31') == 30000


def test_zahlung_im_folgejahr_wird_altem_monat_angerechnet():
    assert ist([z(1, '2027-02-01', 60000)], ende='2026-12-31', heute=date(2027, 3, 1)) == 10000


def test_vertrag_ueber_jahresgrenze_nur_monate_des_jahres():
    zahlungen = [z(1, '2025-11-01', 720000)]  # deckt November 2025 bis Oktober 2026
    assert ist(zahlungen, beginn='2025-11-01') == 100000
    assert ist(zahlungen, beginn='2025-11-01', jahr=2025) == 20000


def test_teilmonat():
    # 16 von 31 Tagen: Soll 24000, davon NK 8000
    kw = {'beginn': '2026-01-16', 'ende': '2026-01-31', 'kalt': 31000, 'nk': 15500}
    assert ist([z(1, '2026-01-16', 24000)], **kw) == 8000
    assert ist([z(1, '2026-01-16', 12000)], **kw) == 4000


def test_soll_null():
    assert ist([z(1, '2026-01-01', 100)], kalt=0, nk=0) == 0


# --- Web ---

def aufbau(client, zahlungen=(('2026-01-03', '600,00'), ('2026-02-05', '450,00'))):
    iid = make_immobilie(client)
    eid = make_einheit(client, iid, wohnflaeche='60')
    vid = vertrag(client, iid, eid, vorname='Erika', nachname='Beispiel')
    neu(client, iid, betrag='730,00', abrechnungsjahr='2026', datum='2026-02-15')
    for datum, betrag in zahlungen:
        assert zahle(client, vid, datum, betrag).status_code == 302
    return iid, vid


def zelle(html, klasse):
    return re.search(rf'class="[^"]*{klasse}[^"]*"[^>]*>([^<]*)<', html).group(1)


def test_ist_in_uebersicht_einzelabrechnung_und_pdf(client):
    iid, vid = aufbau(client)
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Vorauszahlungen Soll' in html and 'Vorauszahlungen Ist' in html
    assert zelle(html, 'vorauszahlung-soll') == '300,00 €' and zelle(html, 'vorauszahlung-ist') == '175,00 €'
    assert zelle(html, 'ergebnis') == 'Nachzahlung 5,00 €'
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')
    assert 'id="summe-vorauszahlungen">300,00 €' in html and 'Summe Vorauszahlungen (Soll)' in html
    assert 'id="summe-vorauszahlungen-ist">175,00 €' in html
    assert 'id="vorauszahlung-fehlt-hinweis">Es fehlen Vorauszahlungen in Höhe von 125,00 €.' in html
    assert 'id="ergebnis" class="betrag">Nachzahlung: 5,00 €' in html
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    assert pdf.status_code == 200
    for text in (b'Gezahlte Vorauszahlungen \\(Ist\\): 175,00 \\200', b'Es fehlen Vorauszahlungen in H\\366he von 125,00 \\200.',
                 b'Nachzahlung: 5,00 \\200'):
        assert text in pdf.data, text
    assert pdf.data == client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026').data


def test_kein_hinweis_ohne_fehlbetrag(client):
    iid, vid = aufbau(client, zahlungen=(('2026-01-03', '1800,00'),))
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')
    assert 'id="summe-vorauszahlungen-ist">300,00 €' in html and 'vorauszahlung-fehlt-hinweis' not in html
    assert 'Guthaben: 120,00 €' in html
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026').data
    assert b'Es fehlen Vorauszahlungen' not in pdf


def test_neue_fassung_speichert_ist_spaetere_zahlung_nur_abweichung(client):
    iid, vid = aufbau(client)
    assert festschreiben(client, iid).status_code == 302
    v = json.loads(sql(client.application, 'SELECT daten FROM nk_abrechnung')[0][0])['vertraege'][0]
    assert (v['vorauszahlung_cent'], v['vorauszahlung_ist_cent'], v['fehlbetrag_cent'], v['saldo_cent']) \
        == (30000, 17500, 12500, 500)
    zahle(client, vid, '2026-04-10', '850,00')
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'abweichung-hinweis' in html and zelle(html, 'vorauszahlung-ist') == '175,00 €'
    assert zelle(html, 'ergebnis') == 'Nachzahlung 5,00 €'
    assert festschreiben(client, iid).status_code == 302
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert zelle(html, 'vorauszahlung-ist') == '300,00 €' and zelle(html, 'ergebnis') == 'Guthaben 120,00 €'
    assert 'abweichung-hinweis' not in html


def test_alte_fassung_ohne_ist_bleibt_anzeigbar(client):
    iid, vid = aufbau(client)
    festschreiben(client, iid)
    (daten,) = [json.loads(r[0]) for r in sql(client.application, 'SELECT daten FROM nk_abrechnung')]
    for v in daten['vertraege']:
        for key in ('vorauszahlung_ist_cent', 'fehlbetrag_cent'):
            del v[key]
        v['saldo_cent'] = v['anteil_cent'] - v['vorauszahlung_cent']
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute('UPDATE nk_abrechnung SET daten = ?', (json.dumps(daten, sort_keys=True),))
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert zelle(html, 'vorauszahlung-soll') == '300,00 €' and zelle(html, 'vorauszahlung-ist') == '–'
    assert zelle(html, 'ergebnis') == 'Guthaben 120,00 €' and 'abweichung-hinweis' in html
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')
    assert 'id="summe-vorauszahlungen-ist">–' in html and 'vorauszahlung-fehlt-hinweis' not in html
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026')
    assert pdf.status_code == 200 and b'Es fehlen Vorauszahlungen' not in pdf.data


def test_mietkonto_summenzeile_bei_guthaben(client):
    iid, vid = aufbau(client, zahlungen=(('2026-01-03', '600,00'), ('2026-02-05', '450,00'),
                                         ('2026-04-10', '850,00')))
    html = seite(client, f'/vertraege/{vid}/konto')
    assert 'Guthaben: 100,00 €' in html
    assert 'id="konto-summe-getilgt"' in html and re.search(r'id="konto-summe-getilgt"[^>]*>1\.800,00 €<', html)
    assert 'Zahlungen insgesamt: <strong id="konto-summe-zahlungen">1.900,00 €</strong>' in html
    assert 'data-label="offen">0,00 €</td></tr></tfoot>' in html


def test_csrf_unveraendert(client):
    iid, vid = aufbau(client)
    assert client.post(f'/immobilien/{iid}/abrechnung/festschreiben', data={'jahr': '2026'}).status_code == 400
    assert client.post(f'/vertraege/{vid}/zahlungen', data={'zahlung_datum': '2026-01-01',
                                                            'zahlung_betrag': '5'}).status_code == 400
    assert client.post(f'/vertraege/{vid}/abrechnung').status_code in (400, 405)


def test_fehlbetrag_hinweis_exakt_ohne_leerzeichen_vor_punkt(client):
    iid, vid = aufbau(client, zahlungen=())
    html = seite(client, f'/vertraege/{vid}/abrechnung?jahr=2026')
    text = re.search(r'id="vorauszahlung-fehlt-hinweis"[^>]*>([^<]*)<', html).group(1)
    assert text.replace('\xa0', ' ') == 'Es fehlen Vorauszahlungen in Höhe von 300,00 €.'
    assert ' .' not in text and '\xa0.' not in text
    pdf = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026').data
    assert b'Es fehlen Vorauszahlungen in H\\366he von 300,00 \\200.' in pdf
    assert b'\\200 .' not in pdf
