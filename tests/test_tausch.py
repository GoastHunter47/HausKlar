import sqlite3

from app import db as appdb
from tests.test_abrechnung import beleg, einheit, rechne, vertrag
from tests.test_app import post
from tests.test_archiv import archivieren
from tests.test_verbrauch import jahr, zaehler
from tests.test_zaehler import ablesung, setup, zaehler_anlegen

OK = {'tausch_datum': '2026-07-01', 'tausch_endstand': '1300', 'tausch_nummer': 'WMZ-1N', 'tausch_startstand': '0'}


def tausche(client, zid, eid, **felder):
    return post(client, f'/zaehler/{zid}/tausch', dict(OK, **felder), form_path=f'/einheiten/{eid}/zaehler')


def alter_zaehler(client):
    iid, eid = setup(client)
    zid = zaehler_anlegen(client, eid, 'waerme', 'WMZ-1')
    assert ablesung(client, zid, '2026-01-01', '1000').status_code == 302
    return iid, eid, zid


def sql(client, query, *args):
    with sqlite3.connect(client.application.config['DATABASE']) as db:
        return db.execute(query, args).fetchall()


def getauscht(client):
    iid, eid, zid = alter_zaehler(client)
    r = tausche(client, zid, eid)
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/zaehler/{zid + 1}')
    return iid, eid, zid, zid + 1


def test_tausch_erfolg(client):
    _, eid, alt, neu = getauscht(client)
    assert sql(client, 'SELECT wohneinheit_id, art, nummer, vorgaenger_id FROM zaehler WHERE id = ?', neu) == \
        [(eid, 'waerme', 'WMZ-1N', alt)]
    assert sql(client, 'SELECT datum, stand_milli, notiz FROM zaehlerstand WHERE zaehler_id = ? ORDER BY datum', alt) \
        == [('2026-01-01', 1000000, None), ('2026-07-01', 1300000, 'Ausbau')]
    assert sql(client, 'SELECT datum, stand_milli, notiz FROM zaehlerstand WHERE zaehler_id = ?', neu) == \
        [('2026-07-01', 0, 'Einbau')]
    html_neu = client.get(f'/zaehler/{neu}').get_data(as_text=True)
    assert 'id="zaehler-status"' in html_neu and 'Eingebaut am 01.07.2026, ersetzt' in html_neu
    assert f'href="/zaehler/{alt}">WMZ-1</a>' in html_neu and 'id="ablesung_datum"' in html_neu
    html_alt = client.get(f'/zaehler/{alt}').get_data(as_text=True)
    assert 'Ausgebaut am 01.07.2026, ersetzt durch' in html_alt and f'href="/zaehler/{neu}">WMZ-1N</a>' in html_alt
    assert 'id="ablesung_datum"' not in html_alt and 'id="tausch_datum"' not in html_alt
    assert 'Zähler getauscht.' in html_neu
    liste = client.get(f'/einheiten/{eid}/zaehler').get_data(as_text=True)
    assert liste.count('class="ausgebaut"') == 1


def test_tausch_formular_nur_bei_eingebautem_zaehler(client):
    _, eid, zid = alter_zaehler(client)
    html = client.get(f'/zaehler/{zid}').get_data(as_text=True)
    for feld in ('tausch_datum', 'tausch_endstand', 'tausch_nummer', 'tausch_startstand', 'tausch-speichern'):
        assert f'id="{feld}"' in html
    assert 'Zähler tauschen' in html and 'id="zaehler-status"' not in html


def test_tausch_validierung(client):
    _, eid, zid = alter_zaehler(client)
    faelle = [{'tausch_datum': ''}, {'tausch_datum': '2026-01-01'}, {'tausch_datum': '2025-12-31'},
              {'tausch_endstand': ''}, {'tausch_endstand': 'abc'}, {'tausch_endstand': '999'},
              {'tausch_endstand': '1.000,0001'}, {'tausch_nummer': ' '}, {'tausch_nummer': 'x' * 51},
              {'tausch_startstand': ''}, {'tausch_startstand': '-1'}]
    for felder in faelle:
        r = tausche(client, zid, eid, **felder)
        assert r.status_code == 400 and 'id="tausch-fehler"' in r.get_data(as_text=True), felder
    assert sql(client, 'SELECT COUNT(*) FROM zaehler') == [(1,)]
    assert sql(client, 'SELECT COUNT(*) FROM zaehlerstand') == [(1,)]
    html = tausche(client, zid, eid, tausch_nummer='').get_data(as_text=True)
    assert 'value="1300"' in html  # Eingaben bleiben erhalten
    assert tausche(client, zid, eid, tausch_endstand='1000', tausch_startstand='0,5').status_code == 302


def test_tausch_ohne_csrf_und_unbekannt(client):
    _, eid, zid = alter_zaehler(client)
    assert client.post(f'/zaehler/{zid}/tausch', data=OK).status_code in (400, 403)
    assert tausche(client, 999, eid).status_code == 404
    assert client.get(f'/zaehler/{zid}/tausch').status_code == 405


