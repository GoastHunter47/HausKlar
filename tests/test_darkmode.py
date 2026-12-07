import io
import re

import pytest
from pypdf import PdfReader

from app import pdf_ebenen
from tests.test_app import make_immobilie
from tests.test_belege_anhang import aufbau, bild_bytes, pdf_bytes
from tests.test_belegdateien import upload


def pdf(client, vid, query):
    r = client.get(f'/vertraege/{vid}/abrechnung.pdf?jahr=2026{query}')
    assert r.status_code == 200
    return r.data


def seiten_text(daten):
    return [' '.join(s.extract_text().split()) for s in PdfReader(io.BytesIO(daten)).pages]


def inhalt(seite):
    c = seite.get_contents()
    return c.get_data().decode('latin1') if c is not None else ''


def bilder_zahl(daten):
    r = PdfReader(io.BytesIO(daten))
    return sum(1 for s in r.pages for x in (s['/Resources'].get('/XObject') or {}).values()
               if x.get_object().get('/Subtype') == '/Image')


@pytest.fixture
def mit_bild(client):
    iid, vid = aufbau(client)
    upload(client, 1, bild_bytes(), 'bild.png')
    return client, vid


# --- Schalter und Skript ---------------------------------------------------------------------------------

def test_jede_seite_hat_skript_und_schalter(client, anon):
    iid = make_immobilie(client)
    seiten = [client.get(p).get_data(as_text=True) for p in
              ('/', '/mieter', '/offene-posten', f'/immobilien/{iid}', f'/immobilien/{iid}/belege/neu', '/konto/passwort')]
    seiten += [anon.get('/anmelden').get_data(as_text=True),
               client.application.test_client().get('/einrichtung', follow_redirects=True).get_data(as_text=True)]
    for html in seiten:
        kopf = re.search(r'<head>.*?</head>', html, re.S).group(0)
        assert '<script src="/static/modus.js"></script>' in kopf
        assert kopf.index('modus.js') < kopf.index('style.css')
        header = re.search(r'<header>.*?</header>', html, re.S).group(0)
        assert header.count('id="modus-schalter"') == 1
        assert 'aria-label="Darstellung: Automatisch"' in header and 'title="Darstellung: Automatisch"' in header
        assert header.count('<svg class="icon"') >= 3


def test_skript_speichert_im_browser_und_setzt_modus(client):
    js = client.get('/static/modus.js').get_data(as_text=True)
    for teil in ("'darstellung'", "['auto', 'hell', 'dunkel']", 'localStorage', 'prefers-color-scheme: dark', "'data-modus'",
                 'Darstellung: Automatisch', 'Darstellung: Hell', 'Darstellung: Dunkel', 'a.pdf-link', "'modus'", "'dunkel'"):
        assert teil in js
    assert 'fetch(' not in js and 'XMLHttpRequest' not in js and 'eval(' not in js


def test_pdf_links_haben_klasse(client):
    iid, vid = aufbau(client)
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    links = re.findall(r'<a [^>]*href="[^"]*abrechnung\.pdf[^"]*"[^>]*>', html)
    assert len(links) == 2 and all(re.search(r'class="[^"]*\bpdf-link\b', x) for x in links)
    assert 'id="pdf-herunterladen"' in html and 'id="pdf-mit-belegen"' in html


# --- CSS --------------------------------------------------------------------------------------------------

def css_bloecke(css):
    def variablen(block):
        return dict(re.findall(r'--([a-z0-9-]+):([^;}]+)', block))
    hell = variablen(re.search(r':root\{(.*?)\}', css, re.S).group(1))
    dunkel = variablen(re.search(r'\nhtml\[data-modus=dunkel\]\{(.*?)\}', css, re.S).group(1))
    return hell, dict(hell, **dunkel)


