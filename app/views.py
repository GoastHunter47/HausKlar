import json
import re
from decimal import Decimal
from datetime import datetime, date

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, send_file,
                   url_for)

from . import abrechnung, anschreiben, auth, beleganteile, belege_anhang, dateien, immobilien_icons, mietkonto, neue_vorauszahlung, pdf, rechtspruefung, umlage_beschreibung, vermieter as vermieter_daten
from . import zaehler as zaehlerkatalog
from .db import get_db
from .kosten import EIGEN_NAME_MAX as KOSTENART_NAME_MAX, kostenarten_der_immobilie
from . import formatting
from .formatting import format_eur as eur, input_cents, input_number, parse_cents, parse_date, parse_decimal, parse_int

bp = Blueprint('main', __name__)

# Aktueller Vertrag: begonnen und (noch) nicht beendet
AKTUELL = "v.beginn <= :heute AND (v.ende IS NULL OR v.ende >= :heute)"


def heute():
    return date.today().isoformat()


ARCHIV_GRUENDE = {'verkauft': 'Verkauft', 'abgerissen': 'Abgerissen', 'sonstiges': 'Sonstiges'}
SPERRE_TEXT = 'Archivieren nicht möglich: Es gibt einen laufenden oder künftigen Mietvertrag.'


def zeige_archiv():
    return request.args.get('archiv') == '1'


def one_or_404(sql, *args):
    row = get_db().execute(sql, args).fetchone()
    if row is None:
        abort(404)
    return row


@bp.get('/')
def index():
    archiv = zeige_archiv()
    rows = get_db().execute(
        'SELECT i.*, (SELECT COUNT(*) FROM wohneinheit w WHERE w.immobilie_id = i.id '
        'AND w.archiviert_am IS NULL) AS einheiten, (SELECT COUNT(*) FROM wohneinheit w WHERE w.immobilie_id = i.id '
        'AND w.archiviert_am IS NULL AND NOT EXISTS (SELECT 1 FROM mietvertrag v WHERE v.wohneinheit_id = w.id AND '
        + AKTUELL + ')) AS leerstand FROM immobilie i '
        + ('' if archiv else 'WHERE i.archiviert_am IS NULL ') + 'ORDER BY i.bezeichnung', {'heute': heute()}).fetchall()
    icons = {r['id']: immobilien_icons.version(current_app.config['ICON_DATEIEN'], r['id']) for r in rows}
    return render_template('index.html', immobilien=rows, archiv=archiv, icons=icons)


@bp.get('/immobilien')
def immobilien_uebersicht():
    return index()


def pruefe_immobilie(form):
    """Gemeinsame Validierung für Anlegen und Bearbeiten; liefert (Werte, Fehler)."""
    fehler = []
    werte = {k: form.get(k, '').strip() for k in ('bezeichnung', 'strasse', 'plz', 'ort')}
    for key, label in (('bezeichnung', 'Bezeichnung'), ('strasse', 'Straße'), ('plz', 'PLZ'), ('ort', 'Ort')):
        if not werte[key]:
            fehler.append(f'{label} ist ein Pflichtfeld.')
    werte['ist_weg'] = 1 if form.get('weg') else 0
    flaeche = _gesamtwert(form, 'gesamt_wohnflaeche', 'Gesamtwohnfläche des Hauses', fehler)
    if werte['ist_weg'] and flaeche is None and not any('Gesamtwohnfläche' in f for f in fehler):
        fehler.append('Bitte die Gesamtwohnfläche der WEG angeben.')
    mea = _gesamtwert(form, 'gesamt_mea', 'Gesamt-MEA des Hauses', fehler)
    if mea is None and werte['ist_weg']:
        mea = Decimal(100)
    einheiten = None
    if form.get('gesamt_wohneinheiten', '').strip():
        einheiten = parse_int(form['gesamt_wohneinheiten'].strip())
        if einheiten is None or einheiten <= 0:
            fehler.append('Wohneinheiten im Haus muss eine ganze Zahl größer 0 sein.')
            einheiten = None
    werte['gesamt_mea'] = float(mea) if mea is not None else None
    werte['gesamt_wohnflaeche'] = float(flaeche) if flaeche is not None else None
    werte['gesamt_wohneinheiten'] = einheiten
    return werte, fehler


def _gesamtwert(form, feld, name, fehler):
    """Optionale Dezimalzahl > 0 aus dem Formular; None bei leerer oder ungültiger Eingabe (Fehler wird gemeldet)."""
    text = form.get(feld, '').strip()
    if not text:
        return None
    wert = parse_decimal(text)
    if wert is None or wert <= 0:
        fehler.append(f'{name} muss eine Zahl größer 0 sein.')
        return None
    return wert


def immobilie_formular(immobilie):
    return {'bezeichnung': immobilie['bezeichnung'], 'strasse': immobilie['strasse'], 'plz': immobilie['plz'],
            'ort': immobilie['ort'], 'weg': '1' if immobilie['ist_weg'] else '',
            'gesamt_wohnflaeche': input_number(immobilie['gesamt_wohnflaeche']),
            'gesamt_mea': input_number(immobilie['gesamt_mea']),
            'gesamt_wohneinheiten': input_number(immobilie['gesamt_wohneinheiten'])}


@bp.route('/immobilien/neu', methods=['GET', 'POST'])
def immobilie_neu():
    form, fehler = {}, []
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_immobilie(form)
        icon_inhalt, icon_ext, icon_fehler = immobilien_icons.pruefe(request.files.get('icon_datei'))
        if icon_fehler:
            fehler.append(icon_fehler)
        if not fehler:
            db = get_db()
            with db:
                cur = db.execute(
                    'INSERT INTO immobilie(bezeichnung, strasse, plz, ort, ist_weg, gesamt_mea, gesamt_wohnflaeche, '
                    'gesamt_wohneinheiten) VALUES (?,?,?,?,?,?,?,?)',
                    (werte['bezeichnung'], werte['strasse'], werte['plz'], werte['ort'], werte['ist_weg'],
                     werte['gesamt_mea'], werte['gesamt_wohnflaeche'], werte['gesamt_wohneinheiten']))
            if icon_inhalt:
                immobilien_icons.speichern(current_app.config['ICON_DATEIEN'], cur.lastrowid, icon_inhalt, icon_ext)
            return redirect(url_for('main.immobilie_detail', id=cur.lastrowid))
    return render_template('immobilie_form.html', form=form, fehler=fehler, bearbeiten=False), \
        400 if fehler else 200


@bp.route('/immobilien/<int:id>/bearbeiten', methods=['GET', 'POST'])
def immobilie_bearbeiten(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    form, fehler = immobilie_formular(immobilie), []
    if immobilie['archiviert_am'] and request.method == 'POST':
        abort(409)
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_immobilie(form)
        icon_inhalt, icon_ext, icon_fehler = immobilien_icons.pruefe(request.files.get('icon_datei'))
        if icon_fehler:
            fehler.append(icon_fehler)
        if not fehler:
            db = get_db()
            with db:
                db.execute(
                    'UPDATE immobilie SET bezeichnung = ?, strasse = ?, plz = ?, ort = ?, ist_weg = ?, '
                    'gesamt_mea = ?, gesamt_wohnflaeche = ?, gesamt_wohneinheiten = ? WHERE id = ?',
                    (werte['bezeichnung'], werte['strasse'], werte['plz'], werte['ort'], werte['ist_weg'],
                     werte['gesamt_mea'], werte['gesamt_wohnflaeche'], werte['gesamt_wohneinheiten'], id))
            if icon_inhalt:
                immobilien_icons.speichern(current_app.config['ICON_DATEIEN'], id, icon_inhalt, icon_ext)
            elif form.get('icon_entfernen'):
                immobilien_icons.entfernen(current_app.config['ICON_DATEIEN'], id)
            return redirect(url_for('main.immobilie_detail', id=id))
    return render_template('immobilie_form.html', form=form, fehler=fehler, bearbeiten=True, immobilie=immobilie,
                           icon_version=immobilien_icons.version(current_app.config['ICON_DATEIEN'], id)), \
        400 if fehler else 200


@bp.get('/immobilien/<int:id>/icon')
def immobilie_icon(id):
    treffer = immobilien_icons.finde(current_app.config['ICON_DATEIEN'], id)
    if treffer is None:
        abort(404)
    antwort = send_file(treffer[0], mimetype=treffer[1], as_attachment=False, conditional=False)
    antwort.headers['X-Content-Type-Options'] = 'nosniff'
    antwort.headers['Cache-Control'] = 'private, max-age=86400'
    return antwort


@bp.get('/immobilien/<int:id>')
def immobilie_detail(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    archiv = zeige_archiv()
    einheiten = get_db().execute(
        'SELECT w.*, m.id AS mieter_id, m.vorname, m.nachname, v.id AS vertrag_id FROM wohneinheit w '
        'LEFT JOIN mietvertrag v ON v.wohneinheit_id = w.id AND ' + AKTUELL +
        ' LEFT JOIN mieter m ON m.id = v.mieter_id WHERE w.immobilie_id = :id'
        + ('' if archiv else ' AND w.archiviert_am IS NULL') + ' ORDER BY w.id',
        {'heute': heute(), 'id': id}).fetchall()
    mea_summe = sum(e['mea'] or 0 for e in einheiten if not e['archiviert_am'])
    ueberschritten = bool(immobilie['ist_weg'] and mea_summe > 100)
    return render_template('immobilie_detail.html', immobilie=immobilie, einheiten=einheiten,
                           mea_summe=mea_summe, ueberschritten=ueberschritten, archiv=archiv,
                           gruende=ARCHIV_GRUENDE)


def pruefe_einheit(form):
    fehler = []
    bezeichnung = form.get('einheit_bezeichnung', '').strip()
    lage = form.get('lage', '').strip() or None
    if not bezeichnung:
        fehler.append('Bezeichnung ist ein Pflichtfeld.')
    flaeche = None
    if not form.get('wohnflaeche', '').strip():
        fehler.append('Wohnfläche ist ein Pflichtfeld.')
    else:
        flaeche = parse_decimal(form['wohnflaeche'])
        if flaeche is None:
            fehler.append('Die Wohnfläche muss eine Zahl sein.')
        elif flaeche <= 0:
            fehler.append('Die Wohnfläche muss größer als 0 m² sein.')
    mea = None
    if form.get('mea', '').strip():
        mea = parse_decimal(form['mea'])
        if mea is None or not 0 <= mea <= 100:
            fehler.append('Der MEA muss zwischen 0 und 100 % liegen.')
    werte = (bezeichnung, lage, float(flaeche) if flaeche is not None else None,
             float(mea) if mea is not None else None)
    return werte, fehler


@bp.route('/immobilien/<int:id>/einheiten/neu', methods=['GET', 'POST'])
def einheit_neu(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    if immobilie['archiviert_am']:
        abort(409)
    form, fehler = {}, []
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_einheit(form)
        if not fehler:
            db = get_db()
            with db:
                db.execute('INSERT INTO wohneinheit(immobilie_id, bezeichnung, lage, wohnflaeche, mea) '
                           'VALUES (?,?,?,?,?)', (id, *werte))
            return redirect(url_for('main.immobilie_detail', id=id))
    return render_template('einheit_form.html', immobilie=immobilie, form=form, fehler=fehler,
                           bearbeiten=False), 400 if fehler else 200


@bp.route('/einheiten/<int:id>/bearbeiten', methods=['GET', 'POST'])
def einheit_bearbeiten(id):
    einheit = one_or_404('SELECT * FROM wohneinheit WHERE id = ?', id)
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', einheit['immobilie_id'])
    form, fehler = {'einheit_bezeichnung': einheit['bezeichnung'], 'lage': einheit['lage'] or '',
                    'wohnflaeche': input_number(einheit['wohnflaeche']), 'mea': input_number(einheit['mea'])}, []
    if request.method == 'POST' and (einheit['archiviert_am'] or immobilie['archiviert_am']):
        abort(409)
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_einheit(form)
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE wohneinheit SET bezeichnung = ?, lage = ?, wohnflaeche = ?, mea = ? '
                           'WHERE id = ?', (*werte, id))
            return redirect(url_for('main.immobilie_detail', id=immobilie['id']))
    return render_template('einheit_form.html', immobilie=immobilie, form=form, fehler=fehler,
                           bearbeiten=True, einheit=einheit), 400 if fehler else 200


def pruefe_mieter(form):
    fehler = []
    vorname, nachname = form.get('vorname', '').strip(), form.get('nachname', '').strip()
    if not vorname:
        fehler.append('Vorname ist ein Pflichtfeld.')
    if not nachname:
        fehler.append('Nachname ist ein Pflichtfeld.')
    werte = (vorname, nachname, form.get('email', '').strip() or None, form.get('telefon', '').strip() or None)
    return werte, fehler


def pruefe_vertrag(form, einheit_id, ausser_id=None):
    """Validierung und Überschneidungsprüfung; ausser_id schließt den bearbeiteten Vertrag aus."""
    fehler = []
    beginn = ende = None
    if not form.get('beginn', '').strip():
        fehler.append('Beginn ist ein Pflichtfeld.')
    else:
        beginn = parse_date(form['beginn'])
        if beginn is None:
            fehler.append('Der Beginn ist kein gültiges Datum.')
    if form.get('ende', '').strip():
        ende = parse_date(form['ende'])
        if ende is None:
            fehler.append('Das Ende ist kein gültiges Datum.')
    if beginn and ende and ende < beginn:
        fehler.append('Das Ende darf nicht vor dem Beginn liegen.')

    betraege = {}
    for key, label in (('kaltmiete', 'Kaltmiete'), ('nk_vorauszahlung', 'Nebenkostenvorauszahlung')):
        if not form.get(key, '').strip():
            fehler.append(f'{label} ist ein Pflichtfeld.')
            continue
        cent = parse_cents(form[key])
        if cent is None or cent < 0:
            fehler.append(f'{label} muss ein Betrag von mindestens 0 sein.')
        else:
            betraege[key] = cent
    personen = None
    if not form.get('personen', '').strip():
        fehler.append('Personenzahl ist ein Pflichtfeld.')
    else:
        personen = parse_int(form['personen'])
        if personen is None or personen < 1:
            fehler.append('Die Personenzahl muss eine ganze Zahl von mindestens 1 sein.')

    if beginn and not (ende and ende < beginn):
        konflikt = get_db().execute(
            'SELECT v.id FROM mietvertrag v WHERE v.wohneinheit_id = :id AND v.id != :ausser '
            'AND v.beginn <= :ende AND (v.ende IS NULL OR v.ende >= :beginn) LIMIT 1',
            {'id': einheit_id, 'ausser': ausser_id or 0, 'beginn': beginn.isoformat(),
             'ende': ende.isoformat() if ende else '9999-12-31'}).fetchone()
        if konflikt:
            fehler.append('Der Zeitraum überschneidet sich mit einem bestehenden Mietvertrag dieser Wohneinheit.')
    werte = {'beginn': beginn.isoformat() if beginn else None, 'ende': ende.isoformat() if ende else None,
             'kaltmiete_cent': betraege.get('kaltmiete'), 'nk_vorauszahlung_cent': betraege.get('nk_vorauszahlung'),
             'personen': personen}
    return werte, fehler


@bp.route('/einheiten/<int:id>/vertraege/neu', methods=['GET', 'POST'])
def vertrag_neu(id):
    einheit = one_or_404(
        'SELECT w.*, i.bezeichnung AS immobilie_bezeichnung, i.archiviert_am AS immobilie_archiviert_am '
        'FROM wohneinheit w JOIN immobilie i ON i.id = w.immobilie_id WHERE w.id = ?', id)
    if einheit['archiviert_am'] or einheit['immobilie_archiviert_am']:
        abort(409)
    form, fehler = {}, []
    if request.method == 'POST':
        form = request.form
        mieter, fehler = pruefe_mieter(form)
        werte, vertrag_fehler = pruefe_vertrag(form, id)
        fehler += vertrag_fehler
        if not fehler:
            db = get_db()
            with db:
                mieter_id = db.execute('INSERT INTO mieter(vorname, nachname, email, telefon) VALUES (?,?,?,?)',
                                       mieter).lastrowid
                vertrag_id = db.execute(
                    'INSERT INTO mietvertrag(wohneinheit_id, mieter_id, beginn, ende, kaltmiete_cent, '
                    'nk_vorauszahlung_cent, personen) VALUES (?,?,?,?,?,?,?)',
                    (id, mieter_id, werte['beginn'], werte['ende'], werte['kaltmiete_cent'],
                     werte['nk_vorauszahlung_cent'], werte['personen'])).lastrowid
            return redirect(url_for('main.vertrag_detail', id=vertrag_id))
    return render_template('vertrag_form.html', einheit=einheit, form=form, fehler=fehler,
                           bearbeiten=False), 400 if fehler else 200


@bp.route('/vertraege/<int:id>/bearbeiten', methods=['GET', 'POST'])
def vertrag_bearbeiten(id):
    vertrag = one_or_404(
        'SELECT v.*, m.vorname, m.nachname, w.bezeichnung, i.bezeichnung AS immobilie_bezeichnung, '
        'w.immobilie_id, w.archiviert_am AS einheit_archiviert_am, i.archiviert_am AS immobilie_archiviert_am '
        'FROM mietvertrag v JOIN mieter m ON m.id = v.mieter_id '
        'JOIN wohneinheit w ON w.id = v.wohneinheit_id JOIN immobilie i ON i.id = w.immobilie_id '
        'WHERE v.id = ?', id)
    form, fehler = {'beginn': vertrag['beginn'], 'ende': vertrag['ende'] or '',
                    'kaltmiete': input_cents(vertrag['kaltmiete_cent']),
                    'nk_vorauszahlung': input_cents(vertrag['nk_vorauszahlung_cent']),
                    'personen': str(vertrag['personen'])}, []
    if request.method == 'POST' and (vertrag['einheit_archiviert_am'] or vertrag['immobilie_archiviert_am']):
        abort(409)
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_vertrag(form, vertrag['wohneinheit_id'], ausser_id=id)
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE mietvertrag SET beginn = ?, ende = ?, kaltmiete_cent = ?, '
                           'nk_vorauszahlung_cent = ?, personen = ? WHERE id = ?',
                           (werte['beginn'], werte['ende'], werte['kaltmiete_cent'],
                            werte['nk_vorauszahlung_cent'], werte['personen'], id))
            return redirect(url_for('main.vertrag_detail', id=id))
    return render_template('vertrag_form.html', einheit=vertrag, form=form, fehler=fehler,
                           bearbeiten=True, vertrag=vertrag), 400 if fehler else 200


@bp.route('/mieter/<int:id>/bearbeiten', methods=['GET', 'POST'])
def mieter_bearbeiten(id):
    mieter = one_or_404('SELECT * FROM mieter WHERE id = ?', id)
    form, fehler = {k: mieter[k] or '' for k in ('vorname', 'nachname', 'email', 'telefon')}, []
    if mieter['archiviert_am'] and request.method == 'POST':
        abort(409)
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_mieter(form)
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE mieter SET vorname = ?, nachname = ?, email = ?, telefon = ? WHERE id = ?',
                           (*werte, id))
            return redirect(url_for('main.mieter_liste'))
    return render_template('mieter_form.html', form=form, fehler=fehler, mieter=mieter), 400 if fehler else 200


