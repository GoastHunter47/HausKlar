import re
import sqlite3

from app.beleganteile import anteile_je_einheit
from tests.test_app import make_einheit, make_immobilie
from tests.test_belege import neu

EINHEITEN = [{'id': 1, 'wohnflaeche': 60, 'mea': 30}, {'id': 2, 'wohnflaeche': 40, 'mea': 70}]
BELEG = {'betrag_cent': 100000, 'wohneinheit_id': None}


def anteile(schluessel='wohnflaeche', umlage=True, beleg=BELEG, **extra):
    return anteile_je_einheit(beleg, EINHEITEN, umlage, schluessel, **extra)


def test_wohnflaeche_60_40():
    assert anteile() == {1: '600,00 €', 2: '400,00 €'}


def test_wohnflaeche_weg_nutzt_gesamtwohnflaeche():
    assert anteile(gesamt_wohnflaeche=200, ist_weg=True) == {1: '300,00 €', 2: '200,00 €'}


def test_einheiten_mea_individuell_verbrauch():
    assert anteile('einheiten') == {1: '500,00 €', 2: '500,00 €'}
    assert anteile('mea', ist_weg=True) == {1: '300,00 €', 2: '700,00 €'}
    assert anteile('mea', ist_weg=False) == {1: '600,00 €', 2: '400,00 €'}
    assert anteile('individuell', beleg={**BELEG, 'wohneinheit_id': 2}) == {1: '0,00 €', 2: '1.000,00 €'}
    assert anteile('verbrauch') == {1: 'nach Verbrauch', 2: 'nach Verbrauch'}


def test_eigener_schluessel_und_nicht_umlagefaehig():
    eigene = {'eigen-1': {'anteile': {1: 1, 2: 3}}}
    assert anteile('eigen-1', eigene=eigene) == {1: '250,00 €', 2: '750,00 €'}
    assert anteile(umlage=False) == {1: '–', 2: '–'}


def test_rundung_kaufmaennisch_ohne_verteilung():
    r = anteile_je_einheit({'betrag_cent': 100, 'wohneinheit_id': None}, [{'id': i, 'wohnflaeche': 1, 'mea': 0} for i in range(3)],
                           True, 'einheiten')
    assert set(r.values()) == {'0,33 €'}
    r = anteile_je_einheit({'betrag_cent': 5, 'wohneinheit_id': None}, EINHEITEN[:1] * 1 + [{'id': 2, 'wohnflaeche': 1, 'mea': 0}],
                           True, 'einheiten')
    assert set(r.values()) == {'0,03 €'}


def aufbau(client):
    iid = make_immobilie(client)
    make_einheit(client, iid, einheit_bezeichnung='Wohnung A', wohnflaeche='60')
    make_einheit(client, iid, einheit_bezeichnung='Wohnung B', wohnflaeche='40')
    neu(client, iid, abrechnungsjahr='2025', datum='2025-03-01', betrag='1000,00', lieferant='Stadtkasse Musterstadt')
    return iid


def test_belegliste_anteile_und_beschriftung(client):
    iid = aufbau(client)
    html = client.get(f'/immobilien/{iid}/belege?jahr=2025').get_data(as_text=True)
    assert 'Rechnungssteller' in html and 'Lieferant' not in html
    assert re.findall(r'<td class="anteil-einheit"[^>]*>([^<]*)</td>', html) == ['600,00 €', '400,00 €']
    assert '<th class="anteil-kopf">Wohnung A</th>' in html and 'Wohnung B</th>' in html
    assert 'class="betrag" data-label="Betrag">1.000,00 €' in html
    assert 'white-space:nowrap' in client.get('/static/style.css').get_data(as_text=True).replace(' ', '')


def test_archivierte_einheit_ohne_spalte(client):
    iid = aufbau(client)
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        db.execute("UPDATE wohneinheit SET archiviert_am = '2025-06-01' WHERE bezeichnung = 'Wohnung B'")
    html = client.get(f'/immobilien/{iid}/belege?jahr=2025').get_data(as_text=True)
    assert 'Wohnung B' not in html and html.count('class="anteil-einheit"') == 1


def test_beleg_formular_rechnungssteller(client):
    iid = aufbau(client)
    html = client.get(f'/immobilien/{iid}/belege/neu').get_data(as_text=True)
    assert '<label for="lieferant">Rechnungssteller</label>' in html and 'Lieferant' not in html
    assert 'id="lieferant"' in html


def test_gesamt_mea_nur_einmal(client):
    iid = make_immobilie(client, weg='1', gesamt_wohnflaeche='100')
    html = client.get(f'/immobilien/{iid}').get_data(as_text=True)
    weg = html.split('id="weg-angaben"')[1].split('</dl>')[0]
    assert weg.count('Gesamt-MEA') == 1 and 'Gesamt-MEA: 100 %' in weg
