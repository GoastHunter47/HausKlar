import sqlite3

import pytest

from app import db as appdb
from app.abrechnung import berechne
from app.umlage_beschreibung import STANDARDTEXTE
from tests.test_abrechnung import ARTEN, aufbau, einheit, vertrag
from tests.test_app import make_immobilie, post
from tests.test_belege import neu, sql
from tests.test_festschreiben import festschreiben

MELDUNG = 'Der Verbrauchsanteil muss eine ganze Zahl zwischen 0 und 100 % sein.'


def url(iid):
    return f'/immobilien/{iid}/umlageschluessel'


def kostenart_anlegen(client, iid, name):
    return post(client, f'/immobilien/{iid}/umlageschluessel/kostenarten', {'kostenart_name': name},
                form_path=url(iid))


def seite(client, pfad):
    return client.get(pfad).get_data(as_text=True)


# --- Eigene Kostenarten ---

def test_kostenart_anlegen_erscheint_in_tabelle_und_beleg_formular(client):
    iid = aufbau(client)
    r = kostenart_anlegen(client, iid, 'Winterdienst')
    assert r.status_code == 302 and r.headers['Location'].endswith(url(iid))
    ka = sql(client.application, 'SELECT id, immobilie_id, name FROM eigene_kostenart')
    assert ka == [(1, iid, 'Winterdienst')]
    html = seite(client, url(iid))
    assert 'id="neue-kostenart"' in html and 'id="kostenart_name"' in html and 'id="kostenart-anlegen"' in html
    assert 'id="schluessel-ka-1"' in html and 'Winterdienst' in html
    assert html.index('id="schluessel-sonstige_bk"') < html.index('id="schluessel-ka-1"')
    form = seite(client, f'/immobilien/{iid}/belege/neu')
    assert '<option value="ka-1">Winterdienst</option>' in form


def test_eigene_kostenart_im_beleg_liste_und_abrechnung(client):
    iid = aufbau(client)
    kostenart_anlegen(client, iid, 'Winterdienst')
    assert neu(client, iid, kostenart='ka-1', betrag='200,00').status_code == 302
    assert 'Winterdienst' in seite(client, f'/immobilien/{iid}/belege?jahr=2026')
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Winterdienst' in html and 'Guthaben 480,00 €' in html  # 60 % von 1.200 € Kosten = 720 €, Vorauszahlung 1.200 €


def test_eigene_kostenart_nur_in_eigener_immobilie(client):
    iid = aufbau(client)
    zweite = make_immobilie(client, bezeichnung='Haus B')
    kostenart_anlegen(client, iid, 'Winterdienst')
    assert 'ka-1' not in seite(client, f'/immobilien/{zweite}/belege/neu')
    assert 'Winterdienst' not in seite(client, url(zweite))
    r = neu(client, zweite, kostenart='ka-1')
    assert r.status_code == 400 and 'Bitte eine Kostenart auswählen.' in r.get_data(as_text=True)


@pytest.mark.parametrize('name', ['Gartenpflege', 'gartenpflege', 'HAUSWART', 'Winterdienst', 'winterDIENST'])
def test_kostenart_dublette_abgelehnt(client, name):
    iid = aufbau(client)
    assert kostenart_anlegen(client, iid, 'Winterdienst').status_code == 302
    r = kostenart_anlegen(client, iid, name)
    assert r.status_code == 400 and 'gibt es bereits' in r.get_data(as_text=True)
    assert sql(client.application, 'SELECT COUNT(*) FROM eigene_kostenart') == [(1,)]


@pytest.mark.parametrize('name', ['', '   ', 'x' * 61])
def test_kostenart_name_laenge(client, name):
    iid = aufbau(client)
    assert kostenart_anlegen(client, iid, name).status_code == 400
    assert sql(client.application, 'SELECT COUNT(*) FROM eigene_kostenart') == [(0,)]


def test_kostenart_name_grenzen_gueltig(client):
    iid = aufbau(client)
    assert kostenart_anlegen(client, iid, 'x' * 60).status_code == 302
    zweite = make_immobilie(client, bezeichnung='Haus B')
    assert kostenart_anlegen(client, zweite, 'x' * 60).status_code == 302  # gleicher Name in anderer Immobilie


