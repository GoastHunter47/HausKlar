import time
from functools import wraps

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import vermieter
from .db import get_db

bp = Blueprint('auth', __name__)

MAX_FEHLVERSUCHE = 5
SPERRZEIT = 5 * 60
MIN_PASSWORT = 10
LOGIN_FEHLER = 'Benutzername oder Passwort ist falsch.'
OFFEN = {'auth.anmelden', 'auth.einrichtung', 'static'}
# Für Benutzernamen ohne Konto, damit die Antwortzeit nicht auf die Existenz schließen lässt
DUMMY_HASH = generate_password_hash('dummy-passwort-ohne-konto')


def jetzt():
    return int(time.time())


def hat_benutzer():
    return get_db().execute('SELECT 1 FROM benutzer LIMIT 1').fetchone() is not None


def anmelden_als(user):
    session.clear()
    session['benutzer_id'] = user['id']
    session['stempel'] = user['passwort_hash'][-16:]
    session.permanent = False


@bp.app_context_processor
def inject_user():
    return {'aktueller_benutzer': g.get('benutzer')}


@bp.before_app_request
def anmeldung_erzwingen():
    g.benutzer = None
    if request.endpoint == 'static':
        return None
    if not hat_benutzer():
        if request.endpoint == 'auth.einrichtung':
            return None
        session.clear()
        return redirect(url_for('auth.einrichtung'))
    uid = session.get('benutzer_id')
    if uid is not None:
        user = get_db().execute('SELECT * FROM benutzer WHERE id = ?', (uid,)).fetchone()
        if user and user['aktiv'] and session.get('stempel') == user['passwort_hash'][-16:]:
            g.benutzer = user
        else:
            session.clear()
    if g.benutzer is None and request.endpoint not in OFFEN:
        return redirect(url_for('auth.anmelden'))
    return None


def admin_erforderlich(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.benutzer is None or not g.benutzer['ist_admin']:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def passwort_fehler(passwort, wiederholung):
    fehler = []
    if len(passwort) < MIN_PASSWORT:
        fehler.append(f'Das Passwort muss mindestens {MIN_PASSWORT} Zeichen lang sein.')
    if passwort != wiederholung:
        fehler.append('Die Passwort-Wiederholung stimmt nicht überein.')
    return fehler


def neuer_name_fehler(name):
    if not name:
        return ['Der Benutzername ist ein Pflichtfeld.']
    if len(name) > 64:
        return ['Der Benutzername darf höchstens 64 Zeichen lang sein.']
    return []


def aktive_admins(db):
    return db.execute('SELECT COUNT(*) FROM benutzer WHERE ist_admin = 1 AND aktiv = 1').fetchone()[0]


def form_antwort(vorlage, fehler, **kw):
    return render_template(vorlage, fehler=fehler, **kw), 400 if fehler else 200


@bp.route('/einrichtung', methods=['GET', 'POST'])
def einrichtung():
    if hat_benutzer():
        if request.method == 'POST':
            abort(403)
        return redirect(url_for('auth.anmelden'))
    fehler, name = [], ''
    if request.method == 'POST':
        name = request.form.get('benutzername', '').strip()
        passwort = request.form.get('passwort', '')
        fehler = neuer_name_fehler(name) + passwort_fehler(passwort, request.form.get('passwort_wiederholung', ''))
        if not fehler:
            db = get_db()
            with db:
                # atomar: nur einfügen, solange noch kein Konto existiert
                cur = db.execute(
                    'INSERT INTO benutzer(benutzername, passwort_hash, ist_admin, aktiv) '
                    'SELECT ?, ?, 1, 1 WHERE NOT EXISTS (SELECT 1 FROM benutzer)',
                    (name, generate_password_hash(passwort)))
            if cur.rowcount != 1:
                abort(403)
            anmelden_als(db.execute('SELECT * FROM benutzer WHERE id = ?', (cur.lastrowid,)).fetchone())
            return redirect(url_for('main.index'))
    return form_antwort('einrichtung.html', fehler, name=name)


@bp.route('/anmelden', methods=['GET', 'POST'])
def anmelden():
    if g.benutzer is not None:
        return redirect(url_for('main.index'))
    fehler, name = None, ''
    if request.method == 'POST':
        name = request.form.get('benutzername', '').strip()
        passwort = request.form.get('passwort', '')
        db = get_db()
        user = db.execute('SELECT * FROM benutzer WHERE benutzername = ?', (name,)).fetchone()
        if user is None:
            check_password_hash(DUMMY_HASH, passwort)
        else:
            gesperrt = (user['gesperrt_bis'] or 0) > jetzt()
            richtig = check_password_hash(user['passwort_hash'], passwort)
            if richtig and not gesperrt and user['aktiv']:
                with db:
                    db.execute('UPDATE benutzer SET fehlversuche = 0, gesperrt_bis = NULL WHERE id = ?', (user['id'],))
                anmelden_als(user)
                return redirect(url_for('main.index'))
            if not gesperrt and not richtig:
                versuche = user['fehlversuche'] + 1
                bis = jetzt() + SPERRZEIT if versuche >= MAX_FEHLVERSUCHE else None
                with db:
                    db.execute('UPDATE benutzer SET fehlversuche = ?, gesperrt_bis = ? WHERE id = ?',
                               (0 if bis else versuche, bis, user['id']))
        fehler = LOGIN_FEHLER
    return render_template('anmelden.html', fehler=fehler, name=name), 401 if fehler else 200


@bp.post('/abmelden')
def abmelden():
    session.clear()
    return redirect(url_for('auth.anmelden'))


@bp.route('/konto/passwort', methods=['GET', 'POST'])
def konto_passwort():
    fehler = []
    if request.method == 'POST':
        alt = request.form.get('altes_passwort', '')
        neu = request.form.get('passwort', '')
        if not check_password_hash(g.benutzer['passwort_hash'], alt):
            fehler.append('Das alte Passwort ist falsch.')
        fehler += passwort_fehler(neu, request.form.get('passwort_wiederholung', ''))
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE benutzer SET passwort_hash = ? WHERE id = ?',
                           (generate_password_hash(neu), g.benutzer['id']))
            anmelden_als(db.execute('SELECT * FROM benutzer WHERE id = ?', (g.benutzer['id'],)).fetchone())
            flash('Das Passwort wurde geändert.')
            return redirect(url_for('main.index'))
    return form_antwort('konto_passwort.html', fehler)


