"""Monatszahlung im Mietkonto bestätigen (10a)."""
import re
import sqlite3

from app.mietkonto import ist_vorauszahlung
from tests.test_app import make_einheit, make_immobilie, post
from tests.test_mietkonto import kapp, kclient, vertrag, zahle  # noqa: F401


def sql(client, query, *args):
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute(query, args).fetchall()


def zahlungen(client):
    return sql(client, 'SELECT datum, betrag_cent, notiz FROM zahlung ORDER BY id')


def buchen(client, vid, **felder):
    return post(client, f'/vertraege/{vid}/konto/bestaetigen', felder, form_path='/')


def test_einzelbestaetigung_bucht_offenen_betrag(kclient):
    vid = vertrag(kclient, ende=None)  # ab 01.01.2026, HEUTE 04.12.2026: 12 offene Monate à 600 €
    html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert 'id="alle-bestaetigen"' in html and 'Rückstand' in html
    assert len(re.findall(r'id="monat-bestaetigen"', html)) == 1
    assert re.search(r'id="monat-2026-01">.*?id="monat-bestaetigen"', html, re.S)
    seite = kclient.get(f'/vertraege/{vid}/konto/bestaetigen?monat=2026-01').get_data(as_text=True)
    assert 'Zahlung für 01/2026 über 600,00 € mit Datum 01.01.2026 buchen?' in seite
    assert 'id="bestaetigung-buchen"' in seite and 'id="bestaetigung-abbrechen"' in seite
    assert zahlungen(kclient) == []
    r = buchen(kclient, vid, monat='2026-01')
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/vertraege/{vid}/konto')
    assert zahlungen(kclient) == [('2026-01-01', 60000, 'Monat 01/2026 bestätigt')]
    html = kclient.get(r.headers['Location']).get_data(as_text=True)
    assert 'id="bestaetigung-meldung"' in html and 'Zahlung für 01/2026 über 600,00 € gebucht.' in html
    assert re.search(r'id="monat-2026-02">.*?id="monat-bestaetigen"', html, re.S)
    assert 'Rückstand: 6.600,00 €' in html


def test_keine_doppelbuchung_und_nur_aeltester_monat(kclient):
    vid = vertrag(kclient, ende=None)
    assert buchen(kclient, vid, monat='2026-01').status_code == 302
    r = buchen(kclient, vid, monat='2026-01')  # erneutes Absenden
    assert r.status_code == 400 and 'id="fehler"' in r.get_data(as_text=True)
    assert buchen(kclient, vid, monat='2026-05').status_code == 400
    assert buchen(kclient, vid, monat='quatsch').status_code == 400
    assert kclient.get(f'/vertraege/{vid}/konto/bestaetigen?monat=2026-01').status_code == 400
    assert len(zahlungen(kclient)) == 1


def test_teilzahlung_nur_rest_und_vertragsbeginn(kclient):
    vid = vertrag(kclient, beginn='2026-01-16', ende=None, kaltmiete='310', nk_vorauszahlung='0')
    zahle(kclient, vid, '2026-01-20', '100,00')
    assert buchen(kclient, vid, monat='2026-01').status_code == 302
    datum, cent, notiz = zahlungen(kclient)[1]
    assert datum == '2026-01-16' and notiz == 'Monat 01/2026 bestätigt'
    assert cent == 16 * 31000 // 31 - 10000  # 160,00 € Soll für 16 Tage − 100,00 € gezahlt


def test_alle_bis_heute_und_ausgeglichen(kclient):
    vid = vertrag(kclient, ende=None)
    zahle(kclient, vid, '2026-01-01', '200,00')
    seite = kclient.get(f'/vertraege/{vid}/konto/bestaetigen?alle=1').get_data(as_text=True)
    assert '12 Monate (01/2026 bis 12/2026) über insgesamt 7.000,00 € buchen?' in seite
    r = buchen(kclient, vid, alle='1')
    assert r.status_code == 302
    z = zahlungen(kclient)
    assert len(z) == 13 and z[1] == ('2026-01-01', 40000, 'Monat 01/2026 bestätigt')
    assert z[-1] == ('2026-12-01', 60000, 'Monat 12/2026 bestätigt')
    html = kclient.get(r.headers['Location']).get_data(as_text=True)
    assert '12 Zahlungen über insgesamt 7.000,00 € gebucht.' in html
    assert re.search(r'id="konto-saldo"[^>]*>Ausgeglichen', html)
    assert 'id="monat-bestaetigen"' not in html and 'id="alle-bestaetigen"' not in html
    assert buchen(kclient, vid, alle='1').status_code == 400 and len(zahlungen(kclient)) == 13


