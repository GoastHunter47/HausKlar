"""Vermieterdaten (eine Zeile, id = 1): Validierung und Zugriff."""
import re
from datetime import datetime

from .db import get_db

STANDARD_FRIST = 30
STANDARD_TEXT = ('anbei erhalten Sie die Nebenkostenabrechnung für das Jahr {jahr}. Die Aufstellung der Kosten und '
                 'die Berechnung Ihres Anteils finden Sie auf den folgenden Seiten. Bei Fragen stehe ich Ihnen gern '
                 'zur Verfügung.')
FELDER = ('name', 'strasse', 'plz', 'ort', 'telefon', 'email', 'kontoinhaber', 'iban', 'bank')
PFLICHT = (('name', 'Name'), ('strasse', 'Straße'), ('plz', 'PLZ'), ('ort', 'Ort'), ('kontoinhaber', 'Kontoinhaber'),
           ('iban', 'IBAN'))
MAX_TEXT, MAX_FELD = 2000, 200


def iban_normal(text):
    return re.sub(r'\s+', '', text or '').upper()


def iban_gruppen(iban):
    return ' '.join(iban[i:i + 4] for i in range(0, len(iban), 4))


def iban_gueltig(iban):
    if not 15 <= len(iban) <= 34 or not re.fullmatch(r'[A-Z]{2}\d{2}[A-Z0-9]+', iban):
        return False
    umgestellt = iban[4:] + iban[:4]
    return int(''.join(str(int(c, 36)) for c in umgestellt)) % 97 == 1


def email_gueltig(email):
    lokal, at, domain = email.partition('@')
    return bool(lokal) and bool(at) and '@' not in domain and '.' in domain and not domain.startswith('.') \
        and not domain.endswith('.') and ' ' not in email


def lade():
    row = get_db().execute('SELECT * FROM vermieter WHERE id = 1').fetchone()
    return None if row is None else dict(row)


def formular(daten):
    """Formularwerte aus gespeicherten Daten oder Vorbelegung."""
    if daten is None:
        return {'vm_zahlungsfrist': str(STANDARD_FRIST), 'vm_anschreiben': STANDARD_TEXT}
    form = {f'vm_{k}': daten[k] or '' for k in FELDER}
    form['vm_iban'] = iban_gruppen(daten['iban'])
    form['vm_zahlungsfrist'] = str(daten['zahlungsfrist_tage'])
    form['vm_anschreiben'] = daten['anschreiben_text']
    return form


def pruefe(form):
    """Liefert (Werte, Fehler)."""
    werte = {k: form.get(f'vm_{k}', '').strip() for k in FELDER}
    werte['iban'] = iban_normal(form.get('vm_iban', ''))
    text = form.get('vm_anschreiben', '').replace('\r\n', '\n').strip()
    frist = form.get('vm_zahlungsfrist', '').strip()
    fehler = [f'{label} ist ein Pflichtfeld.' for k, label in PFLICHT if not werte[k]]
    for k, label in (('name', 'Name'), ('strasse', 'Straße'), ('ort', 'Ort'), ('telefon', 'Telefon'),
                     ('email', 'E-Mail'), ('kontoinhaber', 'Kontoinhaber'), ('bank', 'Bank')):
        if len(werte[k]) > MAX_FELD:
            fehler.append(f'{label} darf höchstens {MAX_FELD} Zeichen lang sein.')
    if werte['plz'] and not re.fullmatch(r'\d{5}', werte['plz']):
        fehler.append('Die PLZ muss aus genau 5 Ziffern bestehen.')
    if werte['email'] and not email_gueltig(werte['email']):
        fehler.append('Die E-Mail-Adresse ist ungültig.')
    if werte['iban'] and not iban_gueltig(werte['iban']):
        fehler.append('Die IBAN ist ungültig (Länge oder Prüfsumme).')
    if not re.fullmatch(r'\d{1,3}', frist) or not 1 <= int(frist) <= 90:
        fehler.append('Die Zahlungsfrist muss eine ganze Zahl von 1 bis 90 Tagen sein.')
    if len(text) > MAX_TEXT:
        fehler.append(f'Der Anschreibentext darf höchstens {MAX_TEXT} Zeichen lang sein.')
    werte['zahlungsfrist_tage'] = int(frist) if not fehler else None
    werte['anschreiben_text'] = text
    return werte, fehler


def speichere(werte):
    db = get_db()
    with db:
        db.execute(
            'INSERT INTO vermieter(id, name, strasse, plz, ort, telefon, email, kontoinhaber, iban, bank, '
            'zahlungsfrist_tage, anschreiben_text, geaendert_am) VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?) '
            'ON CONFLICT(id) DO UPDATE SET name=excluded.name, strasse=excluded.strasse, plz=excluded.plz, '
            'ort=excluded.ort, telefon=excluded.telefon, email=excluded.email, kontoinhaber=excluded.kontoinhaber, '
            'iban=excluded.iban, bank=excluded.bank, zahlungsfrist_tage=excluded.zahlungsfrist_tage, '
            'anschreiben_text=excluded.anschreiben_text, geaendert_am=excluded.geaendert_am',
            (werte['name'], werte['strasse'], werte['plz'], werte['ort'], werte['telefon'] or None,
             werte['email'] or None, werte['kontoinhaber'], werte['iban'], werte['bank'] or None,
             werte['zahlungsfrist_tage'], werte['anschreiben_text'], datetime.now().isoformat(timespec='seconds')))