@bp.get('/benutzer')
@admin_erforderlich
def benutzer_liste():
    rows = get_db().execute('SELECT * FROM benutzer ORDER BY benutzername').fetchall()
    return render_template('benutzer.html', benutzer=rows)


@bp.route('/benutzer/neu', methods=['GET', 'POST'])
@admin_erforderlich
def benutzer_neu():
    fehler, form = [], {}
    if request.method == 'POST':
        form = request.form
        name = form.get('benutzername', '').strip()
        passwort = form.get('passwort', '')
        fehler = neuer_name_fehler(name) + passwort_fehler(passwort, form.get('passwort_wiederholung', ''))
        db = get_db()
        if not fehler:
            try:
                with db:
                    db.execute('INSERT INTO benutzer(benutzername, passwort_hash, ist_admin) VALUES (?,?,?)',
                               (name, generate_password_hash(passwort), 1 if form.get('ist_admin') else 0))
            except Exception as exc:
                if 'UNIQUE' not in str(exc):
                    raise
                fehler.append('Dieser Benutzername ist bereits vergeben.')
            else:
                flash(f'Benutzer {name} wurde angelegt.')
                return redirect(url_for('auth.benutzer_liste'))
    return form_antwort('benutzer_form.html', fehler, form=form)


def ziel_benutzer(id):
    user = get_db().execute('SELECT * FROM benutzer WHERE id = ?', (id,)).fetchone()
    if user is None:
        abort(404)
    return user


@bp.route('/benutzer/<int:id>/passwort', methods=['GET', 'POST'])
@admin_erforderlich
def benutzer_passwort(id):
    user = ziel_benutzer(id)
    fehler = []
    if request.method == 'POST':
        fehler = passwort_fehler(request.form.get('passwort', ''), request.form.get('passwort_wiederholung', ''))
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE benutzer SET passwort_hash = ?, fehlversuche = 0, gesperrt_bis = NULL WHERE id = ?',
                           (generate_password_hash(request.form['passwort']), id))
            flash(f'Das Passwort von {user["benutzername"]} wurde zurückgesetzt.')
            return redirect(url_for('auth.benutzer_liste'))
    return form_antwort('benutzer_passwort.html', fehler, user=user)


def aendern(id, spalte, wert, meldung):
    """Setzt aktiv/ist_admin; stellt in derselben Transaktion sicher, dass ein aktiver Admin bleibt."""
    db = get_db()
    db.execute('BEGIN IMMEDIATE')
    try:
        user = db.execute('SELECT * FROM benutzer WHERE id = ?', (id,)).fetchone()
        if user is None:
            db.rollback()
            abort(404)
        db.execute(f'UPDATE benutzer SET {spalte} = ? WHERE id = ?', (wert, id))
        if aktive_admins(db) < 1:
            db.rollback()
            flash('Es muss mindestens ein aktiver Administrator bleiben.', 'fehler')
        else:
            if spalte == 'aktiv' and wert:
                db.execute('UPDATE benutzer SET fehlversuche = 0, gesperrt_bis = NULL WHERE id = ?', (id,))
            db.commit()
            flash(meldung.format(user['benutzername']))
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise
    return redirect(url_for('auth.benutzer_liste'))


@bp.post('/benutzer/<int:id>/aktiv')
@admin_erforderlich
def benutzer_aktiv(id):
    aktiv = 1 if request.form.get('aktiv') == '1' else 0
    return aendern(id, 'aktiv', aktiv, '{} wurde ' + ('aktiviert.' if aktiv else 'deaktiviert.'))


@bp.post('/benutzer/<int:id>/admin')
@admin_erforderlich
def benutzer_admin(id):
    admin = 1 if request.form.get('ist_admin') == '1' else 0
    return aendern(id, 'ist_admin', admin, 'Adminrecht von {} wurde ' + ('gesetzt.' if admin else 'entzogen.'))


@bp.route('/vermieter', methods=['GET', 'POST'])
@admin_erforderlich
def vermieter_seite():
    form, fehler = vermieter.formular(vermieter.lade()), []
    if request.method == 'POST':
        form = request.form
        werte, fehler = vermieter.pruefe(form)
        if not fehler:
            vermieter.speichere(werte)
            flash('Vermieterdaten gespeichert.')
            return redirect(url_for('auth.vermieter_seite'))
    return form_antwort('vermieter.html', fehler, form=form)