@bp.get('/vertraege/<int:id>')
def vertrag_detail(id):
    vertrag = one_or_404(
        'SELECT v.*, m.vorname, m.nachname, m.email, m.telefon, w.bezeichnung AS einheit, w.id AS einheit_id, '
        'w.wohnflaeche, i.id AS immobilie_id, i.bezeichnung AS immobilie, '
        'w.archiviert_am AS einheit_archiviert_am, i.archiviert_am AS immobilie_archiviert_am, '
        'm.archiviert_am AS mieter_archiviert_am FROM mietvertrag v '
        'JOIN mieter m ON m.id = v.mieter_id JOIN wohneinheit w ON w.id = v.wohneinheit_id '
        'JOIN immobilie i ON i.id = w.immobilie_id WHERE v.id = ?', id)
    aenderungen = get_db().execute('SELECT * FROM nk_vorauszahlung_aenderung WHERE vertrag_id = ? '
                                   'ORDER BY gueltig_ab', (id,)).fetchall()
    return render_template('vertrag_detail.html', v=vertrag, aenderungen=aenderungen,
                           aktuell=aktueller_nk_betrag(vertrag, [(a['gueltig_ab'], a['betrag_cent'])
                                                                for a in aenderungen]),
                           erster_naechster=naechster_monatserster().isoformat(),
                           archiviert=bool(vertrag['einheit_archiviert_am'] or vertrag['immobilie_archiviert_am']
                                           or vertrag['mieter_archiviert_am']))


@bp.get('/mieter')
def mieter_liste():
    archiv = zeige_archiv()
    rows = get_db().execute(
        'SELECT m.*, v.id AS vertrag_id, w.bezeichnung AS einheit, i.bezeichnung AS immobilie FROM mieter m '
        'LEFT JOIN mietvertrag v ON v.mieter_id = m.id AND ' + AKTUELL +
        ' LEFT JOIN wohneinheit w ON w.id = v.wohneinheit_id LEFT JOIN immobilie i ON i.id = w.immobilie_id '
        + ('' if archiv else 'WHERE m.archiviert_am IS NULL ') + 'ORDER BY m.nachname, m.vorname',
        {'heute': heute()}).fetchall()
    return render_template('mieter.html', mieter=rows, archiv=archiv)


# Archivieren und Reaktivieren

OBJEKTE = {
    'immobilie': {'tabelle': 'immobilie', 'name': 'Immobilie'},
    'einheit': {'tabelle': 'wohneinheit', 'name': 'Wohneinheit'},
    'mieter': {'tabelle': 'mieter', 'name': 'Mieter'},
}

SPERR_SQL = {
    'immobilie': 'SELECT 1 FROM mietvertrag v JOIN wohneinheit w ON w.id = v.wohneinheit_id '
                 'WHERE w.immobilie_id = :id AND ',
    'einheit': 'SELECT 1 FROM mietvertrag v WHERE v.wohneinheit_id = :id AND ',
    'mieter': 'SELECT 1 FROM mietvertrag v WHERE v.mieter_id = :id AND ',
}


def objekt_laden(art, id):
    row = one_or_404(f"SELECT * FROM {OBJEKTE[art]['tabelle']} WHERE id = ?", id)
    if art == 'immobilie':
        titel = row['bezeichnung']
    elif art == 'einheit':
        immobilie = one_or_404('SELECT bezeichnung FROM immobilie WHERE id = ?', row['immobilie_id'])
        titel = f"{immobilie['bezeichnung']} – {row['bezeichnung']}"
    else:
        titel = f"{row['vorname']} {row['nachname']}"
    return row, titel


def nach_archivierung(art, row):
    if art == 'immobilie':
        return redirect(url_for('main.immobilie_detail', id=row['id']))
    if art == 'einheit':
        return redirect(url_for('main.immobilie_detail', id=row['immobilie_id']))
    return redirect(url_for('main.mieter_liste'))


def pruefe_archivierung(art, id, form):
    fehler, werte = [], {}
    if art == 'immobilie':
        werte['grund'] = form.get('archiv_grund', '')
        if werte['grund'] not in ARCHIV_GRUENDE:
            fehler.append('Bitte einen Grund (Verkauft, Abgerissen oder Sonstiges) auswählen.')
    datum = parse_date(form.get('archiv_datum', '')) if form.get('archiv_datum', '').strip() else None
    if datum is None:
        fehler.append('Das Archivierungsdatum ist ein Pflichtfeld und muss ein gültiges Datum sein.')
    elif datum.isoformat() > heute():
        fehler.append('Das Archivierungsdatum darf nicht in der Zukunft liegen.')
    else:
        werte['datum'] = datum.isoformat()
        if get_db().execute(SPERR_SQL[art] + '(v.ende IS NULL OR v.ende >= :datum) LIMIT 1',
                            {'id': id, 'datum': werte['datum']}).fetchone():
            fehler.append(SPERRE_TEXT)
    werte['notiz'] = form.get('archiv_notiz', '').strip() or None
    return werte, fehler


def archivieren(art, id):
    row, titel = objekt_laden(art, id)
    if row['archiviert_am']:
        abort(409)
    if art == 'einheit':
        if one_or_404('SELECT archiviert_am FROM immobilie WHERE id = ?', row['immobilie_id'])['archiviert_am']:
            abort(409)
    form, fehler = {'archiv_datum': heute(), 'archiv_grund': '', 'archiv_notiz': ''}, []
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_archivierung(art, id, form)
        if not fehler:
            db = get_db()
            tabelle = OBJEKTE[art]['tabelle']
            with db:
                if art == 'immobilie':
                    db.execute(f'UPDATE {tabelle} SET archiviert_am = ?, archiv_notiz = ?, archiv_grund = ? '
                               'WHERE id = ?', (werte['datum'], werte['notiz'], werte['grund'], id))
                else:
                    db.execute(f'UPDATE {tabelle} SET archiviert_am = ?, archiv_notiz = ? WHERE id = ?',
                               (werte['datum'], werte['notiz'], id))
            return nach_archivierung(art, row)
    return render_template('archivieren.html', art=art, name=OBJEKTE[art]['name'], titel=titel, form=form,
                           fehler=fehler, gruende=ARCHIV_GRUENDE, heute=heute()), 400 if fehler else 200


def reaktivieren(art, id):
    row, _titel = objekt_laden(art, id)
    if row['archiviert_am']:
        if art == 'einheit' and one_or_404('SELECT archiviert_am FROM immobilie WHERE id = ?',
                                           row['immobilie_id'])['archiviert_am']:
            abort(409)
        db = get_db()
        with db:
            sql = f"UPDATE {OBJEKTE[art]['tabelle']} SET archiviert_am = NULL, archiv_notiz = NULL"
            db.execute(sql + (', archiv_grund = NULL' if art == 'immobilie' else '') + ' WHERE id = ?', (id,))
    return nach_archivierung(art, row)


@bp.route('/immobilien/<int:id>/archivieren', methods=['GET', 'POST'])
def immobilie_archivieren(id):
    return archivieren('immobilie', id)


@bp.route('/einheiten/<int:id>/archivieren', methods=['GET', 'POST'])
def einheit_archivieren(id):
    return archivieren('einheit', id)


@bp.route('/mieter/<int:id>/archivieren', methods=['GET', 'POST'])
def mieter_archivieren(id):
    return archivieren('mieter', id)


@bp.post('/immobilien/<int:id>/reaktivieren')
def immobilie_reaktivieren(id):
    return reaktivieren('immobilie', id)


@bp.post('/einheiten/<int:id>/reaktivieren')
def einheit_reaktivieren(id):
    return reaktivieren('einheit', id)


@bp.post('/mieter/<int:id>/reaktivieren')
def mieter_reaktivieren(id):
    return reaktivieren('mieter', id)



# Kostenerfassung: Belege je Immobilie und Abrechnungsjahr

