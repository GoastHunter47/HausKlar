import re

import pytest

from app import create_app

ADMIN_PW = 'Test-Admin-Passwort-1'

@pytest.fixture(autouse=True)
def beleg_dateien_env(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_BELEG_DATEIEN', str(tmp_path / 'belege'))


@pytest.fixture
def app(tmp_path):
    return create_app({'TESTING': True, 'SECRET_KEY': 'test-only', 'DATABASE': str(tmp_path / 'test.db'),
                       'BELEG_DATEIEN': str(tmp_path / 'belege'),
                       'HEUTE': '2026-12-04'})


@pytest.fixture
def anon(app):
    return app.test_client()


@pytest.fixture
def client(app):
    """Angemeldeter Client (erster Administrator 'admin', per Ersteinrichtung angelegt)."""
    c = app.test_client()
    html = c.get('/einrichtung', follow_redirects=True).get_data(as_text=True)
    t = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = c.post('/einrichtung', data={'csrf_token': t, 'benutzername': 'admin', 'passwort': ADMIN_PW,
                                     'passwort_wiederholung': ADMIN_PW})
    assert r.status_code == 302
    return c
