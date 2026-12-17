"""Ausweis der neuen monatlichen Vorauszahlung in der Nebenkostenabrechnung (Option je Immobilie und Jahr, je Vertrag überschreibbar)."""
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


def vertrag_aktiv(db, vertrag_id, immobilie_id, jahr):
    """Option des Vertrags (Einzelabrechnung), sonst die der Immobilie."""
    row = db.execute('SELECT aktiv FROM nk_neue_vorauszahlung_vertrag WHERE vertrag_id = ? AND jahr = ?',
                     (vertrag_id, jahr)).fetchone()
    if row is not None:
        return bool(row['aktiv'])
    return lade(db, immobilie_id, jahr)[0]


def speichere_immobilie(db, immobilie_id, jahr, aktiv):
    """Option der Immobilie; Vertragsoptionen des Jahres entfallen, damit die Einstellung für alle wirkt."""
    db.execute('INSERT INTO nk_neue_vorauszahlung_option(immobilie_id, jahr, aktiv) VALUES (?, ?, ?) '
               'ON CONFLICT(immobilie_id, jahr) DO UPDATE SET aktiv = excluded.aktiv', (immobilie_id, jahr, aktiv))
    db.execute('DELETE FROM nk_neue_vorauszahlung_vertrag WHERE jahr = ? AND vertrag_id IN '
               '(SELECT v.id FROM mietvertrag v JOIN wohneinheit w ON w.id = v.wohneinheit_id WHERE w.immobilie_id = ?)',
               (jahr, immobilie_id))


def speichere_vertrag(db, immobilie_id, vertrag_id, jahr, aktiv, cent):
    db.execute('INSERT INTO nk_neue_vorauszahlung_vertrag(vertrag_id, jahr, aktiv) VALUES (?, ?, ?) '
               'ON CONFLICT(vertrag_id, jahr) DO UPDATE SET aktiv = excluded.aktiv', (vertrag_id, jahr, aktiv))
    db.execute('INSERT INTO nk_neue_vorauszahlung_betrag(immobilie_id, jahr, vertrag_id, betrag_cent) '
               'VALUES (?, ?, ?, ?) ON CONFLICT(immobilie_id, jahr, vertrag_id) DO UPDATE SET '
               'betrag_cent = excluded.betrag_cent', (immobilie_id, jahr, vertrag_id, cent))
