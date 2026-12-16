"""Fester Kostenartenkatalog; die Umlagefähigkeit ergibt sich ausschließlich aus der Kostenart."""

# Schlüssel, Anzeige, umlagefähig
KOSTENARTEN = (
    ('grundsteuer', 'Grundsteuer', True),
    ('wasser', 'Wasserversorgung', True),
    ('abwasser', 'Entwässerung', True),
    ('heizung', 'Heizung', True),
    ('warmwasser', 'Warmwasser', True),
    ('aufzug', 'Aufzug', True),
    ('strassenreinigung', 'Straßenreinigung', True),
    ('muell', 'Müllbeseitigung', True),
    ('gebaeudereinigung', 'Gebäudereinigung/Ungezieferbekämpfung', True),
    ('garten', 'Gartenpflege', True),
    ('beleuchtung', 'Allgemeinstrom/Beleuchtung', True),
    ('schornstein', 'Schornsteinreinigung', True),
    ('versicherung', 'Sach- und Haftpflichtversicherung', True),
    ('hauswart', 'Hauswart', True),
    ('antenne', 'Antenne/Kabelanschluss', True),
    ('waeschepflege', 'Wascheinrichtungen', True),
    ('sonstige_bk', 'Sonstige Betriebskosten', True),
    ('instandhaltung', 'Instandhaltung/Reparaturen', False),
    ('verwaltung', 'Verwaltung', False),
    ('sonstiges', 'Sonstiges (nicht umlagefähig)', False),
)

KOSTENART_NAMEN = {k: name for k, name, _ in KOSTENARTEN}
UMLAGEFAEHIG = {k: umlage for k, _, umlage in KOSTENARTEN}

EIGEN_PRAEFIX = 'ka-'
EIGEN_NAME_MAX = 60


def eigene_kostenarten(db, immobilie_id):
    """Eigene Kostenarten der Immobilie als (Schlüssel 'ka-<id>', Name, True); immer umlagefähig."""
    return [(f'{EIGEN_PRAEFIX}{r[0]}', r[1], True) for r in db.execute(
        'SELECT id, name FROM eigene_kostenart WHERE immobilie_id = ? ORDER BY id', (immobilie_id,))]


def kostenarten_der_immobilie(db, immobilie_id):
    """Feste Kostenarten gefolgt von den eigenen der Immobilie."""
    return KOSTENARTEN + tuple(eigene_kostenarten(db, immobilie_id))
