import re
import sqlite3

from app import create_app
from app.abrechnung import berechne, kostentabelle, mietertage
from tests.test_abrechnung import ARTEN, beleg, einheit, vertrag
from tests.test_app import make_einheit, make_immobilie, post, token
from tests.test_belege import beleg_daten, neu, sql
from tests.test_vermieter import pdf_text


def tabelle(r, i=0):
    return {p['kostenart']: p for p in r['vertraege'][i]['positionen']}


def rechne(es, vs, bs, schluessel=None, jahr=2025):
    return berechne(jahr, es, vs, bs, schluessel or {}, ARTEN)


def test_mietertage():
    assert mietertage('2024-01-01', None, 2025) == (365, 365)
    assert mietertage('2025-07-01', None, 2025) == (184, 365)
    assert mietertage('2023-05-05', '2025-12-31', 2024) == (366, 366)
    assert mietertage('2025-03-10', '2025-03-10', 2025) == (1, 365)
    assert mietertage('2025-02-01', '2025-04-30', 2025) == (89, 365)
    assert mietertage('2026-01-01', None, 2025) == (0, 365)


def test_formel_wohnflaeche_ab_juli():
    r = rechne([einheit(1, 60), einheit(2, 40)], [vertrag(1, 1, beginn='2025-07-01')], [beleg(100000)])
    p = tabelle(r)['grundsteuer']
    assert p['betrag_cent'] == 30247 and r['vertraege'][0]['tage'] == 184
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit']) == ('100,00', '60,00', 'm²')


def test_einheiten_und_mea():
    es = [einheit(1, 60, mea=30), einheit(2, 40, mea=70)]
    p = tabelle(rechne(es, [vertrag(1, 1, beginn='2025-01-01')], [beleg(100000)], {'grundsteuer': 'einheiten'}))['grundsteuer']
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit'], p['betrag_cent']) == ('2', '1', 'Einheiten', 50000)
    p = tabelle(rechne(es, [vertrag(1, 1, beginn='2025-07-01')], [beleg(100000)], {'grundsteuer': 'mea'}))['grundsteuer']
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit']) == ('100', '30', '%')
    assert p['betrag_cent'] == 15123  # 1000 × 0,3 × 184/365


def test_schaltjahr_tagesgenau():
    r = rechne([einheit(1)], [vertrag(1, 1, beginn='2024-07-02')], [beleg(36600)], jahr=2024)
    assert tabelle(r)['grundsteuer']['betrag_cent'] == 18300


def test_individuelle_zuweisung_ohne_zeitanteil():
    es = [einheit(1, 60), einheit(2, 40)]
    r = berechne(2025, es, [vertrag(1, 1, beginn='2025-07-01')],
                 [dict(beleg(50000, we=1), datum='2025-08-01')], {'grundsteuer': 'individuell'}, ARTEN)
    p = tabelle(r)['grundsteuer']
    assert p['betrag_cent'] == 50000
    assert (p['gesamtwert'], p['wert_mieter'], p['masseinheit']) == ('', '', '')


def test_kostentabelle_summen_und_bemerkung():
    r = rechne([einheit(1, 60), einheit(2, 40)], [vertrag(1, 1, beginn='2025-07-01')],
               [beleg(100000), beleg(20000, art='wasser')], {'wasser': 'einheiten'})
    t = kostentabelle(r['vertraege'][0], {'wohnflaeche': 'Wohnfläche', 'einheiten': 'Einheiten'},
                      {'grundsteuer': 'Bescheid'})
    assert [z['kostenart'] for z in t['zeilen']] == ['grundsteuer', 'wasser']
    assert t['zeilen'][0]['bemerkung'] == 'Bescheid' and t['zeilen'][1]['bemerkung'] == ''
    assert t['summe_gesamt_cent'] == 120000
    assert t['summe_kosten_cent'] == r['vertraege'][0]['anteil_cent'] == 30247 + 5041


# --- Web ---

def aufbau(client):
    iid = make_immobilie(client)
    e1 = make_einheit(client, iid, einheit_bezeichnung='Wohnung A', wohnflaeche='60')
    make_einheit(client, iid, einheit_bezeichnung='Wohnung B', wohnflaeche='40')
    r = post(client, f'/einheiten/{e1}/vertraege/neu',
             {'vorname': 'Max', 'nachname': 'Musterfrau', 'beginn': '2025-07-01', 'kaltmiete': '500,00',
              'nk_vorauszahlung': '50,00', 'personen': '1'})
    vid = int(r.headers['Location'].rsplit('/', 1)[1])
    neu(client, iid, abrechnungsjahr='2025', datum='2025-03-01', betrag='1000,00')
    return iid, vid


