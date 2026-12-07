import logging
import stat

import pytest

from app import create_app, schluessel


@pytest.fixture(autouse=True)
def sauber(monkeypatch):
    monkeypatch.delenv('APP_SECRET_KEY', raising=False)
    monkeypatch.delenv('APP_SECRET_KEY_DATEI', raising=False)


def start(tmp_path, **extra):
    cfg = {'TESTING': True, 'SECRET_KEY': None, 'DATABASE': str(tmp_path / 'app.db'),
           'BELEG_DATEIEN': str(tmp_path / 'b')}
    cfg.update(extra)
    return create_app(cfg)


def test_erzeugt_schluessel(tmp_path):
    app = start(tmp_path)
    inhalt = (tmp_path / 'secret_key').read_text().strip()
    assert len(inhalt) == 64 and int(inhalt, 16) >= 0
    assert app.config['SECRET_KEY'] == inhalt


def test_rechte_0600(tmp_path):
    start(tmp_path)
    assert stat.S_IMODE((tmp_path / 'secret_key').stat().st_mode) == 0o600


def test_zweiter_start_gleicher_schluessel(tmp_path):
    a = start(tmp_path).config['SECRET_KEY']
    assert start(tmp_path).config['SECRET_KEY'] == a


def test_vorhandene_datei_unveraendert(tmp_path):
    (tmp_path / 'secret_key').write_text('abc123\n')
    assert start(tmp_path).config['SECRET_KEY'] == 'abc123'
    assert (tmp_path / 'secret_key').read_text() == 'abc123\n'


def test_env_hat_vorrang(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_SECRET_KEY', 'aus-env')
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'app.db'), 'BELEG_DATEIEN': str(tmp_path / 'b')})
    assert app.config['SECRET_KEY'] == 'aus-env'
    assert not (tmp_path / 'secret_key').exists()


def test_leeres_env_wie_nicht_gesetzt(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_SECRET_KEY', '')
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'app.db'), 'BELEG_DATEIEN': str(tmp_path / 'b')})
    assert app.config['SECRET_KEY'] == (tmp_path / 'secret_key').read_text().strip()


def test_leere_datei_startfehler(tmp_path):
    (tmp_path / 'secret_key').write_text('')
    with pytest.raises(RuntimeError, match='leer'):
        start(tmp_path)


def test_gleichzeitig_angelegte_datei(tmp_path, monkeypatch):
    pfad = tmp_path / 'secret_key'

    def konkurrent(quelle, ziel):
        pfad.write_text('vom-anderen-worker\n')
        raise FileExistsError(ziel)

    monkeypatch.setattr(schluessel.os, 'link', konkurrent)
    assert schluessel.schluessel_aus_datei(pfad) == 'vom-anderen-worker'
    assert [p.name for p in tmp_path.iterdir()] == ['secret_key']


def test_kurz_leere_datei_wird_abgewartet(tmp_path, monkeypatch):
    pfad = tmp_path / 'secret_key'
    pfad.write_text('')
    aufrufe = []

    def pause(sekunden):
        aufrufe.append(sekunden)
        if len(aufrufe) == 2:
            pfad.write_text('spaet-gefuellt\n')

    monkeypatch.setattr(schluessel.time, 'sleep', pause)
    assert schluessel.schluessel_aus_datei(pfad) == 'spaet-gefuellt'


def test_pfad_ueberschreiben(tmp_path, monkeypatch):
    ziel = tmp_path / 'sub' / 'key'
    monkeypatch.setenv('APP_SECRET_KEY_DATEI', str(ziel))
    app = start(tmp_path)
    assert ziel.read_text().strip() == app.config['SECRET_KEY']
    assert not (tmp_path / 'secret_key').exists()


def test_schluessel_nicht_im_log(tmp_path, caplog):
    with caplog.at_level(logging.DEBUG):
        app = start(tmp_path)
    assert str(tmp_path / 'secret_key') in caplog.text
    assert app.config['SECRET_KEY'] not in caplog.text
