import io
import re
import struct
import zlib

from app import immobilien_icons

PNG = b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 0) + b'IHDR' + zlib.compress(b'x')
JPG = b'\xff\xd8\xff\xe0' + b'\x00' * 20
WEBP = b'RIFF' + struct.pack('<I', 12) + b'WEBPVP8 ' + b'\x00' * 8
DATEN = {'bezeichnung': 'Testhaus', 'strasse': 'Weg 1', 'plz': '44444', 'ort': 'Stadt'}


def token(c, pfad='/immobilien/neu'):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(pfad).get_data(as_text=True)).group(1)


def senden(c, pfad, datei=None, name='bild.png', **extra):
    daten = {'csrf_token': token(c, pfad), **DATEN, **extra}
    if datei is not None:
        daten['icon_datei'] = (io.BytesIO(datei), name)
    return c.post(pfad, data=daten, content_type='multipart/form-data')


def anlegen(c, datei=None, name='bild.png'):
    r = senden(c, '/immobilien/neu', datei, name)
    assert r.status_code == 302
    return int(r.headers['Location'].rsplit('/', 1)[-1])


def icon_dir(app):
    return app.config['ICON_DATEIEN']


def test_formularfeld_neu_und_bearbeiten(client):
    html = client.get('/immobilien/neu').get_data(as_text=True)
    assert 'enctype="multipart/form-data"' in html
    assert 'id="icon_datei"' in html and 'accept="image/png,image/jpeg,image/webp"' in html
    assert 'Icon (PNG, JPG oder WebP, max. 2 MB)' in html and 'icon_entfernen' not in html
    id = anlegen(client)
    html = client.get(f'/immobilien/{id}/bearbeiten').get_data(as_text=True)
    assert 'id="icon_datei"' in html and 'icon_entfernen' not in html


def test_upload_formate(client, app):
    for inhalt, ext, mime in ((PNG, '.png', 'image/png'), (JPG, '.jpg', 'image/jpeg'), (WEBP, '.webp', 'image/webp')):
        id = anlegen(client, inhalt, 'x' + ext)
        assert (immobilien_icons.finde(icon_dir(app), id)[0].name) == f'{id}{ext}'
        r = client.get(f'/immobilien/{id}/icon')
        assert r.status_code == 200 and r.mimetype == mime and r.data == inhalt
        assert r.headers['X-Content-Type-Options'] == 'nosniff'


def test_ungueltige_dateien_abgelehnt(client, app):
    for inhalt, name in ((b'<svg xmlns="http://www.w3.org/2000/svg"/>', 'a.svg'), (b'<svg/>', 'a.png'),
                         (b'nur Text', 'a.png'), (b'GIF89a....', 'a.gif'), (b'', 'leer.png')):
        r = senden(client, '/immobilien/neu', inhalt, name)
        assert r.status_code == 400
        html = r.get_data(as_text=True)
        assert 'Icon' in html and 'value="Testhaus"' in html
    assert client.get('/immobilien').get_data(as_text=True).count('immobilie-karte-') == 0
    assert not list(__import__('pathlib').Path(icon_dir(app)).glob('*'))


def test_groessengrenze(client):
    gross = PNG + b'\x00' * (immobilien_icons.MAX_BYTES - len(PNG) + 1)
    r = senden(client, '/immobilien/neu', gross)
    assert r.status_code == 400 and 'größer als 2 MB' in r.get_data(as_text=True)
    assert 'immobilie-karte-' not in client.get('/immobilien').get_data(as_text=True)
    genau = PNG + b'\x00' * (immobilien_icons.MAX_BYTES - len(PNG))
    assert senden(client, '/immobilien/neu', genau).status_code == 302


def test_ersetzen_entfernen_und_unveraendert(client, app):
    id = anlegen(client, PNG)
    pfad = f'/immobilien/{id}/bearbeiten'
    assert 'id="icon_entfernen"' in client.get(pfad).get_data(as_text=True)
    assert senden(client, pfad).status_code == 302
    assert client.get(f'/immobilien/{id}/icon').data == PNG
    assert senden(client, pfad, JPG, 'n.jpg').status_code == 302
    r = client.get(f'/immobilien/{id}/icon')
    assert r.data == JPG and r.mimetype == 'image/jpeg'
    assert [p.name for p in __import__('pathlib').Path(icon_dir(app)).iterdir()] == [f'{id}.jpg']
    assert senden(client, pfad, b'kaputt', 'k.png').status_code == 400
    assert client.get(f'/immobilien/{id}/icon').data == JPG
    assert senden(client, pfad, icon_entfernen='1').status_code == 302
    assert client.get(f'/immobilien/{id}/icon').status_code == 404


def test_entfernen_beruehrt_andere_icons(client):
    a, b = anlegen(client, PNG), anlegen(client, PNG)
    senden(client, f'/immobilien/{a}/bearbeiten', icon_entfernen='1')
    assert client.get(f'/immobilien/{a}/icon').status_code == 404
    assert client.get(f'/immobilien/{b}/icon').status_code == 200


def test_pfadmanipulation_im_dateinamen(client, app):
    from pathlib import Path
    id = anlegen(client, PNG, '../../../evil.png')
    assert [p.name for p in Path(icon_dir(app)).iterdir()] == [f'{id}.png']
    assert not (Path(icon_dir(app)).parent.parent / 'evil.png').exists()


def test_route_nur_angemeldet_und_404(client, anon):
    id = anlegen(client, PNG)
    r = anon.get(f'/immobilien/{id}/icon')
    assert r.status_code in (302, 401, 403) and r.mimetype != 'image/png'
    assert client.get('/immobilien/9999/icon').status_code == 404
    assert client.get(f'/immobilien/{anlegen(client)}/icon').status_code == 404


def test_kachel_bild_und_standard(client):
    ohne = anlegen(client)
    mit = anlegen(client, PNG)
    html = client.get('/immobilien').get_data(as_text=True)
    karte = lambda i: re.search(rf'<article id="immobilie-karte-{i}".*?</h2>', html, re.S).group(0)
    assert 'data-kachel-icon="standard"' in karte(ohne) and 'data-kachel-icon="bild"' not in karte(ohne)
    k = karte(mit)
    assert 'data-kachel-icon="bild"' in k and f'/immobilien/{mit}/icon?v=' in k and 'alt="Testhaus"' in k
    assert 'width="48" height="48"' in k and 'data-kachel-icon="standard"' not in k


def test_archivierte_immobilie_behaelt_icon(client, app):
    id = anlegen(client, PNG)
    with app.app_context():
        from app.db import get_db
        db = get_db()
        with db:
            db.execute("UPDATE immobilie SET archiviert_am = '2026-01-01' WHERE id = ?", (id,))
    html = client.get('/immobilien?archiv=1').get_data(as_text=True)
    assert 'data-kachel-icon="bild"' in html and 'archiviert' in html


def test_fusszeile_version(client):
    assert 'HausKlar 1.15.0' in client.get('/immobilien').get_data(as_text=True)