def test_tausch_archiviert_409(client):
    iid, eid, zid = alter_zaehler(client)
    assert archivieren(client, f'/einheiten/{eid}/archivieren').status_code == 302
    assert tausche(client, zid, eid).status_code == 409
    assert sql(client, 'SELECT COUNT(*) FROM zaehler') == [(1,)]


def test_tausch_archivierte_immobilie_409(client):
    iid, eid, zid = alter_zaehler(client)
    assert archivieren(client, f'/immobilien/{iid}/archivieren').status_code == 302
    assert tausche(client, zid, eid).status_code == 409


def test_tausch_bereits_ausgebaut_400(client):
    _, eid, alt, _ = getauscht(client)
    r = tausche(client, alt, eid, tausch_datum='2026-08-01', tausch_nummer='WMZ-X')
    assert r.status_code == 400 and 'id="tausch-fehler"' in r.get_data(as_text=True)
    assert sql(client, 'SELECT COUNT(*) FROM zaehler') == [(2,)]


def test_ablesungssperren(client):
    _, eid, alt, neu = getauscht(client)
    r = post(client, f'/zaehler/{alt}/ablesungen', {'ablesung_datum': '2026-08-01', 'ablesung_stand': '1400'},
             form_path=f'/zaehler/{neu}')
    assert r.status_code == 400 and 'ausgebaut' in r.get_data(as_text=True)
    assert sql(client, 'SELECT COUNT(*) FROM zaehlerstand WHERE zaehler_id = ?', alt) == [(2,)]
    # am neuen Zähler: vor dem Einbaudatum unzulässig, danach möglich
    r = ablesung(client, neu, '2026-06-30', '0')
    assert r.status_code == 400 and 'Einbaudatum' in r.get_data(as_text=True)
    assert ablesung(client, neu, '2026-12-31', '300').status_code == 302


def stand_id(client, zid, datum):
    return sql(client, 'SELECT id FROM zaehlerstand WHERE zaehler_id = ? AND datum = ?', zid, datum)[0][0]


def bearbeite(client, sid, zid, datum, stand, notiz=''):
    return post(client, f'/zaehlerstaende/{sid}/bearbeiten',
                {'ablesung_datum': datum, 'ablesung_stand': stand, 'ablesung_notiz': notiz},
                form_path=f'/zaehlerstaende/{sid}/bearbeiten')


def test_korrektur_tauschablesungen_und_reihenfolge(client):
    _, eid, alt, neu = getauscht(client)
    assert ablesung(client, neu, '2026-12-31', '300').status_code == 302
    ausbau, einbau = stand_id(client, alt, '2026-07-01'), stand_id(client, neu, '2026-07-01')
    # Korrektur von Stand und Datum innerhalb der Reihenfolge ist möglich
    assert bearbeite(client, ausbau, alt, '2026-07-01', '1310', 'Ausbau').status_code == 302
    assert bearbeite(client, ausbau, alt, '2026-06-30', '1310', 'Ausbau').status_code == 302
    assert bearbeite(client, einbau, neu, '2026-07-01', '5', 'Einbau').status_code == 302
    # Ausbau-Ablesung nach dem Einbau des neuen Zählers: 400
    r = bearbeite(client, ausbau, alt, '2026-07-02', '1310')
    assert r.status_code == 400 and 'nicht nach der ersten Ablesung' in r.get_data(as_text=True)
    # Einbau-Ablesung vor dem Ausbau des alten Zählers: 400
    r = bearbeite(client, einbau, neu, '2026-06-29', '5')
    assert r.status_code == 400 and 'nicht vor der letzten Ablesung' in r.get_data(as_text=True)
    # spätere Ablesung des neuen Zählers nicht vor dessen Einbau verschieben
    spaet = stand_id(client, neu, '2026-12-31')
    r = bearbeite(client, spaet, neu, '2026-06-30', '300')
    assert r.status_code == 400
    # frühere Ablesung des alten Zählers nicht nach der Einbau-Ablesung verschieben
    erste = stand_id(client, alt, '2026-01-01')
    assert bearbeite(client, erste, alt, '2026-07-05', '1000').status_code == 400
    assert bearbeite(client, erste, alt, '2026-02-01', '1000').status_code == 302
    assert sql(client, 'SELECT COUNT(*) FROM zaehlerstand') == [(4,)]


