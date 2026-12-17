"""Daten des Anschreibens zur Nebenkostenabrechnung (PDF-Seite 1 und HTML-Vorschau)."""
from datetime import timedelta

from .formatting import format_date, format_eur
from .vermieter import STANDARD_FRIST, iban_gruppen

BELEGEINSICHT = 'Die Belege können nach Vereinbarung eingesehen werden.'


def _absaetze(text, jahr):
    text = text.replace('{jahr}', str(jahr)).replace('\r', '')
    return [b.strip() for b in text.split('\n\n') if b.strip()]


def anschreiben_daten(jahr, v, immobilie, vermieter, heute, summe_kosten_cent, nv_satz=None):
    """Liefert die Inhalte des Anschreibens. heute: date; v: Vertragseintrag der Abrechnung."""
    vm = vermieter
    frist = vm.get('zahlungsfrist_tage') or STANDARD_FRIST
    faellig = format_date((heute + timedelta(days=frist)).isoformat())
    ist = v.get('vorauszahlung_ist_cent')
    abzug = v['vorauszahlung_cent'] if ist is None else ist
    saldo = summe_kosten_cent - abzug
    betrag = format_eur(abs(saldo))
    zeitraum = f'{format_date(v["von"])} bis {format_date(v["bis"])}'
    text = (vm.get('anschreiben_text') or '').strip()
    einleitung = _absaetze(text, jahr) if text else [f'anbei erhalten Sie die Nebenkostenabrechnung für den Zeitraum {zeitraum}.']
    konto = None
    if saldo > 0:
        label = 'Nachzahlung'
        zahlung = f'Bitte überweisen Sie den Betrag von {betrag} bis zum {faellig} auf folgendes Konto:'
        konto = [('Kontoinhaber', vm['kontoinhaber']), ('IBAN', iban_gruppen(vm['iban']))]
        if vm.get('bank'):
            konto.append(('Bank', vm['bank']))
    elif saldo < 0:
        label = 'Guthaben'
        zahlung = f'Das Guthaben von {betrag} erstatten wir Ihnen bis zum {faellig} bzw. verrechnen es mit der nächsten Miete.'
    else:
        label = 'Ergebnis'
        zahlung = 'Es ergibt sich weder eine Nachzahlung noch ein Guthaben.'
    name = f'{v["vorname"]} {v["nachname"]}'
    return {
        'absender_zeile': f'{vm["name"]} · {vm["strasse"]} · {vm["plz"]} {vm["ort"]}',
        'absender_block': [z for z in (vm['name'], vm['strasse'], f'{vm["plz"]} {vm["ort"]}',
                                       f'Telefon {vm["telefon"]}' if vm.get('telefon') else '',
                                       f'E-Mail {vm["email"]}' if vm.get('email') else '') if z],
        'empfaenger': [name, immobilie['strasse'], v['einheit'], f'{immobilie["plz"]} {immobilie["ort"]}'],
        'ort_datum': f'{vm["ort"]}, {heute.strftime("%d.%m.%Y")}',
        'betreff': f'Nebenkostenabrechnung {jahr} für {v["einheit"]}, {immobilie["strasse"]}',
        'anrede': f'Sehr geehrte/r {name},',
        'einleitung': einleitung,
        'uebersicht': [('Ihr Anteil an den Betriebskosten', format_eur(summe_kosten_cent)),
                       ('Abzüglich geleistete Vorauszahlungen', format_eur(abzug))],
        'ergebnis_label': label, 'ergebnis_betrag': betrag, 'saldo_cent': saldo,
        'zahlung': zahlung, 'konto': konto, 'nv_satz': nv_satz, 'faellig': faellig,
        'belegeinsicht': BELEGEINSICHT, 'abschluss': 'Mit freundlichen Grüßen', 'vermieter_name': vm['name'],
    }
