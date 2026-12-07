import io
import re
import sqlite3

from app import create_app
from tests.test_app import make_immobilie, post, token
from tests.test_archiv import archivieren
from tests.test_belege import neu, sql

PDF = b'%PDF-1.4\n%%EOF\n'
JPG = b'\xff\xd8\xff\xe0' + b'\x00' * 20
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 20


def beleg(client):
    iid = make_immobilie(client)
    neu(client, iid)
    return iid, 1


def upload(client, bid, inhalt=PDF, name='re.pdf', csrf=True, feld='datei'):
    data = {feld: (io.BytesIO(inhalt), name)}
    if csrf:
        data['csrf_token'] = token(client, f'/belege/{bid}/bearbeiten')
    return client.post(f'/belege/{bid}/dateien', data=data, content_type='multipart/form-data')


def test_schema_bestehende_datenbank(tmp_path):
    pfad = tmp_path / 'alt.db'
    with sqlite3.connect(pfad) as db:
        db.execute('CREATE TABLE immobilie(id INTEGER PRIMARY KEY, bezeichnung TEXT NOT NULL, strasse TEXT NOT NULL, '
                   'plz TEXT NOT NULL, ort TEXT NOT NULL, ist_weg INTEGER NOT NULL DEFAULT 0, gesamt_mea REAL)')
        db.execute("INSERT INTO immobilie VALUES (1,'Altbau','Weg 1','10115','Berlin',0,NULL)")
    cfg = {'TESTING': True, 'SECRET_KEY': 'x', 'DATABASE': str(pfad), 'BELEG_DATEIEN': str(tmp_path / 'a' / 'b')}
    for _ in range(2):
        create_app(cfg)
        with sqlite3.connect(pfad) as db:
            assert db.execute('SELECT bezeichnung FROM immobilie').fetchall() == [('Altbau',)]
            assert db.execute('SELECT COUNT(*) FROM beleg_datei').fetchone() == (0,)
    assert (tmp_path / 'a' / 'b').is_dir()


def test_upload_typen(app, client, tmp_path):
    _, bid = beleg(client)
    for inhalt, name, mime, ext in ((PDF, 'Rechnung.PDF', 'application/pdf', '.pdf'), (JPG, 'foto.jpeg', 'image/jpeg', '.jpg'),
                                    (PNG, 'scan.png', 'image/png', '.png')):
        r = upload(client, bid, inhalt, name)
        assert r.status_code == 302 and r.headers['Location'].endswith(f'/belege/{bid}/bearbeiten')
    zeilen = sql(app, 'SELECT dateiname, speichername, mime, groesse_bytes, hochgeladen_am FROM beleg_datei ORDER BY id')
    assert [z[0] for z in zeilen] == ['Rechnung.PDF', 'foto.jpeg', 'scan.png']
    for z, (inhalt, mime, ext) in zip(zeilen, ((PDF, 'application/pdf', '.pdf'), (JPG, 'image/jpeg', '.jpg'),
                                              (PNG, 'image/png', '.png'))):
        assert re.fullmatch(r'[0-9a-f]{32}' + re.escape(ext), z[1]) and z[2] == mime and z[3] == len(inhalt)
        assert (tmp_path / 'belege' / z[1]).read_bytes() == inhalt
    assert sorted(p.name for p in (tmp_path / 'belege').iterdir()) == sorted(z[1] for z in zeilen)
    html = client.get(f'/belege/{bid}/bearbeiten').get_data(as_text=True)
    assert html.count('class="beleg-datei"') == 3 and 'id="dateien"' in html
    assert '3 Dateien' in client.get('/immobilien/1/belege?jahr=2026').get_data(as_text=True)


def test_flash_und_leere_liste(client):
    _, bid = beleg(client)
    html = client.get(f'/belege/{bid}/bearbeiten').get_data(as_text=True)
    assert 'Noch keine Dateien hinterlegt.' in html and 'id="datei-upload-form"' in html
    assert 'Keine Datei' in client.get('/immobilien/1/belege?jahr=2026').get_data(as_text=True)
    upload(client, bid)
    html = client.get(f'/belege/{bid}/bearbeiten').get_data(as_text=True)
    assert 'Datei gespeichert.' in html
    assert '1 Datei<' in client.get('/immobilien/1/belege?jahr=2026').get_data(as_text=True)


