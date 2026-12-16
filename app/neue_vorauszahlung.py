"""Ausweis der neuen monatlichen Vorauszahlung in der Nebenkostenabrechnung (Option je Immobilie und Jahr)."""
from .abrechnung import vorschlag_vorauszahlung
from .formatting import format_fixed


def vorschlag_cent(v, jahrestage):
    """Kosten ÷ 12, auf volle Euro aufgerundet (Cent)."""
    return vorschlag_vorauszahlung(v['anteil_cent'], jahrestage, v['tage'])


def gueltig_ab(heute):
    """01.01. des Jahres nach dem Ausstellungsdatum (ISO)."""
    return f'{heute.year + 1}-01-01'


def satz(heute, cent):
    return (f'Ihre neue monatliche Vorauszahlung beträgt ab dem 01.01.{heute.year + 1}: '
            f'{format_fixed(cent / 100)} EUR.')


def lade(db, immobilie_id, jahr):
    """(aktiv, {vertrag_id: Cent}) der gespeicherten Einstellung."""
    row = db.execute('SELECT aktiv FROM nk_neue_vorauszahlung_option WHERE immobilie_id = ? AND jahr = ?',
                     (immobilie_id, jahr)).fetchone()
    betraege = {r['vertrag_id']: r['betrag_cent'] for r in db.execute(
        'SELECT vertrag_id, betrag_cent FROM nk_neue_vorauszahlung_betrag WHERE immobilie_id = ? AND jahr = ?',
        (immobilie_id, jahr))}
    return bool(row and row['aktiv']), betraege


def betrag_je_vertrag(vertraege, jahrestage, gespeichert):
    """{vertrag_id: Cent}: gespeicherter Betrag, sonst Vorschlag."""
    return {v['id']: gespeichert.get(v['id'], vorschlag_cent(v, jahrestage)) for v in vertraege}