def test_migration_vorgaenger_idempotent(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.executescript(
            "CREATE TABLE zaehler(id INTEGER PRIMARY KEY, wohneinheit_id INTEGER NOT NULL, art TEXT NOT NULL, "
            "nummer TEXT NOT NULL, angelegt_am TEXT NOT NULL);"
            "INSERT INTO zaehler VALUES (1, 1, 'waerme', 'A', '2026-01-01');")
    for _ in range(2):
        appdb.init_schema(pfad)
    with sqlite3.connect(pfad) as db:
        spalten = [r[1] for r in db.execute('PRAGMA table_info(zaehler)')]
        assert spalten.count('vorgaenger_id') == 1
        assert db.execute('SELECT nummer, vorgaenger_id FROM zaehler').fetchall() == [('A', None)]


# --- Rechenkern ---

def kette(alt_aus, neu_ein, *, alt_start=1000, alt_ende=1300, neu_start=0, neu_ende=300, neu_end_datum='2026_12_31',
          alt_start_datum='2026_01_01'):
    alt = zaehler(1, 1, nummer='WMZ-1', **{alt_start_datum: alt_start, alt_aus: alt_ende})
    neu = zaehler(2, 1, nummer='WMZ-1N', **{neu_ein: neu_start, neu_end_datum: neu_ende})
    return [{**alt, 'vorgaenger_id': None}, {**neu, 'vorgaenger_id': 1}]


def heizung(zs, vs=None, es=None):
    es = es or [einheit(1, 60), einheit(2, 40)]
    zs = zs + [jahr(3, 2, 500, 1100)]
    return rechne(es, vs or [vertrag(1, 1)], [beleg(100000, 'heizung')], {'heizung': 'verbrauch'}, zaehler=zs,
                  verbrauchsanteil={'heizung': 70})


def test_rechenkern_tausch_mitten_im_jahr():
    r = heizung(kette('2026_07_01', '2026_07_01'))
    assert r['fehler'] is None and r['vertraege'][0]['anteil_cent'] == 53000
    assert r['vertraege'][0]['positionen'][0]['anteil_text'].startswith('70 % nach Verbrauch: 600 von 1.200 kWh')
    assert r['leerstand_cent'] == 47000


def test_rechenkern_tausch_am_01_01_und_31_12():
    # Tausch am 01.01.: alter Zähler trägt 0 bei (Stand am Jahresbeginn = Ausbau-Stand)
    r = heizung(kette('2026_01_01', '2026_01_01', alt_ende=1000, neu_ende=600, alt_start_datum='2025_06_01'))
    assert r['fehler'] is None
    assert r['vertraege'][0]['positionen'][0]['anteil_text'].startswith('70 % nach Verbrauch: 600 von 1.200 kWh')
    # Tausch am 31.12.: neuer Zähler trägt 0 bei (Einbau-Stand am Jahresende)
    r = heizung(kette('2026_12_31', '2026_12_31', alt_ende=1600, neu_ende=0))
    assert r['fehler'] is None
    assert r['vertraege'][0]['positionen'][0]['anteil_text'].startswith('70 % nach Verbrauch: 600 von 1.200 kWh')
    # Tausch am 31.12.2025: alter Zähler zählt nicht mit, neuer startet mit Einbau-Ablesung außerhalb des Jahres
    alt = {**zaehler(1, 1, **{'2025_01_01': 0, '2025_12_31': 50}), 'vorgaenger_id': None}
    neu = {**zaehler(2, 1, **{'2025_12_31': 0, '2026_12_31': 600}), 'vorgaenger_id': 1}
    r = heizung([alt, neu])
    assert r['fehler'] is None and r['vertraege'][0]['anteil_cent'] == 53000


def test_rechenkern_tausch_plus_mieterwechsel():
    vs = [vertrag(1, 1, '2026-01-01', '2026-09-30'), vertrag(2, 1, '2026-10-01')]
    zs = kette('2026_07_01', '2026_07_01', neu_ende=750)
    zs[1]['staende'].update({'2026-09-30': 450000, '2026-10-01': 450000})
    r = heizung(zs, vs)
    assert r['fehler'] is None
    texte = [v['positionen'][0]['anteil_text'] for v in r['vertraege']]
    assert texte[0].startswith('70 % nach Verbrauch: 750 von 1.650 kWh')  # alt 300 + neu 450
    assert texte[1].startswith('70 % nach Verbrauch: 300 von 1.650 kWh')  # nur neu 450 -> 750


def test_rechenkern_tausch_plus_mieterwechsel_ohne_zwischenablesung():
    vs = [vertrag(1, 1, '2026-01-01', '2026-09-30'), vertrag(2, 1, '2026-10-01')]
    r = heizung(kette('2026_07_01', '2026_07_01'), vs)
    assert r['fehler'] is None
    assert [(s['stichtag'], s['stand_milli'], s['vertraege']) for s in r['schaetzungen']] == [
        ('2026-09-30', 149180, [1, 2])]


def test_rechenkern_tausch_zum_mieterwechsel():
    # Tausch genau zum Mieterwechsel: keine Zwischenablesung außer den Tauschablesungen nötig
    vs = [vertrag(1, 1, '2026-01-01', '2026-06-30'), vertrag(2, 1, '2026-07-01')]
    r = heizung(kette('2026_07_01', '2026_07_01'), vs)
    assert r['fehler'] is None
    texte = [v['positionen'][0]['anteil_text'] for v in r['vertraege']]
    assert texte[0].startswith('70 % nach Verbrauch: 300 von 1.200 kWh')
    assert texte[1].startswith('70 % nach Verbrauch: 300 von 1.200 kWh')


def test_rechenkern_fehlende_endablesung_neuer_zaehler():
    zs = kette('2026_07_01', '2026_07_01', neu_end_datum='2026_11_30')
    r = heizung(zs)
    assert r['fehler'] is None
    assert [(s['stichtag'], s['stand_milli'], s['methode']) for s in r['schaetzungen']] == [
        ('2026-12-31', 361184, 'hochgerechnet')]