def seite(client, vid):
    return client.get(f'/vertraege/{vid}/abrechnung?jahr=2025').get_data(as_text=True)


def test_seite_tabelle_summe_und_tage(client):
    iid, vid = aufbau(client)
    html = seite(client, vid)
    kopf = re.search(r'<table id="abrechnung-kosten">.*?</thead>', html, re.S).group(0)
    spalten = re.findall(r'<th>(.*?)</th>', kopf)
    assert spalten == ['Kostenart', 'Gesamt', 'Verteilerschlüssel', 'Gesamtwert', 'Wert Mieter', 'Einheit',
                       'Kosten Mieter', 'Bemerkung']
    assert 'class="kostenzeile" data-kostenart="grundsteuer"' in html
    assert 'id="summe-kosten-mieter">302,47 €' in html and 'id="summe-gesamt">1.000,00 €' in html
    assert 'id="abrechnungstage">Abrechnungszeitraum: 01.07.2025 – 31.12.2025, Abrechnungstage: 184 von 365' in html
    assert '100,00' in html and '60,00' in html and 'HausKlar 1.23.1' in html
    assert 'id="ergebnis"' in html


def test_bemerkung_speichern_aendern_loeschen(client):
    iid, vid = aufbau(client)
    pfad = f'/vertraege/{vid}/abrechnung/bemerkungen?jahr=2025'
    form = f'/vertraege/{vid}/abrechnung?jahr=2025'
    r = post(client, pfad, {'bemerkung-grundsteuer': ' Bescheid 2025 '}, form_path=form)
    assert r.status_code == 302 and r.headers['Location'].endswith(form)
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'Bemerkungen gespeichert.' in html and 'value="Bescheid 2025"' in html
    post(client, pfad, {'bemerkung-grundsteuer': 'Neu'}, form_path=form)
    assert sql(client.application, 'SELECT kostenart, text FROM abrechnung_bemerkung') == [('grundsteuer', 'Neu')]
    post(client, pfad, {'bemerkung-grundsteuer': ''}, form_path=form)
    assert sql(client.application, 'SELECT COUNT(*) FROM abrechnung_bemerkung') == [(0,)]


def test_bemerkung_validierung_und_csrf(client):
    iid, vid = aufbau(client)
    pfad = f'/vertraege/{vid}/abrechnung/bemerkungen?jahr=2025'
    assert client.post(pfad, data={'bemerkung-grundsteuer': 'x'}).status_code == 400
    r = post(client, pfad, {'bemerkung-grundsteuer': 'x' * 201}, form_path=f'/vertraege/{vid}/abrechnung?jahr=2025')
    assert r.status_code == 400
    assert sql(client.application, 'SELECT COUNT(*) FROM abrechnung_bemerkung') == [(0,)]
    assert client.get(pfad).status_code == 405


def test_pdf_mit_spaltenkoepfen_und_bemerkung(client):
    iid, vid = aufbau(client)
    post(client, f'/vertraege/{vid}/abrechnung/bemerkungen?jahr=2025', {'bemerkung-grundsteuer': 'Bescheid 2025'},
         form_path=f'/vertraege/{vid}/abrechnung?jahr=2025')
    for ziel in ('', '&belege=1'):
        r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2025{ziel}')
        assert r.status_code == 200
        text = pdf_text(r.data)
        for erwartet in ('Kostenart', 'Gesamt', 'Verteilerschlüssel', 'Gesamtwert', 'Wert Mieter', 'Einheit',
                         'Kosten Mieter', 'Bemerkung', 'Bescheid 2025', 'Summe', '302,47 €',
                         'Abrechnungstage: 184 von 365'):
            assert erwartet in text, erwartet


def test_migration_additiv(tmp_path):
    pfad = tmp_path / 'alt.db'
    for _ in range(2):
        create_app({'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad), 'BELEG_DATEIEN': str(tmp_path / 'b')})
    with sqlite3.connect(pfad) as db:
        spalten = [r[1] for r in db.execute('PRAGMA table_info(abrechnung_bemerkung)')]
        assert spalten == ['id', 'vertrag_id', 'jahr', 'kostenart', 'text']
        assert db.execute('SELECT COUNT(*) FROM mietvertrag').fetchone() == (0,)