def test_alle_bis_vertragsende(kclient):
    vid = vertrag(kclient)  # 01.01.–31.03.2026
    assert buchen(kclient, vid, alle='1').status_code == 302
    assert [z[0] for z in zahlungen(kclient)] == ['2026-01-01', '2026-02-01', '2026-03-01']


def test_guthaben_ausgeglichen_kein_knopf(kclient):
    vid = vertrag(kclient)
    zahle(kclient, vid, '2026-01-01', '2000,00')
    html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert 'Guthaben' in html and 'bestaetigen' not in html.replace('/konto/bestaetigen', '')
    assert 'id="alle-bestaetigen"' not in html and 'id="monat-bestaetigen"' not in html


def test_geaenderte_nk_vorauszahlung(kclient):
    vid = vertrag(kclient, ende=None)
    with sqlite3.connect(kclient.application.config['DATABASE']) as db:
        db.execute('INSERT INTO nk_vorauszahlung_aenderung(vertrag_id, gueltig_ab, betrag_cent, erstellt_am) '
                   "VALUES (?, '2026-02-01', 15000, '2026-01-01')", (vid,))
    buchen(kclient, vid, monat='2026-01')
    assert buchen(kclient, vid, monat='2026-02').status_code == 302
    assert zahlungen(kclient)[1][1] == 65000


def test_archiviert_409(kclient):
    vid = vertrag(kclient, ende=None)
    for tabelle in ('mieter', 'wohneinheit', 'immobilie'):
        with sqlite3.connect(kclient.application.config['DATABASE']) as db:
            db.execute(f"UPDATE {tabelle} SET archiviert_am = '2026-06-01'")
        assert kclient.get(f'/vertraege/{vid}/konto/bestaetigen?monat=2026-01').status_code == 409
        assert buchen(kclient, vid, monat='2026-01').status_code == 409
        html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
        assert 'id="monat-bestaetigen"' not in html and 'id="alle-bestaetigen"' not in html
        assert 'id="op-bestaetigen-' not in kclient.get('/offene-posten').get_data(as_text=True)
        with sqlite3.connect(kclient.application.config['DATABASE']) as db:
            db.execute(f'UPDATE {tabelle} SET archiviert_am = NULL')
    assert zahlungen(kclient) == []


def test_ohne_csrf_abgelehnt(kclient):
    vid = vertrag(kclient, ende=None)
    r = kclient.post(f'/vertraege/{vid}/konto/bestaetigen', data={'monat': '2026-01'})
    assert r.status_code in (400, 403) and zahlungen(kclient) == []


def test_offene_posten_weiterleitung(kclient):
    vid = vertrag(kclient, ende=None)
    html = kclient.get('/offene-posten').get_data(as_text=True)
    assert f'id="op-bestaetigen-{vid}"' in html and 'zurueck=offene-posten' in html
    url = f'/vertraege/{vid}/konto/bestaetigen?monat=2026-01&zurueck=offene-posten'
    seite = kclient.get(url).get_data(as_text=True)
    assert 'name="zurueck" value="offene-posten"' in seite and 'href="/offene-posten"' in seite
    r = post(kclient, f'/vertraege/{vid}/konto/bestaetigen', {'monat': '2026-01', 'zurueck': 'offene-posten'},
             form_path=url)
    assert r.headers['Location'].endswith('/offene-posten')
    assert 'Zahlung für 01/2026 über 600,00 € gebucht.' in kclient.get('/offene-posten').get_data(as_text=True)
    r = post(kclient, f'/vertraege/{vid}/konto/bestaetigen', {'monat': '2026-02', 'zurueck': 'http://evil.example/'},
             form_path=url)
    assert r.headers['Location'].endswith(f'/vertraege/{vid}/konto')


def test_gebuchte_zahlungen_wirken_auf_ist_vorauszahlung_und_sind_bearbeitbar(kclient):
    vid = vertrag(kclient, ende=None)
    buchen(kclient, vid, alle='1')
    rows = sql(kclient, 'SELECT id, datum, betrag_cent FROM zahlung')
    zl = [{'id': i, 'datum': d, 'betrag_cent': c} for i, d, c in rows]
    from datetime import date
    assert ist_vorauszahlung(2026, '2026-01-01', None, 50000, 10000, zl, date(2026, 12, 4)) == 12 * 10000
    zid = rows[0][0]
    assert kclient.get(f'/zahlungen/{zid}/bearbeiten').status_code == 200
    assert 'Monat 01/2026 bestätigt' in kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