def test_abweisung(app, client, tmp_path):
    _, bid = beleg(client)
    for inhalt, name, text in ((b'Hallo', 'x.pdf', 'Nur PDF, JPEG oder PNG sind erlaubt.'),
                               (PDF, 'x.exe', 'Nur PDF, JPEG oder PNG sind erlaubt.'),
                               (PNG, 'x.pdf', 'Nur PDF, JPEG oder PNG sind erlaubt.'),
                               (b'', 'x.pdf', 'Bitte eine Datei auswählen.'),
                               (PDF, '', 'Bitte eine Datei auswählen.')):
        r = upload(client, bid, inhalt, name)
        html = r.get_data(as_text=True)
        assert r.status_code == 400 and text in html
        assert 'id="beleg-speichern"' in html and 'value="Stadtkasse"' in html
    r = client.post(f'/belege/{bid}/dateien', data={'csrf_token': token(client, f'/belege/{bid}/bearbeiten')},
                    content_type='multipart/form-data')
    assert r.status_code == 400 and 'Bitte eine Datei auswählen.' in r.get_data(as_text=True)
    assert sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(0,)]
    assert list((tmp_path / 'belege').iterdir()) == []


def test_zu_gross(app, client, tmp_path):
    _, bid = beleg(client)
    grenze = 10 * 1024 * 1024
    r = upload(client, bid, PDF + b'0' * (grenze - len(PDF) + 1))
    assert r.status_code == 400 and 'Die Datei ist größer als 10 MB.' in r.get_data(as_text=True)
    r = upload(client, bid, PDF + b'0' * (grenze + 1024 * 1024))
    assert r.status_code == 413 and 'Die Datei ist größer als 10 MB.' in r.get_data(as_text=True)
    assert upload(client, bid, PDF + b'0' * (grenze - len(PDF))).status_code == 302
    assert sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(1,)]


def test_download(app, client):
    _, bid = beleg(client)
    upload(client, bid, PNG, 'Büro scan.png')
    r = client.get('/beleg-dateien/1')
    assert r.status_code == 200 and r.data == PNG and r.mimetype == 'image/png'
    assert r.headers['X-Content-Type-Options'] == 'nosniff'
    assert r.headers['Cache-Control'] == 'private, no-store'
    assert r.headers['Content-Disposition'].startswith('inline;') and "filename*=UTF-8''B%C3%BCro%20scan.png" in r.headers['Content-Disposition']
    assert client.get('/beleg-dateien/99').status_code == 404
    assert client.post('/belege/99/dateien', data={'csrf_token': token(client, '/')}).status_code == 404


def test_pfadanteile(app, client, tmp_path):
    _, bid = beleg(client)
    assert upload(client, bid, PDF, '../x.pdf').status_code == 302
    assert upload(client, bid, PDF, '/etc/a/y.pdf').status_code == 302
    assert sql(app, 'SELECT dateiname FROM beleg_datei ORDER BY id') == [('x.pdf',), ('y.pdf',)]
    assert not (tmp_path / 'x.pdf').exists() and not (tmp_path.parent / 'x.pdf').exists()
    assert all(p.parent == tmp_path / 'belege' for p in (tmp_path / 'belege').iterdir())
    assert len(sql(app, 'SELECT speichername FROM beleg_datei')) == 2


def test_archiviert(app, client, tmp_path):
    iid, bid = beleg(client)
    upload(client, bid)
    assert archivieren(client, f'/immobilien/{iid}/archivieren', grund='verkauft').status_code == 302
    r = upload(client, bid)
    assert r.status_code == 409
    html = client.get(f'/belege/{bid}/bearbeiten').get_data(as_text=True)
    assert 'class="beleg-datei"' in html and 'datei-upload-form' not in html
    assert client.get('/beleg-dateien/1').status_code == 200
    assert sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(1,)]


def test_csrf_und_anmeldung(app, client, tmp_path):
    _, bid = beleg(client)
    assert upload(client, bid, csrf=False).status_code == 400
    assert sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(0,)]
    upload(client, bid)
    anon = app.test_client()
    r = anon.get('/beleg-dateien/1')
    assert r.status_code == 302 and '/anmelden' in r.headers['Location']
    r = anon.post(f'/belege/{bid}/dateien', data={'datei': (io.BytesIO(PDF), 'a.pdf')}, content_type='multipart/form-data')
    assert r.status_code in (302, 400)
    r = anon.post(f'/belege/{bid}/dateien', data={'datei': (io.BytesIO(PDF + b'0' * 11_000_000), 'a.pdf')},
                  content_type='multipart/form-data')
    assert r.status_code == 413 and 'Die Datei' not in r.get_data(as_text=True)
    assert sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(1,)]
