import ast
from pathlib import Path

import app as app_paket
from app import create_app

APP_DIR = Path(app_paket.__file__).parent


def statische_version():
    baum = ast.parse((APP_DIR / '__init__.py').read_text(encoding='utf-8'))
    for knoten in baum.body:
        if isinstance(knoten, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '__version__' for t in knoten.targets):
            assert isinstance(knoten.value, ast.Constant) and isinstance(knoten.value.value, str)
            return knoten.value.value
    raise AssertionError('__version__ fehlt auf Modulebene')


def test_version_literal_gleich_datei():
    assert statische_version() == (APP_DIR / 'VERSION').read_text(encoding='utf-8').strip() == '1.23.3'


def test_version_literal_gleich_config(tmp_path):
    app = create_app({'TESTING': True, 'DATABASE': str(tmp_path / 'a.db'), 'BELEG_DATEIEN': str(tmp_path / 'b'),
                      'SECRET_KEY': 'x'})
    assert app.config['VERSION'] == statische_version()
