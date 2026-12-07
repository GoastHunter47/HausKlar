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