def luminanz(farbe):
    farbe = farbe.strip().lstrip('#')
    if len(farbe) == 3:
        farbe = ''.join(c * 2 for c in farbe)
    rgb = [int(farbe[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def kontrast(a, b):
    la, lb = sorted((luminanz(a), luminanz(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PAARE = [('text', 'flaeche'), ('text', 'weiss'), ('text', 'gruen-hell'), ('text', 'akzent-hell'), ('text-leise', 'flaeche'),
         ('text-leise', 'weiss'), ('text-leise', 'archiv-hell'), ('link', 'flaeche'), ('link', 'weiss'),
         ('link-hover', 'weiss'), ('ueberschrift', 'flaeche'), ('ueberschrift', 'weiss'), ('ueberschrift', 'gruen-hell'),
         ('auf-gruen', 'kopf-bg'), ('farbe-button-schrift', 'verlauf-start'), ('farbe-button-schrift', 'verlauf-ende'),
         ('farbe-button-schrift', 'verlauf-start-hover'), ('farbe-button-schrift', 'verlauf-ende-hover'),
         ('farbe-sekundaer', 'weiss'),
         ('fehler-text', 'fehler-hell'), ('gelb-text', 'gelb-hell'), ('info-text', 'info-hell'), ('akzent', 'weiss')]


@pytest.mark.parametrize('modus', [0, 1])
def test_kontrast_beider_modi(client, modus):
    css = client.get('/static/style.css').get_data(as_text=True)
    farben = css_bloecke(css)[modus]
    for vorder, hinter in PAARE:
        assert kontrast(farben[vorder], farben[hinter]) >= 4.5, (modus, vorder, hinter)


def test_css_dunkel_variablen_und_druckregel(client):
    css = client.get('/static/style.css').get_data(as_text=True)
    hell, dunkel = css_bloecke(css)
    assert 'html[data-modus=dunkel]{color-scheme:dark' in css
    for name in ('text', 'flaeche', 'weiss', 'kopf-bg', 'gruen-hell', 'fehler-hell', 'gelb-hell', 'info-hell', 'link'):
        assert dunkel[name] != hell[name]
    assert luminanz(dunkel['kopf-bg']) < luminanz(hell['kopf-bg'])
    assert float(dunkel['motiv-deckkraft']) < float(hell['motiv-deckkraft'])
    assert 'html[data-modus=dunkel] main img' in css and 'brightness(.85)' in css
    druck = css[css.index('@media print'):]
    assert ':root,html[data-modus=dunkel]{color-scheme:light' in druck
    assert '--text:#000' in druck and '--weiss:#fff' in druck and '--flaeche:#fff' in druck
    assert 'html,body{background:#fff;color:#000}' in druck
    assert 'filter:none' in druck and '#modus-schalter{display:none}' in druck
    assert 'http' not in css


# --- PDF --------------------------------------------------------------------------------------------------

def test_pdf_ohne_oder_mit_ungueltigem_modus_unveraendert(mit_bild):
    client, vid = mit_bild
    for belege in ('', '&belege=1'):
        basis = pdf(client, vid, belege)
        assert b'/OCProperties' not in basis and b'/OCG' not in basis
        for q in ('&modus=hell', '&modus=', '&modus=Dunkel', '&modus=dunkel2', '&modus=1'):
            assert pdf(client, vid, belege + q) == basis, q


@pytest.mark.parametrize('belege', ['', '&belege=1'])
def test_pdf_dunkel_ebenen_und_usage(mit_bild, belege):
    client, vid = mit_bild
    r = PdfReader(io.BytesIO(pdf(client, vid, belege + '&modus=dunkel')))
    oc = r.trailer['/Root']['/OCProperties']
    ocgs = [o.get_object() for o in oc['/OCGs']]
    assert [o['/Name'] for o in ocgs] == ['Bildschirm', 'Druck']
    bild, druck = ocgs
    assert bild['/Usage']['/View']['/ViewState'] == '/ON' and bild['/Usage']['/Print']['/PrintState'] == '/OFF'
    assert druck['/Usage']['/View']['/ViewState'] == '/OFF' and druck['/Usage']['/Print']['/PrintState'] == '/ON'
    d = oc['/D']
    assert [o.get_object()['/Name'] for o in d['/ON']] == ['Bildschirm'] and [o.get_object()['/Name'] for o in d['/OFF']] == ['Druck']
    assert d['/BaseState'] == '/ON'
    ereignisse = {a['/Event']: a for a in d['/AS']}
    assert set(ereignisse) == {'/View', '/Print'}
    for name, a in ereignisse.items():
        assert a['/Category'] == [name] and len(a['/OCGs']) == 2
    assert r.pdf_header == '%PDF-1.5'


@pytest.mark.parametrize('belege', ['', '&belege=1'])
def test_pdf_dunkel_ebeneninhalt(mit_bild, belege):
    client, vid = mit_bild
    r = PdfReader(io.BytesIO(pdf(client, vid, belege + '&modus=dunkel')))
    for seite in r.pages:
        strom = inhalt(seite)
        bs = strom[strom.index('/OC /OCBild BDC'):strom.index('/OC /OCDruck BDC')]
        dr = strom[strom.index('/OC /OCDruck BDC'):]
        for teil, vorspann in ((bs, r'0\.075 0\.095 0\.085 rg'), (dr, '1 g')):
            m = re.search(rf'q\n{vorspann}\n0 0 ([\d.]+) ([\d.]+) re f', teil)
            assert m and abs(float(m.group(1)) - float(seite.mediabox.width)) < 0.01
            assert abs(float(m.group(2)) - float(seite.mediabox.height)) < 0.01
        fuellungen = re.findall(r'/OC (/OC\w+) BDC (.*?) EMC', strom)
        hell = [f for m, f in fuellungen if m == '/OCBild']
        schwarz = [f for m, f in fuellungen if m == '/OCDruck']
        assert hell and all(f.startswith('0.9 0.93 0.91 rg') for f in hell)
        assert schwarz and all(f.startswith('0 g') for f in schwarz)
        assert set(seite['/Resources']['/Properties']) == {'/OCBild', '/OCDruck'}


def test_pdf_dunkel_text_gleich_hell(mit_bild):
    client, vid = mit_bild
    for belege in ('', '&belege=1'):
        assert seiten_text(pdf(client, vid, belege + '&modus=dunkel')) == seiten_text(pdf(client, vid, belege))


def test_pdf_dunkel_beleg_bild_einmal_eingebettet_und_abgedunkelt(mit_bild):
    client, vid = mit_bild
    hell, dunkel = pdf(client, vid, '&belege=1'), pdf(client, vid, '&belege=1&modus=dunkel')
    assert bilder_zahl(hell) == 1 and bilder_zahl(dunkel) == 1
    seite = PdfReader(io.BytesIO(dunkel)).pages[-1]
    strom = inhalt(seite)
    bs = strom[strom.index('/OC /OCBild BDC'):strom.index('/OC /OCDruck BDC')]
    dr = strom[strom.index('/OC /OCDruck BDC'):]
    assert re.search(r'Do\nq /GSAbdunkeln gs 0 g 0 0 1 1 re f Q', bs)
    assert 'GSAbdunkeln' not in dr
    gs = seite['/Resources']['/ExtGState']['/GSAbdunkeln']
    assert 0 < gs['/ca'] < 0.5 and gs['/ca'] == gs['/CA']


def test_pdf_dunkel_hochgeladene_pdfs_unveraendert(client):
    iid, vid = aufbau(client)
    upload(client, 1, pdf_bytes(2), 'a.pdf')
    r = PdfReader(io.BytesIO(pdf(client, vid, '&belege=1&modus=dunkel')))
    anlagen = r.pages[-2:]
    assert all('/OCBild' not in inhalt(s) for s in anlagen)
    assert '/OCBild' in inhalt(r.pages[0])
    assert len(r.pages) == len(PdfReader(io.BytesIO(pdf(client, vid, '&belege=1'))).pages)


def test_ebenen_stromzerlegung_bewahrt_text_und_zustand():
    hell = (b'1 0 0 1 10 20 cm\nq\n.9 .9 .9 rg\nn 0 0 50 -10 re\nf*\n0 0 0 rg\nBT /F1 10 Tf 12 TL ET\n'
            b'BT 1 0 0 1 0 2 Tm (a \\(b\\)) Tj T* ET\nQ\n')
    strom = pdf_ebenen.schichten(hell, [0, 0, 100, 100]).decode('latin1')
    assert strom.count('(a \\(b\\)) Tj') == 1
    assert 'BT 7 Tr' in strom and re.search(r'q\n/F1 10 Tf\n12 TL\nBT 7 Tr', strom)
    nur_text = strom[strom.index('\nq\n1 0 0 1 10 20 cm', strom.index('/OCDruck')):]
    assert 'f*' not in nur_text and '\nn\n' in nur_text


def test_prozentkodierter_modus_wird_wie_dunkel_behandelt(mit_bild):
    client, vid = mit_bild
    assert pdf(client, vid, '&belege=1&modus=d%75nkel') == pdf(client, vid, '&belege=1&modus=dunkel')
    html = client.get(f'/vertraege/{vid}/abrechnung?jahr=2026').get_data(as_text=True)
    assert len(re.findall(r'id="pdf-mit-belegen"[^>]*\sdata-kodiert', html)) == 1
    js = client.get('/static/modus.js').get_data(as_text=True)
    assert 'd%75nkel' in js and 'data-kodiert' in js
