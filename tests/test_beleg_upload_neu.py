import io

from tests.test_app import make_immobilie, token
from tests.test_archiv import archivieren
from tests.test_belege import beleg_daten, sql
from tests.test_belegdateien import JPG, PDF, PNG

GRENZE = 10 * 1024 * 1024


def neu_mit(client, iid, datei=None, name='re.pdf', **extra):
    data = {**beleg_daten(**extra), 'csrf_token': token(client, f'/immobilien/{iid}/belege/neu')}
    if datei is not None:
        data['datei'] = (io.BytesIO(datei), name)
    return client.post(f'/immobilien/{iid}/belege/neu', data=data, content_type='multipart/form-data')


def dateien_im_verzeichnis(tmp_path):
    verz = tmp_path / 'belege'
    return sorted(p.name for p in verz.iterdir()) if verz.exists() else []


def test_formular_neu_und_bearbeiten(client):
    iid = make_immobilie(client)
    html = client.get(f'/immobilien/{iid}/belege/neu').get_data(as_text=True)
    assert 'enctype="multipart/form-data"' in html
    assert 'id="datei" name="datei" type="file"' in html
    assert 'Datei (optional, PDF, JPEG oder PNG, höchstens 10 MB)' in html
    assert neu_mit(client, iid).status_code == 302
    html = client.get('/belege/1/bearbeiten').get_data(as_text=True)
    assert html.count('id="datei"') == 1 and 'id="datei-upload-form"' in html
    assert html.count('enctype="multipart/form-data"') == 1


def test_ohne_datei(app, client, tmp_path):
    iid = make_immobilie(client)
    r = neu_mit(client, iid)
    assert r.status_code == 302
    assert 'Beleg gespeichert.' in client.get(r.headers['Location']).get_data(as_text=True)
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(1,)] and sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(0,)]
    assert dateien_im_verzeichnis(tmp_path) == []
    r = neu_mit(client, iid, b'', name='')
    assert r.status_code == 302 and sql(app, 'SELECT COUNT(*) FROM beleg') == [(2,)]


def test_mit_gueltiger_datei(app, client, tmp_path):
    iid = make_immobilie(client)
    for i, (inhalt, name) in enumerate(((PDF, 'a.pdf'), (JPG, 'b.jpeg'), (PNG, 'c.png')), 1):
        r = neu_mit(client, iid, inhalt, name)
        assert r.status_code == 302
        assert 'Beleg mit Datei gespeichert.' in client.get(r.headers['Location']).get_data(as_text=True)
        assert sql(app, 'SELECT COUNT(*) FROM beleg_datei WHERE beleg_id = ?', i) == [(1,)]
        did = sql(app, 'SELECT id FROM beleg_datei WHERE beleg_id = ?', i)[0][0]
        assert client.get(f'/beleg-dateien/{did}').data == inhalt
        html = client.get(f'/belege/{i}/bearbeiten').get_data(as_text=True)
        assert html.count('class="beleg-datei"') == 1 and name in html
    assert len(dateien_im_verzeichnis(tmp_path)) == 3


def test_ungueltige_datei(app, client, tmp_path):
    iid = make_immobilie(client)
    for inhalt, name in ((b'kein pdf', 're.pdf'), (PNG, 're.pdf'), (PDF, 're.png')):
        r = neu_mit(client, iid, inhalt, name, lieferant='Stadtwerke X')
        html = r.get_data(as_text=True)
        assert r.status_code == 400 and 'Nur PDF, JPEG oder PNG sind erlaubt.' in html and 'id="fehler"' in html
        assert 'Stadtwerke X' in html
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(0,)] and sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(0,)]
    assert dateien_im_verzeichnis(tmp_path) == []


def test_zu_gross(app, client, tmp_path):
    iid = make_immobilie(client)
    r = neu_mit(client, iid, PDF + b'0' * (GRENZE - len(PDF) + 1))
    assert r.status_code == 400 and 'Die Datei ist größer als 10 MB.' in r.get_data(as_text=True)
    r = neu_mit(client, iid, PDF + b'0' * (GRENZE + 1024 * 1024))
    assert r.status_code == 413
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(0,)] and dateien_im_verzeichnis(tmp_path) == []
    assert neu_mit(client, iid, PDF + b'0' * (GRENZE - len(PDF))).status_code == 302
    assert sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(1,)]


def test_belegfehler_mit_datei(app, client, tmp_path):
    iid = make_immobilie(client)
    r = neu_mit(client, iid, PDF, betrag='abc', lieferant='Behalten GmbH')
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and 'id="fehler"' in html and 'Behalten GmbH' in html
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(0,)] and sql(app, 'SELECT COUNT(*) FROM beleg_datei') == [(0,)]
    assert dateien_im_verzeichnis(tmp_path) == []


def test_transaktionsfehler_entfernt_datei(app, client, tmp_path, monkeypatch):
    iid = make_immobilie(client)
    from app import views
    monkeypatch.setattr(views, 'DATEI_INSERT', 'INSERT INTO gibt_es_nicht VALUES (?,?,?,?,?,?)')
    app.config['PROPAGATE_EXCEPTIONS'] = False
    assert neu_mit(client, iid, PDF).status_code == 500
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(0,)] and dateien_im_verzeichnis(tmp_path) == []


def test_archiviert(app, client, tmp_path):
    iid = make_immobilie(client)
    assert archivieren(client, f'/immobilien/{iid}/archivieren', grund='verkauft').status_code == 302
    html = client.get(f'/immobilien/{iid}/belege/neu').get_data(as_text=True)
    assert 'id="datei"' not in html
    data = {**beleg_daten(), 'csrf_token': token(client, f'/immobilien/{iid}/belege')}
    data['datei'] = (io.BytesIO(PDF), 're.pdf')
    r = client.post(f'/immobilien/{iid}/belege/neu', data=data, content_type='multipart/form-data')
    assert r.status_code == 409
    assert sql(app, 'SELECT COUNT(*) FROM beleg') == [(0,)] and dateien_im_verzeichnis(tmp_path) == []
