import os
from pathlib import Path

from flask import Flask
from flask_wtf.csrf import CSRFProtect

from . import db, formatting, zaehler
from .icons import icon
from .dateien import MAX_ANFRAGE_BYTES
from .schluessel import schluessel_aus_datei

__version__ = '1.23.4'


def lese_version():
    try:
        return (Path(__file__).parent / 'VERSION').read_text(encoding='utf-8').strip() or 'unbekannt'
    except OSError:
        return 'unbekannt'


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.environ.get('APP_SECRET_KEY'), DATABASE=os.environ.get('APP_DATABASE', '/data/app.db'),
                      BELEG_DATEIEN=os.environ.get('APP_BELEG_DATEIEN', '/data/belege'),
                      MAX_CONTENT_LENGTH=MAX_ANFRAGE_BYTES, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
    if config:
        app.config.update(config)
    database = Path(app.config['DATABASE'])
    app.config.setdefault('ICON_DATEIEN', os.environ.get('APP_ICON_DATEIEN') or str(database.parent / 'immobilien-icons'))
    if not app.config['SECRET_KEY']:
        datei = os.environ.get('APP_SECRET_KEY_DATEI') or database.parent / 'secret_key'
        app.config['SECRET_KEY'] = schluessel_aus_datei(datei)
    database.parent.mkdir(parents=True, exist_ok=True)
    Path(app.config['BELEG_DATEIEN']).mkdir(parents=True, exist_ok=True)
    db.init_schema(database)
    CSRFProtect(app)
    app.teardown_appcontext(db.close_db)
    app.jinja_env.filters.update(
        eur=formatting.format_eur, area=formatting.format_area,
        prozent=formatting.format_percent, flaeche2=formatting.format_area_fixed,
        zahl=formatting.format_number, datum=formatting.format_date, groesse=formatting.format_size,
        stand=zaehler.format_stand)
    app.jinja_env.globals['icon'] = icon
    app.config['VERSION'] = lese_version()
    app.jinja_env.globals['app_version'] = app.config['VERSION']
    from .views import bp
    from .auth import bp as auth_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(bp)
    return app