def pruefe_beleg(form, immobilie_id, aktuelle_einheit_id=None):
    """Validierung für Anlegen und Bearbeiten; liefert (Werte, Fehler)."""
    fehler = []
    kostenart = form.get('kostenart', '')
    if kostenart not in {k for k, _, _ in kostenarten_der_immobilie(get_db(), immobilie_id)}:
        fehler.append('Bitte eine Kostenart auswählen.')
    jahr = None
    if not form.get('abrechnungsjahr', '').strip():
        fehler.append('Abrechnungsjahr ist ein Pflichtfeld.')
    else:
        jahr = parse_int(form['abrechnungsjahr'])
        if jahr is None or not 2000 <= jahr <= 2100:
            fehler.append('Das Abrechnungsjahr muss eine Zahl zwischen 2000 und 2100 sein.')
            jahr = None
    datum = None
    if not form.get('datum', '').strip():
        fehler.append('Datum ist ein Pflichtfeld.')
    else:
        datum = parse_date(form['datum'])
        if datum is None:
            fehler.append('Das Datum ist kein gültiges Datum.')
    cent = None
    if not form.get('betrag', '').strip():
        fehler.append('Betrag ist ein Pflichtfeld.')
    else:
        cent = parse_cents(form['betrag'])
        if cent is None:
            fehler.append('Der Betrag muss eine Zahl sein.')
        elif cent <= 0:
            fehler.append('Der Betrag muss größer als 0 sein.')
            cent = None
    lieferant = form.get('lieferant', '').strip()
    if not lieferant:
        fehler.append('Rechnungssteller ist ein Pflichtfeld.')
    einheit_id = None
    if form.get('wohneinheit', '').strip():
        einheit_id = parse_int(form['wohneinheit'])
        zeile = get_db().execute('SELECT immobilie_id, archiviert_am FROM wohneinheit WHERE id = ?',
                                 (einheit_id,)).fetchone() if einheit_id is not None else None
        if zeile is None or zeile['immobilie_id'] != immobilie_id:
            fehler.append('Die Wohneinheit gehört nicht zu dieser Immobilie.')
        elif zeile['archiviert_am'] and einheit_id != aktuelle_einheit_id:
            fehler.append('Die Wohneinheit ist archiviert und kann nicht zugeordnet werden.')
    werte = (einheit_id, jahr, kostenart, datum.isoformat() if datum else None, cent, lieferant,
             form.get('beschreibung', '').strip() or None)
    return werte, fehler


def einheiten_auswahl(immobilie_id, aktuelle_einheit_id=None):
    return get_db().execute(
        'SELECT id, bezeichnung, archiviert_am FROM wohneinheit WHERE immobilie_id = ? '
        'AND (archiviert_am IS NULL OR id = ?) ORDER BY id', (immobilie_id, aktuelle_einheit_id or 0)).fetchall()


def beleg_formular(immobilie, form, fehler, bearbeiten, beleg=None, datei_fehler=None, status=None):
    einheit_id = beleg['wohneinheit_id'] if beleg else None
    liste = get_db().execute('SELECT * FROM beleg_datei WHERE beleg_id = ? ORDER BY id',
                             (beleg['id'],)).fetchall() if beleg else []
    return render_template('beleg_form.html', immobilie=immobilie, form=form, fehler=fehler, bearbeiten=bearbeiten,
                           beleg=beleg, kostenarten=kostenarten_der_immobilie(get_db(), immobilie['id']), dateien=liste, datei_fehler=datei_fehler,
                           einheiten=einheiten_auswahl(immobilie['id'], einheit_id)), status or (400 if fehler else 200)


def beleg_werte(beleg):
    return {'kostenart': beleg['kostenart'], 'abrechnungsjahr': str(beleg['abrechnungsjahr']),
            'datum': beleg['datum'], 'betrag': input_cents(beleg['betrag_cent']),
            'lieferant': beleg['lieferant'], 'beschreibung': beleg['beschreibung'] or '',
            'wohneinheit': str(beleg['wohneinheit_id'] or '')}


