"""Beschreibungen der Umlageschlüssel: eingebaute Standardtexte; geänderte Texte liegen in umlageschluessel_beschreibung."""
from datetime import datetime

MAX_LAENGE = 1000

STANDARDTEXTE = {
    'wohnflaeche': 'Die Kosten werden im Verhältnis der Wohnfläche Ihrer Wohnung zur Gesamtwohnfläche aller Wohneinheiten '
                   'verteilt, zeitanteilig nach den Tagen Ihrer Mietzeit im Abrechnungsjahr.',
    'einheiten': 'Die Kosten werden zu gleichen Teilen auf alle Wohneinheiten verteilt, zeitanteilig nach den Tagen '
                 'Ihrer Mietzeit.',
    'personen': 'Die Kosten werden nach Personentagen verteilt: Personen im Haushalt mal Tage der Mietzeit, im '
                'Verhältnis zu den Personentagen aller Wohneinheiten.',
    'mea': 'Die Kosten werden im Verhältnis der Miteigentumsanteile Ihrer Wohnung zu den Gesamt-Miteigentumsanteilen '
           'der Wohnungseigentümergemeinschaft verteilt, zeitanteilig nach den Tagen Ihrer Mietzeit.',
    'verbrauch': 'Die Kosten werden nach dem gemessenen Verbrauch laut Zähler verteilt. Bei Heizung und Warmwasser wird '
                 'der eingestellte Anteil (0 bis 100 %) nach Verbrauch verteilt und der Rest nach Wohnfläche; '
                 'Wasser und Abwasser werden vollständig nach Verbrauch verteilt.',
    'individuell': 'Direkte Kostenweitergabe: Der Betrag eines Belegs wird vollständig der beim Beleg gewählten '
                   'Wohneinheit zugeordnet.',
}


def beschreibungen(db):
    """Schlüssel -> aktueller Text (gespeicherter Text, sonst Standardtext)."""
    gespeichert = {r[0]: r[1] for r in db.execute('SELECT schluessel, text FROM umlageschluessel_beschreibung')}
    return {k: gespeichert.get(k, standard) for k, standard in STANDARDTEXTE.items()}


def speichere(db, neu):
    zeit = datetime.now().isoformat(timespec='seconds')
    with db:
        for schluessel, text in neu.items():
            db.execute('INSERT INTO umlageschluessel_beschreibung(schluessel, text, geaendert_am) VALUES (?,?,?) '
                       'ON CONFLICT(schluessel) DO UPDATE SET text = excluded.text, geaendert_am = excluded.geaendert_am',
                       (schluessel, text, zeit))


def zuruecksetzen(db, schluessel):
    with db:
        db.execute('DELETE FROM umlageschluessel_beschreibung WHERE schluessel = ?', (schluessel,))