def test_kostenart_anlegen_csrf_und_archiv(client):
    iid = aufbau(client)
    assert client.post(f'/immobilien/{iid}/umlageschluessel/kostenarten',
                       data={'kostenart_name': 'Winterdienst'}).status_code == 400
    assert client.get(f'/immobilien/{iid}/umlageschluessel/kostenarten').status_code == 405
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute("UPDATE immobilie SET archiviert_am = '2026-06-01'")
    assert 'id="neue-kostenart"' not in seite(client, url(iid))
    assert kostenart_anlegen(client, iid, 'Winterdienst').status_code == 409


# --- Verbrauchsanteil ---

@pytest.mark.parametrize('anteil', ['0', '55', '100'])
def test_verbrauchsanteil_gueltig(client, anteil):
    iid = aufbau(client)
    r = post(client, url(iid), {'schluessel_heizung': 'verbrauch', 'anteil_heizung': anteil})
    assert r.status_code == 302
    assert sql(client.application, "SELECT verbrauchsanteil FROM umlageschluessel WHERE kostenart = 'heizung'") \
        == [(int(anteil),)]
    html = seite(client, url(iid))
    assert f'name="anteil_heizung" inputmode="numeric" autocomplete="off" value="{anteil}"' in html


@pytest.mark.parametrize('anteil', ['-1', '101', '12,5', '12.5', 'abc', ''])
def test_verbrauchsanteil_ungueltig(client, anteil):
    iid = aufbau(client)
    r = post(client, url(iid), {'schluessel_heizung': 'verbrauch', 'anteil_heizung': anteil})
    assert r.status_code == 400 and MELDUNG in r.get_data(as_text=True)
    assert 'id="anteil-heizung"' in r.get_data(as_text=True)
    assert sql(client.application, 'SELECT COUNT(*) FROM umlageschluessel') == [(0,)]


def test_anteil_feld_nur_bei_verbrauch_sichtbar(client):
    iid = aufbau(client)
    html = seite(client, url(iid))
    assert '<div class="anteil-feld" hidden>' in html and 'select id="anteil-' not in html
    post(client, url(iid), {'schluessel_heizung': 'verbrauch'})
    html = seite(client, url(iid))
    zeile = html[html.index('<td data-label="Verbrauchsanteil">', html.index('schluessel-heizung')):]
    assert zeile.startswith('<td data-label="Verbrauchsanteil"><div class="anteil-feld"><label')
    assert 'value="70"' in zeile[:400]
    assert 'umlage.js' in html


def test_anteil_nur_bei_verbrauch_gespeichert(client):
    iid = aufbau(client)
    r = post(client, url(iid), {'schluessel_heizung': 'personen', 'anteil_heizung': '55'})
    assert r.status_code == 302
    assert sql(client.application, "SELECT schluessel, verbrauchsanteil FROM umlageschluessel") == [('personen', None)]
    post(client, url(iid), {'schluessel_heizung': 'verbrauch', 'anteil_heizung': '55'})
    assert sql(client.application, "SELECT schluessel, verbrauchsanteil FROM umlageschluessel") == [('verbrauch', 55)]
    post(client, url(iid), {'schluessel_heizung': 'einheiten', 'anteil_heizung': '55'})
    assert sql(client.application, "SELECT schluessel, verbrauchsanteil FROM umlageschluessel") == [('einheiten', None)]


def test_anteil_ausserhalb_bei_anderem_schluessel_stoert_nicht(client):
    iid = aufbau(client)
    assert post(client, url(iid), {'schluessel_heizung': 'personen', 'anteil_heizung': '500'}).status_code == 302


def test_umlage_js_ohne_inline_skript(client):
    iid = aufbau(client)
    html = seite(client, url(iid))
    assert '<script src="/static/umlage.js" defer></script>' in html and '<script>' not in html
    js = client.get('/static/umlage.js').get_data(as_text=True)
    assert "select[id^=schluessel-]" in js and 'anteil-feld' in js


# --- Individuelle Zuweisung ---

def test_individuell_fuer_jede_umlagefaehige_kostenart_waehlbar(client):
    iid = aufbau(client)
    kostenart_anlegen(client, iid, 'Winterdienst')
    html = seite(client, url(iid))
    assert html.count('<option value="individuell"') == len(ARTEN) + 1
    assert 'Individuelle Zuweisung' in html and 'id="erlaeuterung-garten"' in html
    daten = {f'schluessel_{k}': 'individuell' for k, _ in ARTEN} | {'schluessel_ka-1': 'individuell'}
    assert post(client, url(iid), daten).status_code == 302
    assert sql(client.application, "SELECT COUNT(*) FROM umlageschluessel WHERE schluessel = 'individuell'") \
        == [(len(ARTEN) + 1,)]
    html = seite(client, url(iid))
    assert html.count('Direkte Kostenweitergabe') == len(ARTEN) + 1