@bp.get('/immobilien/<int:id>/belege')
def beleg_liste(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    db = get_db()
    aktuell = date.today().year
    jahre = [r[0] for r in db.execute(
        'SELECT DISTINCT abrechnungsjahr FROM beleg WHERE immobilie_id = ?', (id,))]
    jahr = parse_int(request.args.get('jahr'))
    if jahr is None:
        jahr = max(jahre) if jahre else aktuell
    belege = db.execute(
        'SELECT b.*, w.bezeichnung AS einheit, '
        '(SELECT COUNT(*) FROM beleg_datei d WHERE d.beleg_id = b.id) AS dateien FROM beleg b LEFT JOIN wohneinheit w ON w.id = b.wohneinheit_id '
        'WHERE b.immobilie_id = ? AND b.abrechnungsjahr = ? ORDER BY b.datum, b.id', (id, jahr)).fetchall()
    summen = {}
    for b in belege:
        summen[b['kostenart']] = summen.get(b['kostenart'], 0) + b['betrag_cent']
    arten = kostenarten_der_immobilie(db, id)
    namen = {k: name for k, name, _ in arten}
    umlagefaehig = {k: umlage for k, _, umlage in arten}
    summen_zeilen = [(k, name, summen[k]) for k, name, _ in arten if k in summen]
    summe_umlage = sum(c for k, c in summen.items() if umlagefaehig.get(k))
    summe_nicht = sum(c for k, c in summen.items() if not umlagefaehig.get(k))
    einheiten = [dict(r) for r in db.execute(
        'SELECT id, bezeichnung, wohnflaeche, mea FROM wohneinheit WHERE immobilie_id = ? AND archiviert_am IS NULL '
        'ORDER BY id', (id,))]
    gespeichert = gespeicherte_schluessel(id)
    eigene = eigene_schluessel(id)
    anteile = {}
    for b in belege:
        schl = gespeichert.get(b['kostenart'], abrechnung.STANDARD_SCHLUESSEL)
        anteile[b['id']] = beleganteile.anteile_je_einheit(
            b, einheiten, umlagefaehig.get(b['kostenart'], False), schl, eigene,
            immobilie['gesamt_wohnflaeche'], bool(immobilie['ist_weg']), immobilie['gesamt_wohneinheiten'])
    return render_template('beleg_liste.html', immobilie=immobilie, jahr=jahr, jahre=sorted(set(jahre) | {aktuell}),
                           belege=belege, einheiten=einheiten, anteile=anteile, kostenarten=namen, umlagefaehig=umlagefaehig,
                           summen=summen_zeilen, summe_umlage=summe_umlage, summe_nicht=summe_nicht)


def pruefe_datei(datei):
    """(Datei, Fehlertext): Datei = (Inhalt, Name, mime, Endung); beide None, wenn keine Datei gewählt wurde."""
    if datei is None or not datei.filename:
        return None, dateien.FEHLER_LEER
    inhalt = datei.stream.read(dateien.MAX_BYTES + 1)
    if not inhalt:
        return None, dateien.FEHLER_LEER
    name = dateien.basisname(datei.filename)
    typ = dateien.erkenne(inhalt, name)
    if typ is None:
        return None, dateien.FEHLER_TYP
    if len(inhalt) > dateien.MAX_BYTES:
        return None, dateien.FEHLER_GROSS
    return (inhalt, name, *typ), None


def speichere_datei_mit(datei, schreiben):
    """Legt die Datei ab, ruft schreiben(db, name, speichername, mime, groesse, zeitpunkt) in einer Transaktion auf
    und entfernt die Datei wieder, falls die Transaktion scheitert."""
    inhalt, name, mime, ext = datei
    verzeichnis = current_app.config['BELEG_DATEIEN']
    speichername = dateien.speichern(verzeichnis, inhalt, ext)
    try:
        db = get_db()
        with db:
            schreiben(db, name, speichername, mime, len(inhalt), datetime.now().isoformat(timespec='seconds'))
    except Exception:
        dateien.pfad(verzeichnis, speichername).unlink(missing_ok=True)
        raise


DATEI_INSERT = ('INSERT INTO beleg_datei(beleg_id, dateiname, speichername, mime, groesse_bytes, hochgeladen_am) '
                'VALUES (?,?,?,?,?,?)')


@bp.route('/immobilien/<int:id>/belege/neu', methods=['GET', 'POST'])
def beleg_neu(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    if immobilie['archiviert_am']:
        abort(409)
    form, fehler = {'abrechnungsjahr': str(date.today().year)}, []
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_beleg(form, id)
        upload = request.files.get('datei')
        datei = None
        if upload is not None and upload.filename:
            datei, datei_fehler = pruefe_datei(upload)
            if datei_fehler:
                fehler = [*fehler, datei_fehler]
        if not fehler:
            if datei:
                def schreiben(db, name, speichername, mime, groesse, zeit):
                    beleg_id = db.execute(
                        'INSERT INTO beleg(immobilie_id, wohneinheit_id, abrechnungsjahr, kostenart, datum, '
                        'betrag_cent, lieferant, beschreibung) VALUES (?,?,?,?,?,?,?,?)', (id, *werte)).lastrowid
                    db.execute(DATEI_INSERT, (beleg_id, name, speichername, mime, groesse, zeit))
                speichere_datei_mit(datei, schreiben)
                flash('Beleg mit Datei gespeichert.')
            else:
                db = get_db()
                with db:
                    db.execute('INSERT INTO beleg(immobilie_id, wohneinheit_id, abrechnungsjahr, kostenart, datum, '
                               'betrag_cent, lieferant, beschreibung) VALUES (?,?,?,?,?,?,?,?)', (id, *werte))
                flash('Beleg gespeichert.')
            return redirect(url_for('main.beleg_liste', id=id, jahr=werte[1]))
    return beleg_formular(immobilie, form, fehler, False)


@bp.route('/belege/<int:id>/bearbeiten', methods=['GET', 'POST'])
def beleg_bearbeiten(id):
    beleg = one_or_404('SELECT * FROM beleg WHERE id = ?', id)
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', beleg['immobilie_id'])
    if immobilie['archiviert_am'] and request.method == 'POST':
        abort(409)
    form, fehler = beleg_werte(beleg), []
    if request.method == 'POST':
        form = request.form
        werte, fehler = pruefe_beleg(form, immobilie['id'], beleg['wohneinheit_id'])
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE beleg SET wohneinheit_id = ?, abrechnungsjahr = ?, kostenart = ?, datum = ?, '
                           'betrag_cent = ?, lieferant = ?, beschreibung = ? WHERE id = ?', (*werte, id))
            return redirect(url_for('main.beleg_liste', id=immobilie['id'], jahr=werte[1]))
    return beleg_formular(immobilie, form, fehler, True, beleg)


def upload_fehler(beleg, immobilie, text, status=400):
    return beleg_formular(immobilie, beleg_werte(beleg), [], True, beleg, datei_fehler=text, status=status)


@bp.post('/belege/<int:id>/dateien')
def beleg_datei_hochladen(id):
    beleg = one_or_404('SELECT * FROM beleg WHERE id = ?', id)
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', beleg['immobilie_id'])
    if immobilie['archiviert_am']:
        abort(409)
    datei, text = pruefe_datei(request.files.get('datei'))
    if text:
        return upload_fehler(beleg, immobilie, text)
    speichere_datei_mit(datei, lambda db, *w: db.execute(DATEI_INSERT, (id, *w)))
    flash('Datei gespeichert.')
    return redirect(url_for('main.beleg_bearbeiten', id=id))


@bp.get('/beleg-dateien/<int:id>')
def beleg_datei_abrufen(id):
    d = one_or_404('SELECT * FROM beleg_datei WHERE id = ?', id)
    antwort = send_file(dateien.pfad(current_app.config['BELEG_DATEIEN'], d['speichername']), mimetype=d['mime'],
                        as_attachment=False, download_name=d['dateiname'], conditional=False)
    antwort.headers['X-Content-Type-Options'] = 'nosniff'
    antwort.headers['Cache-Control'] = 'private, no-store'
    return antwort


SCHLUESSEL_NAMEN = {'wohnflaeche': 'Wohnfläche', 'einheiten': 'Wohneinheiten', 'personen': 'Personen (Personentage)',
                    'mea': 'MEA', 'verbrauch': 'Verbrauch', 'individuell': 'Individuelle Zuweisung'}
ANTEIL_ARTEN = ('heizung', 'warmwasser')
VERBRAUCHSANTEIL_FEHLER = 'Der Verbrauchsanteil muss eine ganze Zahl zwischen 0 und 100 % sein.'


def umlage_arten(immobilie_id):
    """Umlagefähige Kostenarten (Schlüssel, Name): feste, dann die eigenen der Immobilie."""
    return [(k, n) for k, n, umlage in kostenarten_der_immobilie(get_db(), immobilie_id) if umlage]


def erlaubte_schluessel(immobilie):
    return [k for k in SCHLUESSEL_NAMEN if k != 'mea' or immobilie['ist_weg']]


def gespeicherte_anteile(immobilie_id):
    return {r['kostenart']: r['verbrauchsanteil'] for r in get_db().execute(
        'SELECT kostenart, verbrauchsanteil FROM umlageschluessel WHERE immobilie_id = ? '
        'AND verbrauchsanteil IS NOT NULL', (immobilie_id,))}


def gespeicherte_schluessel(immobilie_id):
    return {r['kostenart']: r['schluessel'] for r in get_db().execute(
        'SELECT kostenart, schluessel FROM umlageschluessel WHERE immobilie_id = ?', (immobilie_id,))}


EIGEN_PRAEFIX = 'eigen-'
EIGEN_NAME_MAX = 80


def eigene_schluessel(immobilie_id):
    """Eigene Schlüssel der Immobilie: Wert 'eigen-<id>' -> {id, name, beschreibung, anteile {Einheit-ID: Wert}}."""
    db = get_db()
    liste = {f'{EIGEN_PRAEFIX}{r["id"]}': {'id': r['id'], 'name': r['name'], 'beschreibung': r['beschreibung'],
                                          'anteile': {}}
             for r in db.execute('SELECT id, name, beschreibung FROM eigener_umlageschluessel '
                                 'WHERE immobilie_id = ? ORDER BY name, id', (immobilie_id,))}
    for r in db.execute('SELECT a.schluessel_id, a.einheit_id, a.wert FROM eigener_umlageschluessel_anteil a '
                        'JOIN eigener_umlageschluessel k ON k.id = a.schluessel_id WHERE k.immobilie_id = ?',
                        (immobilie_id,)):
        liste[f'{EIGEN_PRAEFIX}{r["schluessel_id"]}']['anteile'][r['einheit_id']] = r['wert']
    return liste


def aktive_einheiten(immobilie_id):
    return [dict(r) for r in get_db().execute(
        'SELECT id, bezeichnung FROM wohneinheit WHERE immobilie_id = ? AND archiviert_am IS NULL ORDER BY id',
        (immobilie_id,))]


def eigene_uebersicht(immobilie_id):
    """Zeilen für den Abschnitt 'Eigene Schlüssel' und Hinweise zu fehlenden Anteilen."""
    einheiten = aktive_einheiten(immobilie_id)
    zeilen, fehlend = [], []
    for e in eigene_schluessel(immobilie_id).values():
        zeilen.append({**e, 'summe': formatting.format_number(sum(Decimal(str(w)) for w in e['anteile'].values()))})
        namen = [x['bezeichnung'] for x in einheiten if x['id'] not in e['anteile']]
        if namen:
            fehlend.append((e['name'], namen))
    return zeilen, fehlend


def pruefe_eigenen_schluessel(form, immobilie_id, einheiten, eigene_id=None):
    """Liefert (Name, Beschreibung, {Einheit-ID: Wert}, Fehlerliste)."""
    fehler = []
    name = form.get('eigener_name', '').strip()
    beschreibung = form.get('eigene_beschreibung', '').strip()
    if not name:
        fehler.append('Name ist ein Pflichtfeld.')
    elif len(name) > EIGEN_NAME_MAX:
        fehler.append(f'Der Name darf höchstens {EIGEN_NAME_MAX} Zeichen lang sein.')
    elif get_db().execute('SELECT 1 FROM eigener_umlageschluessel WHERE immobilie_id = ? AND name = ? AND id IS NOT ?',
                          (immobilie_id, name, eigene_id)).fetchone():
        fehler.append('Ein Schlüssel mit diesem Namen existiert bereits.')
    if not beschreibung:
        fehler.append('Beschreibung ist ein Pflichtfeld.')
    elif len(beschreibung) > umlage_beschreibung.MAX_LAENGE:
        fehler.append(f'Die Beschreibung darf höchstens {umlage_beschreibung.MAX_LAENGE} Zeichen lang sein.')
    werte = {}
    for e in einheiten:
        text = form.get(f'anteil-einheit-{e["id"]}', '').strip()
        wert = Decimal(0) if not text else parse_decimal(text)
        if wert is None:
            fehler.append(f'{e["bezeichnung"]}: Der Anteil muss eine Zahl sein.')
        elif wert < 0:
            fehler.append(f'{e["bezeichnung"]}: Der Anteil darf nicht negativ sein.')
        else:
            werte[e['id']] = wert
    if not fehler and sum(werte.values()) <= 0:
        fehler.append('Die Summe der Anteile muss größer als 0 sein.')
    return name, beschreibung, werte, fehler


def eigener_schluessel_seite(immobilie, einheiten, form, fehler=(), schluessel=None, status=200):
    return render_template('eigener_schluessel_form.html', immobilie=immobilie, einheiten=einheiten, form=form,
                           fehler=list(fehler), schluessel=schluessel, max_name=EIGEN_NAME_MAX,
                           max_beschreibung=umlage_beschreibung.MAX_LAENGE), status


def eigener_schluessel_laden(id, sid):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    schluessel = one_or_404('SELECT * FROM eigener_umlageschluessel WHERE id = ? AND immobilie_id = ?', sid, id)
    return immobilie, schluessel


@bp.route('/immobilien/<int:id>/umlageschluessel/eigene/neu', methods=['GET', 'POST'])
def eigener_schluessel_neu(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    if immobilie['archiviert_am']:
        abort(409)
    einheiten = aktive_einheiten(id)
    if request.method == 'GET':
        return eigener_schluessel_seite(immobilie, einheiten, {})
    name, beschreibung, werte, fehler = pruefe_eigenen_schluessel(request.form, id, einheiten)
    if fehler:
        return eigener_schluessel_seite(immobilie, einheiten, request.form, fehler, status=400)
    jetzt = datetime.now().isoformat(timespec='seconds')
    db = get_db()
    with db:
        sid = db.execute('INSERT INTO eigener_umlageschluessel(immobilie_id, name, beschreibung, erstellt_am, '
                         'geaendert_am) VALUES (?,?,?,?,?)', (id, name, beschreibung, jetzt, jetzt)).lastrowid
        db.executemany('INSERT INTO eigener_umlageschluessel_anteil(schluessel_id, einheit_id, wert) VALUES (?,?,?)',
                       [(sid, eid, float(w)) for eid, w in werte.items()])
    flash('Eigener Schlüssel gespeichert.')
    return redirect(url_for('main.umlageschluessel', id=id))


@bp.route('/immobilien/<int:id>/umlageschluessel/eigene/<int:sid>/bearbeiten', methods=['GET', 'POST'])
def eigener_schluessel_bearbeiten(id, sid):
    immobilie, schluessel = eigener_schluessel_laden(id, sid)
    if immobilie['archiviert_am'] and request.method == 'POST':
        abort(409)
    einheiten = aktive_einheiten(id)
    if request.method == 'GET':
        anteile = eigene_schluessel(id)[f'{EIGEN_PRAEFIX}{sid}']['anteile']
        form = {'eigener_name': schluessel['name'], 'eigene_beschreibung': schluessel['beschreibung'],
                **{f'anteil-einheit-{e["id"]}': input_number(anteile[e['id']]) for e in einheiten
                   if e['id'] in anteile}}
        return eigener_schluessel_seite(immobilie, einheiten, form, schluessel=schluessel)
    name, beschreibung, werte, fehler = pruefe_eigenen_schluessel(request.form, id, einheiten, sid)
    if fehler:
        return eigener_schluessel_seite(immobilie, einheiten, request.form, fehler, schluessel, 400)
    db = get_db()
    with db:
        db.execute('UPDATE eigener_umlageschluessel SET name = ?, beschreibung = ?, geaendert_am = ? WHERE id = ?',
                   (name, beschreibung, datetime.now().isoformat(timespec='seconds'), sid))
        db.executemany('INSERT INTO eigener_umlageschluessel_anteil(schluessel_id, einheit_id, wert) VALUES (?,?,?) '
                       'ON CONFLICT(schluessel_id, einheit_id) DO UPDATE SET wert = excluded.wert',
                       [(sid, eid, float(w)) for eid, w in werte.items()])
    flash('Eigener Schlüssel gespeichert.')
    return redirect(url_for('main.umlageschluessel', id=id))


@bp.post('/immobilien/<int:id>/umlageschluessel/eigene/<int:sid>/loeschen')
def eigener_schluessel_loeschen(id, sid):
    immobilie, schluessel = eigener_schluessel_laden(id, sid)
    if immobilie['archiviert_am']:
        abort(409)
    db = get_db()
    namen = {k: n for k, n, _ in kostenarten_der_immobilie(db, id)}
    genutzt = [namen.get(r['kostenart'], r['kostenart']) for r in db.execute(
        'SELECT kostenart FROM umlageschluessel WHERE immobilie_id = ? AND schluessel = ?',
        (id, f'{EIGEN_PRAEFIX}{sid}'))]
    if genutzt:
        einheiten = aktive_einheiten(id)
        anteile = eigene_schluessel(id)[f'{EIGEN_PRAEFIX}{sid}']['anteile']
        form = {'eigener_name': schluessel['name'], 'eigene_beschreibung': schluessel['beschreibung'],
                **{f'anteil-einheit-{e["id"]}': input_number(anteile[e['id']]) for e in einheiten
                   if e['id'] in anteile}}
        return eigener_schluessel_seite(
            immobilie, einheiten, form, [f'Der Schlüssel wird noch verwendet und kann nicht gelöscht werden: '
                                         f'{", ".join(genutzt)}.'], schluessel, 400)
    with db:
        db.execute('DELETE FROM eigener_umlageschluessel_anteil WHERE schluessel_id = ?', (sid,))
        db.execute('DELETE FROM eigener_umlageschluessel WHERE id = ?', (sid,))
    flash('Eigener Schlüssel gelöscht.')
    return redirect(url_for('main.umlageschluessel', id=id))


@bp.post('/immobilien/<int:id>/umlageschluessel/kostenarten')
def kostenart_anlegen(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    if immobilie['archiviert_am']:
        abort(409)
    name = request.form.get('kostenart_name', '').strip()
    fehler = []
    if not name:
        fehler.append('Bitte einen Namen für die Kostenart eingeben.')
    elif len(name) > KOSTENART_NAME_MAX:
        fehler.append(f'Der Name der Kostenart darf höchstens {KOSTENART_NAME_MAX} Zeichen lang sein.')
    elif name.casefold() in {n.casefold() for _, n, _ in kostenarten_der_immobilie(get_db(), id)}:
        fehler.append('Eine Kostenart mit diesem Namen gibt es bereits.')
    if fehler:
        return umlageschluessel(id, fehler)
    db = get_db()
    with db:
        db.execute('INSERT INTO eigene_kostenart(immobilie_id, name, erstellt_am) VALUES (?,?,?)',
                   (id, name, datetime.now().isoformat(timespec='seconds')))
    flash('Kostenart angelegt.')
    return redirect(url_for('main.umlageschluessel', id=id))


@bp.route('/immobilien/<int:id>/umlageschluessel', methods=['GET', 'POST'])
def umlageschluessel(id, kostenart_fehler=None):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    archiviert = bool(immobilie['archiviert_am'])
    if archiviert and request.method == 'POST':
        abort(409)
    erlaubt = erlaubte_schluessel(immobilie)
    eigene = eigene_schluessel(id)
    erlaubt += list(eigene)
    aktuell = gespeicherte_schluessel(id)
    anteile = gespeicherte_anteile(id)
    arten = umlage_arten(id)
    fehler = list(kostenart_fehler or [])
    if kostenart_fehler is None and request.method == 'POST':
        neu = {}
        for art, _ in arten:
            wert = request.form.get(f'schluessel_{art}')
            if wert is None:
                continue
            if wert not in erlaubt or (wert == 'verbrauch' and art not in abrechnung.VERBRAUCH_ZAEHLER):
                fehler.append('Ungültiger Umlageschlüssel.')
                break
            anteil = None
            if wert == 'verbrauch' and art in ANTEIL_ARTEN:
                anteil = anteile.get(art)
                if request.form.get(f'anteil_{art}') is not None:
                    anteil = parse_int(request.form[f'anteil_{art}'])
                    if anteil is None or not 0 <= anteil <= 100:
                        fehler.append(VERBRAUCHSANTEIL_FEHLER)
                        break
            neu[art] = (wert, anteil)
        if not fehler:
            db = get_db()
            with db:
                for art, (wert, anteil) in neu.items():
                    db.execute('INSERT INTO umlageschluessel(immobilie_id, kostenart, schluessel, verbrauchsanteil) '
                               'VALUES (?,?,?,?) ON CONFLICT(immobilie_id, kostenart) DO UPDATE SET '
                               'schluessel = excluded.schluessel, verbrauchsanteil = excluded.verbrauchsanteil',
                               (id, art, wert, anteil))
            flash('Umlageschlüssel gespeichert.')
            return redirect(url_for('main.umlageschluessel', id=id))
        aktuell = {**aktuell, **{k.removeprefix('schluessel_'): v for k, v in request.form.items()
                                 if k.startswith('schluessel_')}}
        anteile = {**anteile, **{k.removeprefix('anteil_'): v.strip() for k, v in request.form.items()
                                 if k.startswith('anteil_')}}
    zeilen, fehlend = eigene_uebersicht(id)
    return render_template('umlageschluessel.html', immobilie=immobilie, archiviert=archiviert, arten=arten,
                           optionen=[(k, eigene[k]['name'] if k in eigene else SCHLUESSEL_NAMEN[k]) for k in erlaubt],
                           aktuell=aktuell, anteile=anteile, eigene=zeilen, fehlende_anteile=fehlend,
                           verbrauch_arten=abrechnung.VERBRAUCH_ZAEHLER, anteil_arten=ANTEIL_ARTEN,
                           standard_anteil=abrechnung.STANDARD_VERBRAUCHSANTEIL,
                           kostenart_name=request.form.get('kostenart_name', ''), max_kostenart=KOSTENART_NAME_MAX,
                           beschreibungen={**umlage_beschreibung.beschreibungen(get_db()),
                                           **{k: e['beschreibung'] for k, e in eigene.items()}},
                           fehler=fehler), 400 if fehler else 200


def beschreibungen_seite(texte, fehler=(), status=200):
    return render_template('umlage_beschreibungen.html', schluessel=SCHLUESSEL_NAMEN, texte=texte,
                           standard=umlage_beschreibung.STANDARDTEXTE, max_laenge=umlage_beschreibung.MAX_LAENGE,
                           fehler=list(fehler)), status


@bp.route('/umlageschluessel/beschreibungen', methods=['GET', 'POST'])
@auth.admin_erforderlich
def umlage_beschreibungen():
    db = get_db()
    if request.method == 'GET':
        return beschreibungen_seite(umlage_beschreibung.beschreibungen(db))
    texte = {k: request.form.get(f'beschreibung_{k}', '') for k in SCHLUESSEL_NAMEN}
    fehler = []
    for k, text in texte.items():
        if not text.strip():
            fehler.append(f'{SCHLUESSEL_NAMEN[k]}: Die Beschreibung darf nicht leer sein.')
        elif len(text) > umlage_beschreibung.MAX_LAENGE:
            fehler.append(f'{SCHLUESSEL_NAMEN[k]}: Die Beschreibung darf höchstens '
                          f'{umlage_beschreibung.MAX_LAENGE} Zeichen lang sein.')
    if fehler:
        return beschreibungen_seite(texte, fehler, 400)
    umlage_beschreibung.speichere(db, {k: t.strip() for k, t in texte.items()})
    flash('Beschreibungen gespeichert.')
    return redirect(url_for('main.umlage_beschreibungen'))


@bp.post('/umlageschluessel/beschreibungen/<schluessel>/zuruecksetzen')
@auth.admin_erforderlich
def umlage_beschreibung_zuruecksetzen(schluessel):
    if schluessel not in SCHLUESSEL_NAMEN:
        abort(404)
    umlage_beschreibung.zuruecksetzen(get_db(), schluessel)
    flash(f'Standardtext für {SCHLUESSEL_NAMEN[schluessel]} wiederhergestellt.')
    return redirect(url_for('main.umlage_beschreibungen'))


def abrechnungsjahr():
    jahr = parse_int(request.args.get('jahr'))
    return jahr if jahr is not None and 2000 <= jahr <= 2100 else date.today().year - 1


def gesamtwerte_der(immobilie):
    return {'mea': 100 if immobilie['ist_weg'] and not immobilie['gesamt_mea'] else immobilie['gesamt_mea'],
            'wohnflaeche': immobilie['gesamt_wohnflaeche'], 'einheiten': immobilie['gesamt_wohneinheiten']}


def berechne_abrechnung(immobilie, jahr):
    db = get_db()
    einheiten = [dict(r) for r in db.execute(
        'SELECT * FROM wohneinheit WHERE immobilie_id = ? AND (archiviert_am IS NULL OR archiviert_am >= ?) '
        'ORDER BY id', (immobilie['id'], f'{jahr}-01-01'))]
    vertraege = [dict(r) for r in db.execute(
        'SELECT v.*, m.vorname, m.nachname, w.bezeichnung AS einheit FROM mietvertrag v '
        'JOIN mieter m ON m.id = v.mieter_id JOIN wohneinheit w ON w.id = v.wohneinheit_id '
        'WHERE w.immobilie_id = ? ORDER BY w.id, v.beginn, v.id', (immobilie['id'],))]
    arten = umlage_arten(immobilie['id'])
    umlagefaehig = {k for k, _ in arten}
    belege = [dict(r) for r in db.execute(
        'SELECT kostenart, betrag_cent, wohneinheit_id, datum FROM beleg WHERE immobilie_id = ? '
        'AND abrechnungsjahr = ? ORDER BY id', (immobilie['id'], jahr)) if r['kostenart'] in umlagefaehig]
    schluessel = gespeicherte_schluessel(immobilie['id'])
    if not immobilie['ist_weg']:
        schluessel = {k: ('wohnflaeche' if v == 'mea' else v) for k, v in schluessel.items()}
    ids = [e['id'] for e in einheiten]
    marken = ','.join('?' * len(ids))
    zaehler = [dict(r, staende={}) for r in db.execute(
        f'SELECT id, wohneinheit_id, art, nummer, vorgaenger_id, einheit FROM zaehler WHERE wohneinheit_id IN ({marken}) ORDER BY id', ids)]
    nach_id = {z['id']: z for z in zaehler}
    for r in db.execute(f'SELECT zaehler_id, datum, stand_milli FROM zaehlerstand WHERE zaehler_id IN '
                        f'(SELECT id FROM zaehler WHERE wohneinheit_id IN ({marken}))', ids):
        nach_id[r['zaehler_id']]['staende'][r['datum']] = r['stand_milli']
    aenderungen = nk_aenderungen()
    ergebnis = abrechnung.berechne(jahr, einheiten, vertraege, belege, schluessel,
                                   arten, zaehler,
                                   gespeicherte_anteile(immobilie['id']), aenderungen,
                                   eigene_schluessel(immobilie['id']), gesamtwerte_der(immobilie))
    if ergebnis['fehler'] is None:
        for v in ergebnis['vertraege']:
            zahlungen = [dict(r) for r in db.execute(
                'SELECT id, datum, betrag_cent FROM zahlung WHERE mietvertrag_id = ?', (v['id'],))]
            ist = mietkonto.ist_vorauszahlung(jahr, v['beginn'], v['ende'], v['kaltmiete_cent'],
                                              v['nk_vorauszahlung_cent'], zahlungen, konto_heute(),
                                              aenderungen.get(v['id'], ()))
            v['vorauszahlung_ist_cent'] = ist
            v['fehlbetrag_cent'] = v['vorauszahlung_cent'] - ist
            v['saldo_cent'] = v['anteil_cent'] - ist
    return ergebnis


def ergebnis_text(cent, trenner=' '):
    if cent > 0:
        return f'Nachzahlung{trenner}{eur(cent)}'
    if cent < 0:
        return f'Guthaben{trenner}{eur(-cent)}'
    return 'Ausgeglichen'


def abrechnung_daten(immobilie, jahr):
    """Live-Rechenergebnis als JSON-fähiges Dict (Datumswerte als ISO-Text) inkl. Kopfdaten der Immobilie."""
    ergebnis = berechne_abrechnung(immobilie, jahr)
    daten = {**ergebnis, 'immobilie': {k: immobilie[k] for k in ('bezeichnung', 'strasse', 'plz', 'ort')}}
    if ergebnis['fehler'] is None:
        daten['vertraege'] = [{**v, 'von': v['von'].isoformat(), 'bis': v['bis'].isoformat()}
                              for v in ergebnis['vertraege']]
    return daten


def neueste_fassung(immobilie_id, jahr):
    row = get_db().execute('SELECT fassung, festgeschrieben_am, daten FROM nk_abrechnung '
                           'WHERE immobilie_id = ? AND jahr = ? ORDER BY fassung DESC LIMIT 1',
                           (immobilie_id, jahr)).fetchone()
    return None if row is None else {'fassung': row['fassung'], 'am': row['festgeschrieben_am'][:10],
                                     'daten': json.loads(row['daten'])}


def gleich(a, b):
    """Vergleich ohne 'fehler_art' (reine Anzeigehilfe, in Fassungen vor 4c-2 nicht vorhanden)."""
    def norm(d):
        d = {k: v for k, v in d.items() if k != 'fehler_art' and not (k == 'schaetzungen' and not v)}
        if isinstance(d.get('vertraege'), list):
            d['vertraege'] = [dict(v, positionen=[{k: x for k, x in p.items() if k not in abrechnung.BEZUG_FELDER}
                                                  for p in v.get('positionen', [])]) for v in d['vertraege']]
        return json.dumps(d, sort_keys=True)
    return norm(a) == norm(b)


def status_text(fassung):
    if fassung is None:
        return 'Vorläufig (aus aktuellen Daten berechnet)'
    return f'Festgeschrieben am {formatting.format_date(fassung["am"])} (Fassung {fassung["fassung"]})'


def abrechnung_kontext(immobilie, jahr, vertrag_id=None):
    """Anzuzeigende Daten: neueste Fassung (bei Einzelabrechnung nur, wenn sie den Vertrag enthält), sonst live."""
    live = abrechnung_daten(immobilie, jahr)
    fassung = neueste_fassung(immobilie['id'], jahr)
    if fassung is not None and vertrag_id is not None \
            and not any(v['id'] == vertrag_id for v in fassung['daten']['vertraege']):
        fassung = None
    a = live if fassung is None else fassung['daten']
    return {'a': a, 'live': live, 'fassung': fassung, 'status': status_text(fassung),
            'vorlaeufig': fassung is None, 'abweichung': fassung is not None and not gleich(live, a),
            'schluessel_namen': SCHLUESSEL_NAMEN, 'ergebnis_text': ergebnis_text,
            'schaetzung_zeile': abrechnung.schaetzung_zeile}


@bp.get('/immobilien/<int:id>/abrechnung')
def abrechnung_uebersicht(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    jahr = abrechnungsjahr()
    ctx = abrechnung_kontext(immobilie, jahr)
    live = ctx['live']
    ctx['festschreibbar'] = (not immobilie['archiviert_am'] and live['fehler'] is None
                             and bool(live['kosten']) and bool(live['vertraege']))
    ctx['rechenweg'] = rechenweg_daten(ctx['a'], jahr)
    vertraege = live['vertraege'] if live['fehler'] is None else []
    aktiv, gespeichert = neue_vorauszahlung.lade(get_db(), id, jahr)
    betraege = neue_vorauszahlung.betrag_je_vertrag(vertraege, live.get('jahrestage'), gespeichert) if vertraege else {}
    ctx['nv'] = {'aktiv': aktiv, 'vertraege': vertraege, 'felder': {i: input_cents(c) for i, c in betraege.items()},
                 'gueltig_ab': formatting.format_date(neue_vorauszahlung.gueltig_ab(konto_heute())),
                 'saetze': {v['id']: neue_vorauszahlung.satz(konto_heute(), betraege[v['id']]) for v in vertraege
                            if neue_vorauszahlung.vertrag_aktiv(get_db(), v['id'], id, jahr)
                            and betraege[v['id']] != bisherige_vorauszahlung(v['id'])}}
    return render_template('abrechnung.html', immobilie=immobilie, jahr=jahr, **ctx)


@bp.post('/immobilien/<int:id>/abrechnung/neue-vorauszahlung')
def neue_vorauszahlung_speichern(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    if immobilie['archiviert_am']:
        abort(409)
    jahr = parse_int(request.form.get('jahr'))
    if jahr is None or not 2000 <= jahr <= 2100:
        abort(400)
    live = abrechnung_daten(immobilie, jahr)
    vertraege = live['vertraege'] if live['fehler'] is None else []
    standard = neue_vorauszahlung.betrag_je_vertrag(vertraege, live.get('jahrestage'), {})
    neu = {}
    for v in vertraege:
        text = request.form.get(f'betrag-{v["id"]}')
        cent = parse_cents(text) if text is not None and text.strip() else standard[v['id']]
        if cent is None or cent < 0:
            flash(f'Ungültiger Betrag für {v["vorname"]} {v["nachname"]}.')
            return redirect(url_for('main.abrechnung_uebersicht', id=id, jahr=jahr))
        neu[v['id']] = cent
    db = get_db()
    with db:
        neue_vorauszahlung.speichere_immobilie(db, id, jahr, 1 if request.form.get('neue_vorauszahlung') else 0)
        for vid, cent in neu.items():
            db.execute('INSERT INTO nk_neue_vorauszahlung_betrag(immobilie_id, jahr, vertrag_id, betrag_cent) '
                       'VALUES (?, ?, ?, ?) ON CONFLICT(immobilie_id, jahr, vertrag_id) DO UPDATE SET '
                       'betrag_cent = excluded.betrag_cent', (id, jahr, vid, cent))
    flash('Neue Vorauszahlung gespeichert.')
    return redirect(url_for('main.abrechnung_uebersicht', id=id, jahr=jahr))


def rechenweg_daten(a, jahr):
    """Je Vertrag: Rechenweg (Positionen) und Vorauszahlungen je Monat (None, wenn nicht zur Abrechnung passend)."""
    if a['fehler'] is not None:
        return []
    ergebnis = []
    for v in a['vertraege']:
        vertrag = get_db().execute('SELECT * FROM mietvertrag WHERE id = ?', (v['id'],)).fetchone()
        ergebnis.append({'v': v, 'monate': monatsaufstellung(vertrag, jahr, v) if vertrag else None})
    return ergebnis


def pruefung_ergebnis(immobilie, jahr):
    """Rechtsprüfung (nur Hinweise) für Immobilie und Jahr aus den aktuellen Daten und der Live-Berechnung."""
    db = get_db()
    einheiten = [dict(r) for r in db.execute(
        'SELECT * FROM wohneinheit WHERE immobilie_id = ? AND (archiviert_am IS NULL OR archiviert_am >= ?) '
        'ORDER BY id', (immobilie['id'], f'{jahr}-01-01'))]
    vertraege = [dict(r) for r in db.execute(
        'SELECT v.id, v.wohneinheit_id, v.beginn, v.ende FROM mietvertrag v '
        'JOIN wohneinheit w ON w.id = v.wohneinheit_id WHERE w.immobilie_id = ?', (immobilie['id'],))]
    belege = [dict(r) for r in db.execute(
        'SELECT id, kostenart, datum, betrag_cent, lieferant FROM beleg WHERE immobilie_id = ? '
        'AND abrechnungsjahr = ? ORDER BY id', (immobilie['id'], jahr))]
    vorjahr = [dict(r) for r in db.execute(
        'SELECT kostenart, betrag_cent FROM beleg WHERE immobilie_id = ? AND abrechnungsjahr = ?',
        (immobilie['id'], jahr - 1))]
    zaehler = [dict(r, staende={}) for r in db.execute(
        'SELECT z.id, z.wohneinheit_id, z.art FROM zaehler z JOIN wohneinheit w ON w.id = z.wohneinheit_id '
        'WHERE w.immobilie_id = ?', (immobilie['id'],))]
    nach_id = {z['id']: z for z in zaehler}
    for r in db.execute('SELECT s.zaehler_id, s.datum FROM zaehlerstand s JOIN zaehler z ON z.id = s.zaehler_id '
                        'JOIN wohneinheit w ON w.id = z.wohneinheit_id WHERE w.immobilie_id = ?', (immobilie['id'],)):
        nach_id[r['zaehler_id']]['staende'][r['datum']] = True
    schluessel = gespeicherte_schluessel(immobilie['id'])
    if not immobilie['ist_weg']:
        schluessel = {k: ('wohnflaeche' if v == 'mea' else v) for k, v in schluessel.items()}
    daten = dict(
        ergebnis=berechne_abrechnung(immobilie, jahr), einheiten=einheiten, vertraege=vertraege, zaehler=zaehler,
        belege=belege, belege_vorjahr=vorjahr, schluessel=schluessel,
        verbrauchsanteile=gespeicherte_anteile(immobilie['id']),
        beschreibungen=umlage_beschreibung.beschreibungen(db), eigene=eigene_schluessel(immobilie['id']),
        schluessel_namen=SCHLUESSEL_NAMEN, kostenarten=umlage_arten(immobilie['id']),
        vermieter=vermieter_daten.lade(), gesamtwerte=gesamtwerte_der(immobilie))
    return rechtspruefung.pruefe(jahr, konto_heute(), daten)


@bp.get('/immobilien/<int:id>/abrechnung/pruefung')
def abrechnung_pruefung(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    jahr = parse_int(request.args.get('jahr'))
    if jahr is None or not 2000 <= jahr <= 2100:
        return render_template('pruefung.html', immobilie=immobilie, jahr=None, pruefung=None,
                               fehler=['Das Jahr fehlt oder ist ungültig (erlaubt: 2000 bis 2100).']), 400
    return render_template('pruefung.html', immobilie=immobilie, jahr=jahr, fehler=None,
                           pruefung=pruefung_ergebnis(immobilie, jahr), status_text=rechtspruefung.STATUS_TEXT,
                           status_symbol=rechtspruefung.STATUS_SYMBOL)


@bp.post('/immobilien/<int:id>/abrechnung/festschreiben')
def abrechnung_festschreiben(id):
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', id)
    if immobilie['archiviert_am']:
        abort(409)
    jahr = parse_int(request.form.get('jahr'))
    if jahr is None or not 2000 <= jahr <= 2100:
        abort(400)
    daten = abrechnung_daten(immobilie, jahr)
    if daten['fehler'] is not None or not daten['kosten'] or not daten['vertraege']:
        abort(400)
    db = get_db()
    with db:
        fassung = db.execute(
            'INSERT INTO nk_abrechnung(immobilie_id, jahr, fassung, festgeschrieben_am, daten) VALUES (?, ?, '
            '(SELECT COALESCE(MAX(fassung), 0) + 1 FROM nk_abrechnung WHERE immobilie_id = ? AND jahr = ?), ?, ?) '
            'RETURNING fassung', (id, jahr, id, jahr, datetime.now().isoformat(timespec='seconds'),
                                  json.dumps(daten, sort_keys=True))).fetchone()[0]
    flash(f'Abrechnung festgeschrieben (Fassung {fassung}).')
    return redirect(url_for('main.abrechnung_uebersicht', id=id, jahr=jahr))


def einzelabrechnung_kontext(id):
    vertrag = one_or_404(
        'SELECT v.*, m.vorname, m.nachname, w.bezeichnung AS einheit, w.immobilie_id FROM mietvertrag v '
        'JOIN mieter m ON m.id = v.mieter_id JOIN wohneinheit w ON w.id = v.wohneinheit_id WHERE v.id = ?', id)
    immobilie = one_or_404('SELECT * FROM immobilie WHERE id = ?', vertrag['immobilie_id'])
    jahr = abrechnungsjahr()
    ctx = abrechnung_kontext(immobilie, jahr, id)
    a = ctx['a']
    eintrag = None
    if a['fehler'] is None:
        eintrag = next((v for v in a['vertraege'] if v['id'] == id), None)
        if eintrag is None:
            abort(404)
    elif not abrechnung.vertrag_zeitraum(vertrag['beginn'], vertrag['ende'], jahr):
        abort(404)
    schaetzungen = abrechnung.schaetzungen_vertrag(a, id) if eintrag else []
    return dict(immobilie=immobilie, jahr=jahr, v=eintrag, vertrag=vertrag, schaetzungen=schaetzungen, **ctx)


def neue_vorauszahlung_satz(immobilie, jahr, a, eintrag):
    """Satz zur neuen Vorauszahlung oder None, wenn die Option inaktiv ist."""
    if a['fehler'] is not None or eintrag is None:
        return None
    if not neue_vorauszahlung.vertrag_aktiv(get_db(), eintrag['id'], immobilie['id'], jahr):
        return None
    gespeichert = neue_vorauszahlung.lade(get_db(), immobilie['id'], jahr)[1]
    cent = gespeichert.get(eintrag['id'], neue_vorauszahlung.vorschlag_cent(eintrag, a['jahrestage']))
    if cent == bisherige_vorauszahlung(eintrag['id']):
        return None
    return neue_vorauszahlung.satz(konto_heute(), cent)


def bisherige_vorauszahlung(vertrag_id):
    """Aktuelle monatliche Nebenkostenvorauszahlung des Vertrags (Cent)."""
    vertrag = get_db().execute('SELECT nk_vorauszahlung_cent FROM mietvertrag WHERE id = ?', (vertrag_id,)).fetchone()
    return aktueller_nk_betrag(vertrag, nk_aenderungen(vertrag_id).get(vertrag_id, ()))


def vorauszahlung_vorschlag(vertrag, a, eintrag):
    """Vorschlag (Cent) oder None: nur bei fehlerfreier Abrechnung und Vertrag über den aktuellen Monat hinaus."""
    if a['fehler'] is not None or eintrag is None:
        return None
    if vertrag['ende'] and vertrag['ende'] < naechster_monatserster().isoformat():
        return None
    return abrechnung.vorschlag_vorauszahlung(eintrag['anteil_cent'], a['jahrestage'], eintrag['tage'])


@bp.get('/vertraege/<int:id>/abrechnung')
def vertrag_abrechnung(id):
    ctx = einzelabrechnung_kontext(id)
    vertrag = ctx['vertrag']
    archiviert = konto_archiviert(lade_vertrag_konto(id))
    vorschlag = vorauszahlung_vorschlag(vertrag, ctx['a'], ctx['v'])
    aktuell = aktueller_nk_betrag(vertrag, nk_aenderungen(id).get(id, ()))
    pruefung = pruefung_ergebnis(ctx['immobilie'], ctx['jahr'])
    tabelle = abrechnung.kostentabelle(ctx['v'], SCHLUESSEL_NAMEN, lade_bemerkungen(id, ctx['jahr'])) if ctx['v'] else None
    tage = abrechnung.mietertage(vertrag['beginn'], vertrag['ende'], ctx['jahr']) if ctx['v'] else None
    vm = vermieter_daten.lade()
    nv_satz = neue_vorauszahlung_satz(ctx['immobilie'], ctx['jahr'], ctx['a'], ctx['v'])
    brief = anschreiben.anschreiben_daten(ctx['jahr'], ctx['v'], ctx['immobilie'], vm, konto_heute(),
                                          tabelle['summe_kosten_cent'], nv_satz) if vm and ctx['v'] else None
    nv_aktiv = neue_vorauszahlung.vertrag_aktiv(get_db(), id, ctx['immobilie']['id'], ctx['jahr'])
    nv_betrag = None
    if ctx['v'] is not None:
        nv_betrag = neue_vorauszahlung.betrag_je_vertrag([ctx['v']], ctx['a']['jahrestage'],
                                                         neue_vorauszahlung.lade(get_db(), ctx['immobilie']['id'],
                                                                                 ctx['jahr'])[1])[id]
    return render_template('einzelabrechnung.html', pruefung=pruefung, tabelle=tabelle, mietertage=tage, brief=brief,
                           bemerkung_max=BEMERKUNG_MAX, vorschlag=vorschlag, vermieter_vorhanden=vm is not None, aktuell=aktuell,
                           nv_aktiv=nv_aktiv, nv_betrag=input_cents(nv_betrag) if nv_betrag is not None else '',
                           va_archiviert=archiviert, va_betrag=input_cents(vorschlag) if vorschlag is not None else '',
                           **ctx)


@bp.post('/vertraege/<int:id>/abrechnung/neue-vorauszahlung')
def vertrag_neue_vorauszahlung_speichern(id):
    ctx = einzelabrechnung_kontext(id)
    if ctx['v'] is None or konto_archiviert(lade_vertrag_konto(id)):
        abort(409)
    jahr = ctx['jahr']
    standard = neue_vorauszahlung.vorschlag_cent(ctx['v'], ctx['a']['jahrestage'])
    text = request.form.get('betrag')
    cent = parse_cents(text) if text is not None and text.strip() else standard
    if cent is None or cent < 0:
        flash('Ungültiger Betrag für die neue Vorauszahlung.')
        return redirect(url_for('main.vertrag_abrechnung', id=id, jahr=jahr))
    db = get_db()
    with db:
        neue_vorauszahlung.speichere_vertrag(db, ctx['immobilie']['id'], id, jahr,
                                             1 if request.form.get('neue_vorauszahlung') else 0, cent)
    flash('Neue Vorauszahlung gespeichert.')
    return redirect(url_for('main.vertrag_abrechnung', id=id, jahr=jahr))


BEMERKUNG_MAX = 200


def lade_bemerkungen(vertrag_id, jahr):
    return {r['kostenart']: r['text'] for r in get_db().execute(
        'SELECT kostenart, text FROM abrechnung_bemerkung WHERE vertrag_id = ? AND jahr = ?', (vertrag_id, jahr))}


@bp.post('/vertraege/<int:id>/abrechnung/bemerkungen')
def vertrag_abrechnung_bemerkungen(id):
    ctx = einzelabrechnung_kontext(id)
    if ctx['v'] is None or konto_archiviert(lade_vertrag_konto(id)):
        abort(409)
    jahr = ctx['jahr']
    texte = {p['kostenart']: request.form.get(f'bemerkung-{p["kostenart"]}', '').strip() for p in ctx['v']['positionen']
             if f'bemerkung-{p["kostenart"]}' in request.form}
    if any(len(t) > BEMERKUNG_MAX for t in texte.values()):
        abort(400)
    db = get_db()
    with db:
        for art, text in texte.items():
            if text:
                db.execute('INSERT INTO abrechnung_bemerkung(vertrag_id, jahr, kostenart, text) VALUES (?, ?, ?, ?) '
                           'ON CONFLICT(vertrag_id, jahr, kostenart) DO UPDATE SET text = excluded.text',
                           (id, jahr, art, text))
            else:
                db.execute('DELETE FROM abrechnung_bemerkung WHERE vertrag_id = ? AND jahr = ? AND kostenart = ?',
                           (id, jahr, art))
    flash('Bemerkungen gespeichert.')
    return redirect(url_for('main.vertrag_abrechnung', id=id, jahr=jahr))


def monatsaufstellung(vertrag, jahr, v):
    """Vorauszahlungen je Monat als Liste (Monat, Soll, Ist); None, wenn die Summen nicht zur Abrechnung passen."""
    if v.get('vorauszahlung_ist_cent') is None:
        return None
    aenderungen = nk_aenderungen(vertrag['id']).get(vertrag['id'], ())
    zahlungen = [dict(r) for r in get_db().execute(
        'SELECT id, datum, betrag_cent FROM zahlung WHERE mietvertrag_id = ?', (vertrag['id'],))]
    ist = mietkonto.ist_monate(jahr, vertrag['beginn'], vertrag['ende'], vertrag['kaltmiete_cent'],
                               vertrag['nk_vorauszahlung_cent'], zahlungen, konto_heute(), aenderungen)
    soll = [(m, s) for j, m, s in mietkonto.soll_monate(vertrag['beginn'], vertrag['ende'],
                                                       vertrag['nk_vorauszahlung_cent'], date(jahr, 12, 31),
                                                       aenderungen) if j == jahr]
    monate = [(mietkonto.MONATE[m - 1], s, ist.get(m, 0)) for m, s in soll]
    if sum(m[1] for m in monate) != v['vorauszahlung_cent'] or sum(m[2] for m in monate) != v['vorauszahlung_ist_cent']:
        return None
    return monate


@bp.get('/vertraege/<int:id>/abrechnung.pdf')
def vertrag_abrechnung_pdf(id):
    ctx = einzelabrechnung_kontext(id)
    if ctx['v'] is None:
        abort(400)
    belege, anlagen = None, ()
    if request.args.get('belege') == '1':
        vertrag = ctx['vertrag']
        belege, anlagen = belege_anhang.sammle(get_db(), current_app.config['BELEG_DATEIEN'], vertrag['immobilie_id'],
                                               vertrag['wohneinheit_id'], vertrag['einheit'], ctx['jahr'])
    inhalt = pdf.erzeuge(ctx['jahr'], ctx['a'], ctx['v'], ctx['status'], SCHLUESSEL_NAMEN, ergebnis_text,
                          ctx['schaetzungen'], vermieter_daten.lade(), konto_heute(),
                          belege, anlagen,
                          abrechnung.kostentabelle(ctx['v'], SCHLUESSEL_NAMEN, lade_bemerkungen(id, ctx['jahr'])),
                          abrechnung.mietertage(ctx['vertrag']['beginn'], ctx['vertrag']['ende'], ctx['jahr'])[0],
                          dunkel=request.args.get('modus') == 'dunkel',
                          nv_satz=neue_vorauszahlung_satz(ctx['immobilie'], ctx['jahr'], ctx['a'], ctx['v']))
    return Response(inhalt, mimetype='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="nebenkostenabrechnung-{ctx["jahr"]}-vertrag-{id}.pdf"',
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


@bp.app_errorhandler(413)
def anfrage_zu_gross(_e):
    if request.endpoint == 'main.beleg_datei_hochladen' and request.view_args and auth.anmeldung_erzwingen() is None and g.benutzer:
        beleg = get_db().execute('SELECT * FROM beleg WHERE id = ?', (request.view_args['id'],)).fetchone()
        if beleg is not None:
            immobilie = get_db().execute('SELECT * FROM immobilie WHERE id = ?', (beleg['immobilie_id'],)).fetchone()
            if not immobilie['archiviert_am']:
                return upload_fehler(beleg, immobilie, dateien.FEHLER_GROSS, 413)
    return 'Die Anfrage ist zu groß.', 413


def lade_zaehler_einheit(id):
    return one_or_404(
        'SELECT w.*, i.bezeichnung AS immobilie_bezeichnung, i.archiviert_am AS immobilie_archiviert_am '
        'FROM wohneinheit w JOIN immobilie i ON i.id = w.immobilie_id WHERE w.id = ?', id)


def lade_zaehler(id):
    return one_or_404(
        'SELECT z.*, w.bezeichnung AS einheit_bezeichnung, w.archiviert_am AS einheit_archiviert_am, '
        'i.archiviert_am AS immobilie_archiviert_am FROM zaehler z JOIN wohneinheit w ON w.id = z.wohneinheit_id '
        'JOIN immobilie i ON i.id = w.immobilie_id WHERE z.id = ?', id)


def ist_archiviert(row):
    return bool(row['archiviert_am'] if 'archiviert_am' in row.keys() else row['einheit_archiviert_am']) \
        or bool(row['immobilie_archiviert_am'])


def zeige_zaehlerliste(einheit, form=None, fehler=None):
    zaehler = get_db().execute(
        'SELECT z.*, (SELECT s.datum FROM zaehlerstand s WHERE s.zaehler_id = z.id ORDER BY s.datum DESC LIMIT 1) '
        'AS letzte_datum, (SELECT s.stand_milli FROM zaehlerstand s WHERE s.zaehler_id = z.id '
        'ORDER BY s.datum DESC LIMIT 1) AS letzte_stand, '
        'EXISTS(SELECT 1 FROM zaehler n WHERE n.vorgaenger_id = z.id) AS ausgebaut FROM zaehler z WHERE z.wohneinheit_id = ? ORDER BY z.id',
        (einheit['id'],)).fetchall()
    return render_template('zaehler_liste.html', einheit=einheit, zaehler=zaehler, form=form or {}, fehler=fehler,
                           arten=zaehlerkatalog.ZAEHLERARTEN, art_name=zaehlerkatalog.art_name,
                           einheiten=zaehlerkatalog.EINHEITEN, standard_einheit=zaehlerkatalog.STANDARD_EINHEIT,
                           kuerzel=zaehlerkatalog.art_kuerzel, einheit_anzeige=zaehlerkatalog.zaehler_einheit,
                           max_standort=zaehlerkatalog.MAX_STANDORT, max_pruefziffer=zaehlerkatalog.MAX_PRUEFZIFFER,
                           archiviert=ist_archiviert(einheit)), 400 if fehler else 200


@bp.route('/einheiten/<int:id>/zaehler', methods=['GET', 'POST'])
def zaehler_liste(id):
    einheit = lade_zaehler_einheit(id)
    if request.method == 'GET':
        return zeige_zaehlerliste(einheit)
    if ist_archiviert(einheit):
        abort(409)
    art = request.form.get('zaehler_art', '')
    nummer = request.form.get('zaehler_nummer', '').strip()
    fehler = None
    if art not in zaehlerkatalog.ZAEHLERARTEN:
        fehler = 'Bitte eine gültige Zählerart wählen.'
    elif not nummer:
        fehler = 'Die Zählernummer ist ein Pflichtfeld.'
    elif len(nummer) > 50:
        fehler = 'Die Zählernummer darf höchstens 50 Zeichen lang sein.'
    if not fehler:
        zeinheit, standort, pruefziffer, fehler = zaehlerkatalog.pruefe_zaehlerfelder(
            art, request.form.get('zaehler_einheit'), request.form.get('zaehler_standort'),
            request.form.get('zaehler_pruefziffer'))
    if fehler:
        return zeige_zaehlerliste(einheit, request.form, fehler)
    db = get_db()
    with db:
        db.execute('INSERT INTO zaehler(wohneinheit_id, art, nummer, angelegt_am, einheit, standort, pruefziffer) '
                   'VALUES (?,?,?,?,?,?,?)', (id, art, nummer, heute(), zeinheit, standort, pruefziffer))
    flash('Zähler angelegt.')
    return redirect(url_for('main.zaehler_liste', id=id))


def zeige_zaehler(zaehler, form=None, fehler=None, tausch_form=None, tausch_fehler=None):
    db = get_db()
    rows = db.execute('SELECT * FROM zaehlerstand WHERE zaehler_id = ? ORDER BY datum', (zaehler['id'],)).fetchall()
    ablesungen, vorher = [], None
    for r in rows:
        ablesungen.append({'row': r, 'verbrauch': None if vorher is None else r['stand_milli'] - vorher})
        vorher = r['stand_milli']
    nach = zaehlerkatalog.nachfolger(db, zaehler['id'])
    vor = zaehlerkatalog.vorgaenger(db, zaehler['id'])
    return render_template('zaehler_detail.html', zaehler=zaehler, ablesungen=ablesungen, form=form or {},
                           fehler=fehler, art_name=zaehlerkatalog.art_name, archiviert=ist_archiviert(zaehler),
                           nachfolger=nach, vorgaenger=vor, tausch_form=tausch_form or {},
                           einheiten=zaehlerkatalog.EINHEITEN, zulaessig=zaehlerkatalog.ZULAESSIGE_EINHEITEN,
                           einheit_anzeige=zaehlerkatalog.zaehler_einheit,
                           max_standort=zaehlerkatalog.MAX_STANDORT, max_pruefziffer=zaehlerkatalog.MAX_PRUEFZIFFER,
                           tausch_fehler=tausch_fehler,
                           ausbau=rows[-1]['datum'] if nach and rows else None,
                           einbau=rows[0]['datum'] if vor and rows else None), \
        400 if fehler or tausch_fehler else 200


@bp.get('/zaehler/<int:id>')
def zaehler_detail(id):
    return zeige_zaehler(lade_zaehler(id))


@bp.post('/zaehler/<int:id>/ablesungen')
def ablesung_neu(id):
    zaehler = lade_zaehler(id)
    if ist_archiviert(zaehler):
        abort(409)
    db = get_db()
    datum, milli, notiz, fehler = zaehlerkatalog.pruefe_ablesung(db, id, request.form)
    if fehler:
        return zeige_zaehler(zaehler, request.form, fehler)
    with db:
        db.execute('INSERT INTO zaehlerstand(zaehler_id, datum, stand_milli, notiz) VALUES (?,?,?,?)',
                   (id, datum, milli, notiz))
    flash('Ablesung gespeichert.')
    return redirect(url_for('main.zaehler_detail', id=id))


@bp.post('/zaehler/<int:id>/tausch')
def zaehler_tausch(id):
    zaehler = lade_zaehler(id)
    if ist_archiviert(zaehler):
        abort(409)
    db = get_db()
    if zaehlerkatalog.nachfolger(db, id):
        return zeige_zaehler(zaehler, tausch_form=request.form,
                             tausch_fehler='Der Zähler ist bereits ausgebaut und kann nicht erneut getauscht werden.')
    datum, endstand, nummer, startstand, fehler = zaehlerkatalog.pruefe_tausch(db, zaehler, request.form)
    if not fehler:
        zeinheit, standort, pruefziffer, fehler = zaehlerkatalog.pruefe_zaehlerfelder(
            zaehler['art'], request.form.get('tausch_einheit') or zaehlerkatalog.einheit_schluessel(
                zaehler['art'], zaehler['einheit']),
            request.form.get('tausch_standort'), request.form.get('tausch_pruefziffer'))
    if fehler:
        return zeige_zaehler(zaehler, tausch_form=request.form, tausch_fehler=fehler)
    with db:
        db.execute('INSERT INTO zaehlerstand(zaehler_id, datum, stand_milli, notiz) VALUES (?,?,?,?)',
                   (id, datum, endstand, 'Ausbau'))
        neu = db.execute('INSERT INTO zaehler(wohneinheit_id, art, nummer, angelegt_am, vorgaenger_id, einheit, '
                         'standort, pruefziffer) VALUES (?,?,?,?,?,?,?,?)',
                         (zaehler['wohneinheit_id'], zaehler['art'], nummer, heute(), id, zeinheit, standort,
                          pruefziffer)).lastrowid
        db.execute('INSERT INTO zaehlerstand(zaehler_id, datum, stand_milli, notiz) VALUES (?,?,?,?)',
                   (neu, datum, startstand, 'Einbau'))
    flash('Zähler getauscht.')
    return redirect(url_for('main.zaehler_detail', id=neu))


@bp.route('/zaehler/<int:id>/bearbeiten', methods=['GET', 'POST'])
def zaehler_bearbeiten(id):
    zaehler = lade_zaehler(id)
    archiviert = ist_archiviert(zaehler)
    form, fehler = {'zaehler_art': zaehler['art'], 'zaehler_einheit': zaehler['einheit'] or '',
                    'zaehler_nummer': zaehler['nummer'], 'zaehler_standort': zaehler['standort'] or '',
                    'zaehler_pruefziffer': zaehler['pruefziffer'] or ''}, None
    if request.method == 'POST':
        if archiviert:
            abort(409)
        form = request.form
        art = form.get('zaehler_art', '')
        nummer = form.get('zaehler_nummer', '').strip()
        if art not in zaehlerkatalog.ZAEHLERARTEN:
            fehler = 'Bitte eine gültige Zählerart wählen.'
        elif not nummer:
            fehler = 'Die Zählernummer ist ein Pflichtfeld.'
        elif len(nummer) > 50:
            fehler = 'Die Zählernummer darf höchstens 50 Zeichen lang sein.'
        if not fehler:
            zeinheit, standort, pruefziffer, fehler = zaehlerkatalog.pruefe_zaehlerfelder(
                art, form.get('zaehler_einheit'), form.get('zaehler_standort'), form.get('zaehler_pruefziffer'))
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE zaehler SET art = ?, nummer = ?, einheit = ?, standort = ?, pruefziffer = ? '
                           'WHERE id = ?', (art, nummer, zeinheit, standort, pruefziffer, id))
            flash('Zähler gespeichert.')
            return redirect(url_for('main.zaehler_liste', id=zaehler['wohneinheit_id']))
    return render_template('zaehler_bearbeiten.html', zaehler=zaehler, form=form, fehler=fehler,
                           arten=zaehlerkatalog.ZAEHLERARTEN, einheiten=zaehlerkatalog.EINHEITEN,
                           kuerzel=zaehlerkatalog.art_kuerzel,
                           max_standort=zaehlerkatalog.MAX_STANDORT, max_pruefziffer=zaehlerkatalog.MAX_PRUEFZIFFER,
                           archiviert=archiviert), 400 if fehler else 200


@bp.route('/zaehlerstaende/<int:id>/bearbeiten', methods=['GET', 'POST'])
def ablesung_bearbeiten(id):
    stand = one_or_404('SELECT * FROM zaehlerstand WHERE id = ?', id)
    zaehler = lade_zaehler(stand['zaehler_id'])
    archiviert = ist_archiviert(zaehler)
    form, fehler = {'ablesung_datum': stand['datum'], 'ablesung_stand': input_number(Decimal(stand['stand_milli']) / 1000),
                    'ablesung_notiz': stand['notiz'] or ''}, None
    if request.method == 'POST':
        if archiviert:
            abort(409)
        db = get_db()
        datum, milli, notiz, fehler = zaehlerkatalog.pruefe_ablesung(db, zaehler['id'], request.form, ausser_id=id)
        form = request.form
        if not fehler:
            with db:
                db.execute('UPDATE zaehlerstand SET datum = ?, stand_milli = ?, notiz = ? WHERE id = ?',
                           (datum, milli, notiz, id))
            flash('Ablesung gespeichert.')
            return redirect(url_for('main.zaehler_detail', id=zaehler['id']))
    return render_template('ablesung_bearbeiten.html', zaehler=zaehler, form=form, fehler=fehler,
                           art_name=zaehlerkatalog.art_name, archiviert=archiviert,
                           einheit_anzeige=zaehlerkatalog.zaehler_einheit), 400 if fehler else 200


# Mietkonto: Zahlungen und offene Posten

def konto_heute():
    """Heutiges Datum für das Mietkonto; in Tests über die Konfiguration HEUTE (ISO) injizierbar."""
    return date.fromisoformat(current_app.config.get('HEUTE') or heute())


def nk_aenderungen(vertrag_id=None):
    """Datierte Vorauszahlungsänderungen: Vertrags-ID -> Liste (Gültig-ab, Betrag in Cent)."""
    sql = 'SELECT vertrag_id, gueltig_ab, betrag_cent FROM nk_vorauszahlung_aenderung'
    rows = get_db().execute(sql + (' WHERE vertrag_id = ?' if vertrag_id else ''),
                            (vertrag_id,) if vertrag_id else ()).fetchall()
    ergebnis = {}
    for r in rows:
        ergebnis.setdefault(r['vertrag_id'], []).append((r['gueltig_ab'], r['betrag_cent']))
    return ergebnis


def aktueller_nk_betrag(vertrag, aenderungen):
    """Im aktuellen Monat gültige Nebenkostenvorauszahlung (Cent)."""
    h = konto_heute()
    return abrechnung.nk_betrag_im_monat(vertrag['nk_vorauszahlung_cent'], aenderungen, h.year, h.month)


def naechster_monatserster():
    h = konto_heute()
    return date(h.year + (h.month == 12), h.month % 12 + 1, 1)


def lade_vertrag_konto(id):
    return one_or_404(
        'SELECT v.*, m.vorname, m.nachname, m.archiviert_am AS mieter_archiviert_am, w.bezeichnung AS einheit, '
        'i.bezeichnung AS immobilie, w.archiviert_am AS einheit_archiviert_am, '
        'i.archiviert_am AS immobilie_archiviert_am FROM mietvertrag v JOIN mieter m ON m.id = v.mieter_id '
        'JOIN wohneinheit w ON w.id = v.wohneinheit_id JOIN immobilie i ON i.id = w.immobilie_id WHERE v.id = ?', id)


def konto_archiviert(vertrag):
    return bool(vertrag['mieter_archiviert_am'] or vertrag['einheit_archiviert_am']
                or vertrag['immobilie_archiviert_am'])


def konto_berechnen(vertrag, zahlungen, aenderungen=None):
    return mietkonto.mietkonto(vertrag['beginn'], vertrag['ende'], vertrag['kaltmiete_cent'],
                               vertrag['nk_vorauszahlung_cent'], zahlungen, konto_heute(),
                               aenderungen.get(vertrag['id'], ()) if aenderungen is not None
                               else nk_aenderungen(vertrag['id']).get(vertrag['id'], ()))


def pruefe_zahlung(form):
    """Validierung von Datum, Betrag und Notiz; liefert (datum, cent, notiz, Fehler)."""
    fehler = []
    datum = None
    if not form.get('zahlung_datum', '').strip():
        fehler.append('Das Datum ist ein Pflichtfeld.')
    else:
        datum = parse_date(form['zahlung_datum'])
        if datum is None:
            fehler.append('Das Datum ist ungültig.')
    cent = None
    if not form.get('zahlung_betrag', '').strip():
        fehler.append('Der Betrag ist ein Pflichtfeld.')
    else:
        wert = parse_decimal(form['zahlung_betrag'])
        if wert is None or wert <= 0 or wert >= 10 ** 9 or wert != wert.quantize(Decimal('0.01')):
            fehler.append('Der Betrag muss eine Zahl größer 0 mit höchstens 2 Nachkommastellen sein.')
        else:
            cent = int((wert * 100).to_integral_value())
    notiz = form.get('zahlung_notiz', '').strip()
    if len(notiz) > 200:
        fehler.append('Die Notiz darf höchstens 200 Zeichen lang sein.')
    return (datum.isoformat() if datum else None), cent, notiz, fehler


def zeige_konto(vertrag, form=None, fehler=None):
    zahlungen = get_db().execute('SELECT * FROM zahlung WHERE mietvertrag_id = ? ORDER BY datum, id',
                                 (vertrag['id'],)).fetchall()
    konto = konto_berechnen(vertrag, zahlungen)
    offen = mietkonto.offene_monate(konto)
    aeltester = (offen[0]['jahr'], offen[0]['monat']) if offen and not konto_archiviert(vertrag) else None
    jahr_heute = konto_heute().year
    jahre = {}
    for m in konto['monate']:
        j = jahre.setdefault(m['jahr'], {'jahr': m['jahr'], 'monate': [], 'soll': 0, 'getilgt': 0, 'offen': 0})
        j['monate'].append(m)
        for feld in ('soll', 'getilgt', 'offen'):
            j[feld] += m[feld]
    for j in jahre.values():
        j['geoeffnet'] = j['jahr'] == jahr_heute or j['offen'] > 0
    zahlungsjahre = {}
    for z in zahlungen:
        zj = zahlungsjahre.setdefault(int(z['datum'][:4]), {'jahr': int(z['datum'][:4]), 'zahlungen': [], 'summe': 0})
        zj['zahlungen'].append(z)
        zj['summe'] += z['betrag_cent']
    for zj in zahlungsjahre.values():
        zj['geoeffnet'] = zj['jahr'] == jahr_heute or (zj['jahr'] in jahre and jahre[zj['jahr']]['offen'] > 0)
    return render_template('konto.html', v=vertrag, konto=konto, aeltester=aeltester, zahlungen=zahlungen, form=form or {},
                           jahre=list(jahre.values()), zahlungsjahre=list(zahlungsjahre.values()),
                           fehler=fehler, archiviert=konto_archiviert(vertrag)), 400 if fehler else 200


@bp.get('/vertraege/<int:id>/konto')
def vertrag_konto(id):
    return zeige_konto(lade_vertrag_konto(id))


@bp.post('/vertraege/<int:id>/zahlungen')
def zahlung_neu(id):
    vertrag = lade_vertrag_konto(id)
    if konto_archiviert(vertrag):
        abort(409)
    datum, cent, notiz, fehler = pruefe_zahlung(request.form)
    if fehler:
        return zeige_konto(vertrag, request.form, fehler)
    db = get_db()
    with db:
        db.execute('INSERT INTO zahlung(mietvertrag_id, datum, betrag_cent, notiz, angelegt_am) VALUES (?,?,?,?,?)',
                   (id, datum, cent, notiz or None, heute()))
    flash('Zahlung gespeichert.')
    return redirect(url_for('main.vertrag_konto', id=id))


def buchungsdatum(vertrag, m):
    """Monatserster des Monats, frühestens der Vertragsbeginn (ISO)."""
    return max(date(m['jahr'], m['monat'], 1).isoformat(), vertrag['beginn'])


def monat_text(m):
    return f"{m['monat']:02d}/{m['jahr']}"


def bestaetigung_plan(vertrag):
    """Zu buchende Monate: (Kontoauszug, offene Monate)."""
    zahlungen = get_db().execute('SELECT * FROM zahlung WHERE mietvertrag_id = ?', (vertrag['id'],)).fetchall()
    konto = konto_berechnen(vertrag, zahlungen)
    return mietkonto.offene_monate(konto)


def bestaetigung_auswahl(vertrag, werte):
    """Ermittelt aus monat/alle die zu buchenden Monate; liefert (Monate, Fehler)."""
    offen = bestaetigung_plan(vertrag)
    if werte.get('alle') == '1':
        return (offen, None) if offen else ([], 'Es gibt keinen offenen Monat zu bestätigen.')
    text = (werte.get('monat') or '').strip()
    treffer = re.fullmatch(r'(\d{4})-(\d{2})', text)
    if not treffer or not 1 <= int(treffer.group(2)) <= 12:
        return [], 'Der Monat ist ungültig (erwartet JJJJ-MM).'
    if not offen or (offen[0]['jahr'], offen[0]['monat']) != (int(treffer.group(1)), int(treffer.group(2))):
        return [], 'Dieser Monat ist nicht (mehr) der älteste offene Monat; es wurde nichts gebucht.'
    return offen[:1], None


def bestaetigung_ziel(werte, id):
    return 'offene-posten' if werte.get('zurueck') == 'offene-posten' else None


@bp.route('/vertraege/<int:id>/konto/bestaetigen', methods=['GET', 'POST'])
def konto_bestaetigen(id):
    vertrag = lade_vertrag_konto(id)
    if konto_archiviert(vertrag):
        abort(409)
    werte = request.form if request.method == 'POST' else request.args
    zurueck = bestaetigung_ziel(werte, id)
    abbruch = url_for('main.offene_posten') if zurueck else url_for('main.vertrag_konto', id=id)
    db = get_db()
    if request.method == 'POST':
        db.execute('BEGIN IMMEDIATE')
    monate, fehler = bestaetigung_auswahl(vertrag, werte)
    if fehler:
        db.rollback()
        return render_template('konto_bestaetigen.html', v=vertrag, fehler=[fehler], abbruch=abbruch), 400
    gesamt = sum(m['offen'] for m in monate)
    if request.method == 'GET':
        return render_template('konto_bestaetigen.html', v=vertrag, fehler=None, abbruch=abbruch, monate=monate,
                               gesamt=gesamt, monat_text=monat_text, buchungsdatum=lambda m: buchungsdatum(vertrag, m),
                               alle=werte.get('alle') == '1', zurueck=zurueck)
    with db:
        for m in monate:
            db.execute('INSERT INTO zahlung(mietvertrag_id, datum, betrag_cent, notiz, angelegt_am) VALUES (?,?,?,?,?)',
                       (id, buchungsdatum(vertrag, m), m['offen'], f'Monat {monat_text(m)} bestätigt', heute()))
    if len(monate) == 1 and werte.get('alle') != '1':
        flash(f'Zahlung für {monat_text(monate[0])} über {eur(gesamt)} gebucht.', 'bestaetigung')
    else:
        flash(f'{len(monate)} Zahlungen über insgesamt {eur(gesamt)} gebucht.', 'bestaetigung')
    return redirect(url_for('main.offene_posten') if zurueck else url_for('main.vertrag_konto', id=id))


@bp.route('/zahlungen/<int:id>/bearbeiten', methods=['GET', 'POST'])
def zahlung_bearbeiten(id):
    zahlung = one_or_404('SELECT * FROM zahlung WHERE id = ?', id)
    vertrag = lade_vertrag_konto(zahlung['mietvertrag_id'])
    archiviert = konto_archiviert(vertrag)
    form, fehler = {'zahlung_datum': zahlung['datum'], 'zahlung_betrag': input_cents(zahlung['betrag_cent']),
                    'zahlung_notiz': zahlung['notiz'] or ''}, None
    if request.method == 'POST':
        if archiviert:
            abort(409)
        form = request.form
        datum, cent, notiz, fehler = pruefe_zahlung(form)
        if not fehler:
            db = get_db()
            with db:
                db.execute('UPDATE zahlung SET datum = ?, betrag_cent = ?, notiz = ? WHERE id = ?',
                           (datum, cent, notiz or None, id))
            flash('Zahlung gespeichert.')
            return redirect(url_for('main.vertrag_konto', id=vertrag['id']))
    return render_template('zahlung_bearbeiten.html', v=vertrag, form=form, fehler=fehler,
                           archiviert=archiviert), 400 if fehler else 200


@bp.get('/offene-posten')
def offene_posten():
    db = get_db()
    vertraege = db.execute(
        'SELECT v.*, m.vorname, m.nachname, w.bezeichnung AS einheit, i.bezeichnung AS immobilie, '
        'm.archiviert_am AS mieter_archiviert_am, w.archiviert_am AS einheit_archiviert_am, '
        'i.archiviert_am AS immobilie_archiviert_am '
        'FROM mietvertrag v JOIN mieter m ON m.id = v.mieter_id JOIN wohneinheit w ON w.id = v.wohneinheit_id '
        'JOIN immobilie i ON i.id = w.immobilie_id').fetchall()
    zahlungen = {}
    for z in db.execute('SELECT * FROM zahlung'):
        zahlungen.setdefault(z['mietvertrag_id'], []).append(z)
    aenderungen = nk_aenderungen()
    zeilen = []
    for v in vertraege:
        konto = konto_berechnen(v, zahlungen.get(v['id'], []), aenderungen)
        if konto['rueckstand'] > 0:
            erster = mietkonto.offene_monate(konto)[0]
            zeilen.append({'v': v, 'rueckstand': konto['rueckstand'], 'monat': konto['aeltester_offener_monat'],
                           'monat_iso': f"{erster['jahr']}-{erster['monat']:02d}",
                           'aktiv': not (v['mieter_archiviert_am'] or v['einheit_archiviert_am']
                                         or v['immobilie_archiviert_am'])})
    zeilen.sort(key=lambda z: (-z['rueckstand'], z['v']['id']))
    return render_template('offene_posten.html', zeilen=zeilen, summe=sum(z['rueckstand'] for z in zeilen))


# Vorauszahlungsänderungen mit Gültigkeitsdatum

def pruefe_vorauszahlung(form, vertrag, ausser_id=None):
    """Validierung von Betrag und Gültig-ab; liefert (Gültig-ab ISO, Cent, Fehler)."""
    fehler = []
    cent = None
    if not form.get('va_betrag', '').strip():
        fehler.append('Der Betrag ist ein Pflichtfeld.')
    else:
        wert = parse_decimal(form['va_betrag'])
        if wert is None or wert < 0 or wert >= 10 ** 9 or wert != wert.quantize(Decimal('0.01')):
            fehler.append('Der Betrag muss eine Zahl von mindestens 0 mit höchstens 2 Nachkommastellen sein.')
        else:
            cent = int((wert * 100).to_integral_value())
    gueltig_ab = None
    if not form.get('va_gueltig_ab', '').strip():
        fehler.append('Gültig ab ist ein Pflichtfeld.')
    else:
        datum = parse_date(form['va_gueltig_ab'])
        if datum is None:
            fehler.append('Gültig ab ist kein gültiges Datum.')
        elif datum.day != 1 or datum < naechster_monatserster():
            fehler.append('Gültig ab muss der Erste eines künftigen Monats sein.')
        elif vertrag['ende'] and datum.isoformat() > vertrag['ende']:
            fehler.append('Gültig ab darf nicht nach dem Vertragsende liegen.')
        elif get_db().execute('SELECT 1 FROM nk_vorauszahlung_aenderung WHERE vertrag_id = ? AND gueltig_ab = ? '
                              'AND id != ?', (vertrag['id'], datum.isoformat(), ausser_id or 0)).fetchone():
            fehler.append('Für dieses Gültig-ab gibt es bereits eine Änderung dieses Vertrags.')
        else:
            gueltig_ab = datum.isoformat()
    return gueltig_ab, cent, fehler


def zeige_vorauszahlung_form(vertrag, form, fehler, aenderung=None):
    return render_template('vorauszahlung_form.html', v=vertrag, form=form, fehler=fehler, aenderung=aenderung,
                           archiviert=konto_archiviert(vertrag)), 400 if fehler else 200


def grundlage_jahr(text):
    jahr = parse_int(text)
    return jahr if jahr is not None and 2000 <= jahr <= 2100 else None


@bp.route('/vertraege/<int:id>/vorauszahlung', methods=['GET', 'POST'])
def vorauszahlung_neu(id):
    vertrag = lade_vertrag_konto(id)
    if request.method == 'GET':
        form = {'va_betrag': request.args.get('betrag', ''), 'va_gueltig_ab': naechster_monatserster().isoformat(),
                'grundlage_jahr': grundlage_jahr(request.args.get('grundlage_jahr')) or ''}
        return zeige_vorauszahlung_form(vertrag, form, None)
    if konto_archiviert(vertrag):
        abort(409)
    gueltig_ab, cent, fehler = pruefe_vorauszahlung(request.form, vertrag)
    if fehler:
        return zeige_vorauszahlung_form(vertrag, request.form, fehler)
    db = get_db()
    with db:
        db.execute('INSERT INTO nk_vorauszahlung_aenderung(vertrag_id, gueltig_ab, betrag_cent, grundlage_jahr, '
                   'erstellt_am) VALUES (?,?,?,?,?)',
                   (id, gueltig_ab, cent, grundlage_jahr(request.form.get('grundlage_jahr')), heute()))
    flash('Vorauszahlung gespeichert.')
    return redirect(url_for('main.vertrag_detail', id=id))


@bp.route('/vorauszahlungen/<int:id>/bearbeiten', methods=['GET', 'POST'])
def vorauszahlung_bearbeiten(id):
    aenderung = one_or_404('SELECT * FROM nk_vorauszahlung_aenderung WHERE id = ?', id)
    vertrag = lade_vertrag_konto(aenderung['vertrag_id'])
    if aenderung['gueltig_ab'] < naechster_monatserster().isoformat():
        abort(409)
    if request.method == 'GET':
        form = {'va_betrag': input_cents(aenderung['betrag_cent']), 'va_gueltig_ab': aenderung['gueltig_ab']}
        return zeige_vorauszahlung_form(vertrag, form, None, aenderung)
    if konto_archiviert(vertrag):
        abort(409)
    gueltig_ab, cent, fehler = pruefe_vorauszahlung(request.form, vertrag, id)
    if fehler:
        return zeige_vorauszahlung_form(vertrag, request.form, fehler, aenderung)
    db = get_db()
    with db:
        db.execute('UPDATE nk_vorauszahlung_aenderung SET gueltig_ab = ?, betrag_cent = ? WHERE id = ?',
                   (gueltig_ab, cent, id))
    flash('Vorauszahlung gespeichert.')
    return redirect(url_for('main.vertrag_detail', id=vertrag['id']))