def test_individuell_beschreibung_standardtext(client):
    assert STANDARDTEXTE['individuell'] == ('Direkte Kostenweitergabe: Der Betrag eines Belegs wird vollständig der '
                                            'beim Beleg gewählten Wohneinheit zugeordnet.')


def rechne(vertraege, belege, art='garten', einheiten=None):
    return berechne(2026, einheiten or [einheit(1, 60), einheit(2, 40)], vertraege, belege, {art: 'individuell'}, ARTEN)


def ib(betrag, we, datum, art='garten'):
    return {'kostenart': art, 'betrag_cent': betrag, 'wohneinheit_id': we, 'datum': datum}


def test_individuell_vollstaendig_an_mietverhaeltnis_der_einheit():
    r = rechne([vertrag(1, 1), vertrag(2, 2)], [ib(10000, 1, '2026-03-01'), ib(2500, 2, '2026-04-01')])
    assert [v['anteil_cent'] for v in r['vertraege']] == [10000, 2500]
    assert r['leerstand_cent'] == 0 and r['fehler'] is None
    assert r['vertraege'][0]['positionen'][0]['schluessel'] == 'individuell'


def test_individuell_mietverhaeltnis_am_belegdatum():
    vs = [vertrag(1, 1, ende='2026-06-30'), vertrag(2, 1, beginn='2026-07-01')]
    r = rechne(vs, [ib(1000, 1, '2026-06-30'), ib(2000, 1, '2026-07-01'), ib(300, 1, '2026-12-31')])
    assert [v['anteil_cent'] for v in r['vertraege']] == [1000, 2300] and r['leerstand_cent'] == 0


def test_individuell_ohne_zeitanteil():
    r = rechne([vertrag(1, 1, beginn='2026-12-01')], [ib(36500, 1, '2026-12-15')])
    assert r['vertraege'][0]['anteil_cent'] == 36500


def test_individuell_leerstand_traegt_vermieter():
    vs = [vertrag(1, 1, beginn='2026-07-01')]
    r = rechne(vs, [ib(1000, 1, '2026-03-01'), ib(500, 1, '2026-08-01'), ib(700, 2, '2026-08-01')])
    assert r['vertraege'][0]['anteil_cent'] == 500 and r['leerstand_cent'] == 1700
    assert r['gesamt_cent'] == 2200


def test_individuell_beleg_ohne_wohneinheit_ist_fehler():
    r = rechne([vertrag(1, 1)], [ib(1000, 1, '2026-03-01'), ib(500, None, '2026-03-02')])
    assert r['fehler'] == ['Gartenpflege: Beleg ohne Wohneinheit bei Individueller Zuweisung']
    assert r['fehler_art'] == 'individuell'


def test_individuell_andere_schluessel_unveraendert():
    r = berechne(2026, [einheit(1, 60), einheit(2, 40)], [vertrag(1, 1), vertrag(2, 2)],
                 [{'kostenart': 'garten', 'betrag_cent': 10000, 'wohneinheit_id': None, 'datum': '2026-03-01'}],
                 {'garten': 'einheiten'}, ARTEN)
    assert [v['anteil_cent'] for v in r['vertraege']] == [5000, 5000]


def test_individuell_web_abrechnung_und_festschreiben(client):
    iid = aufbau(client)
    post(client, url(iid), {'schluessel_garten': 'individuell'})
    neu(client, iid, kostenart='garten', betrag='300,00', wohneinheit='')
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Beleg ohne Wohneinheit bei Individueller Zuweisung' in html
    assert festschreiben(client, iid).status_code in (400, 409)
    assert sql(client.application, 'SELECT COUNT(*) FROM nk_abrechnung') == [(0,)]
    e1 = sql(client.application, 'SELECT id FROM wohneinheit ORDER BY id')[0][0]
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute('UPDATE beleg SET wohneinheit_id = ? WHERE kostenart = ?', (e1, 'garten'))
    html = seite(client, f'/immobilien/{iid}/abrechnung?jahr=2026')
    assert 'Individuelle Zuweisung' in html and 'Beleg ohne Wohneinheit' not in html
    assert 'Guthaben' in html


def test_migration_eigene_kostenart_idempotent(tmp_path):
    pfad = tmp_path / 'm.db'
    for _ in range(2):
        appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        spalten = [r[1] for r in db.execute('PRAGMA table_info(eigene_kostenart)')]
    assert spalten == ['id', 'immobilie_id', 'name', 'erstellt_am']
