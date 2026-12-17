import sqlite3

from flask import current_app, g

SCHEMA = '''
CREATE TABLE IF NOT EXISTS factory_metadata(version INTEGER);
CREATE TABLE IF NOT EXISTS immobilie(
    id INTEGER PRIMARY KEY,
    bezeichnung TEXT NOT NULL,
    strasse TEXT NOT NULL,
    plz TEXT NOT NULL,
    ort TEXT NOT NULL,
    ist_weg INTEGER NOT NULL DEFAULT 0 CHECK (ist_weg IN (0, 1)),
    gesamt_mea REAL CHECK (gesamt_mea IS NULL OR gesamt_mea >= 0)
);
CREATE TABLE IF NOT EXISTS wohneinheit(
    id INTEGER PRIMARY KEY,
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    bezeichnung TEXT NOT NULL,
    lage TEXT,
    wohnflaeche REAL NOT NULL CHECK (wohnflaeche > 0),
    mea REAL CHECK (mea IS NULL OR mea >= 0)
);
CREATE TABLE IF NOT EXISTS mieter(
    id INTEGER PRIMARY KEY,
    vorname TEXT NOT NULL,
    nachname TEXT NOT NULL,
    email TEXT,
    telefon TEXT
);
CREATE TABLE IF NOT EXISTS mietvertrag(
    id INTEGER PRIMARY KEY,
    wohneinheit_id INTEGER NOT NULL REFERENCES wohneinheit(id),
    mieter_id INTEGER NOT NULL REFERENCES mieter(id),
    beginn TEXT NOT NULL,
    ende TEXT,
    kaltmiete_cent INTEGER NOT NULL CHECK (kaltmiete_cent >= 0),
    nk_vorauszahlung_cent INTEGER NOT NULL CHECK (nk_vorauszahlung_cent >= 0),
    personen INTEGER NOT NULL CHECK (personen >= 1),
    CHECK (ende IS NULL OR ende >= beginn)
);
CREATE TABLE IF NOT EXISTS benutzer(
    id INTEGER PRIMARY KEY,
    benutzername TEXT NOT NULL UNIQUE COLLATE NOCASE,
    passwort_hash TEXT NOT NULL,
    ist_admin INTEGER NOT NULL DEFAULT 0 CHECK (ist_admin IN (0, 1)),
    aktiv INTEGER NOT NULL DEFAULT 1 CHECK (aktiv IN (0, 1)),
    fehlversuche INTEGER NOT NULL DEFAULT 0,
    gesperrt_bis INTEGER
);
CREATE TABLE IF NOT EXISTS beleg(
    id INTEGER PRIMARY KEY,
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    wohneinheit_id INTEGER REFERENCES wohneinheit(id),
    abrechnungsjahr INTEGER NOT NULL CHECK (abrechnungsjahr BETWEEN 2000 AND 2100),
    kostenart TEXT NOT NULL,
    datum TEXT NOT NULL,
    betrag_cent INTEGER NOT NULL CHECK (betrag_cent > 0),
    lieferant TEXT NOT NULL,
    beschreibung TEXT
);
CREATE INDEX IF NOT EXISTS idx_beleg_immobilie_jahr ON beleg(immobilie_id, abrechnungsjahr);
CREATE TABLE IF NOT EXISTS beleg_datei(
    id INTEGER PRIMARY KEY,
    beleg_id INTEGER NOT NULL REFERENCES beleg(id),
    dateiname TEXT NOT NULL,
    speichername TEXT NOT NULL UNIQUE,
    mime TEXT NOT NULL,
    groesse_bytes INTEGER NOT NULL,
    hochgeladen_am TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_beleg_datei_beleg ON beleg_datei(beleg_id);
CREATE TABLE IF NOT EXISTS umlageschluessel(
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    kostenart TEXT NOT NULL,
    schluessel TEXT NOT NULL,
    PRIMARY KEY(immobilie_id, kostenart)
);
CREATE TABLE IF NOT EXISTS umlageschluessel_beschreibung(
    schluessel TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    geaendert_am TEXT
);
CREATE TABLE IF NOT EXISTS eigener_umlageschluessel(
    id INTEGER PRIMARY KEY,
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    name TEXT NOT NULL,
    beschreibung TEXT NOT NULL,
    erstellt_am TEXT,
    geaendert_am TEXT,
    UNIQUE(immobilie_id, name)
);
CREATE TABLE IF NOT EXISTS eigener_umlageschluessel_anteil(
    schluessel_id INTEGER NOT NULL,
    einheit_id INTEGER NOT NULL,
    wert REAL NOT NULL CHECK(wert >= 0),
    PRIMARY KEY(schluessel_id, einheit_id)
);
CREATE TABLE IF NOT EXISTS eigene_kostenart(
    id INTEGER PRIMARY KEY,
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    name TEXT NOT NULL,
    erstellt_am TEXT NOT NULL,
    UNIQUE(immobilie_id, name)
);
CREATE TABLE IF NOT EXISTS nk_abrechnung(
    id INTEGER PRIMARY KEY,
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    jahr INTEGER NOT NULL,
    fassung INTEGER NOT NULL,
    festgeschrieben_am TEXT NOT NULL,
    daten TEXT NOT NULL,
    UNIQUE(immobilie_id, jahr, fassung)
);
CREATE TABLE IF NOT EXISTS abrechnung_bemerkung(
    id INTEGER PRIMARY KEY,
    vertrag_id INTEGER NOT NULL REFERENCES mietvertrag(id),
    jahr INTEGER NOT NULL,
    kostenart TEXT NOT NULL,
    text TEXT NOT NULL,
    UNIQUE(vertrag_id, jahr, kostenart)
);
CREATE TABLE IF NOT EXISTS zaehler(
    id INTEGER PRIMARY KEY,
    wohneinheit_id INTEGER NOT NULL REFERENCES wohneinheit(id),
    art TEXT NOT NULL CHECK (art IN ('kaltwasser', 'warmwasser', 'waerme', 'hkv', 'gas')),
    nummer TEXT NOT NULL,
    angelegt_am TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS zaehlerstand(
    id INTEGER PRIMARY KEY,
    zaehler_id INTEGER NOT NULL REFERENCES zaehler(id),
    datum TEXT NOT NULL,
    stand_milli INTEGER NOT NULL CHECK (stand_milli >= 0),
    notiz TEXT,
    UNIQUE(zaehler_id, datum)
);
CREATE TABLE IF NOT EXISTS zahlung(
    id INTEGER PRIMARY KEY,
    mietvertrag_id INTEGER NOT NULL REFERENCES mietvertrag(id),
    datum TEXT NOT NULL,
    betrag_cent INTEGER NOT NULL CHECK (betrag_cent > 0),
    notiz TEXT,
    angelegt_am TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS nk_vorauszahlung_aenderung(
    id INTEGER PRIMARY KEY,
    vertrag_id INTEGER NOT NULL REFERENCES mietvertrag(id),
    gueltig_ab TEXT NOT NULL,
    betrag_cent INTEGER NOT NULL CHECK (betrag_cent >= 0),
    grundlage_jahr INTEGER,
    erstellt_am TEXT NOT NULL,
    UNIQUE(vertrag_id, gueltig_ab)
);
CREATE TABLE IF NOT EXISTS vermieter(
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    strasse TEXT NOT NULL,
    plz TEXT NOT NULL,
    ort TEXT NOT NULL,
    telefon TEXT,
    email TEXT,
    kontoinhaber TEXT NOT NULL,
    iban TEXT NOT NULL,
    bank TEXT,
    zahlungsfrist_tage INTEGER NOT NULL DEFAULT 30 CHECK (zahlungsfrist_tage BETWEEN 1 AND 90),
    anschreiben_text TEXT NOT NULL DEFAULT '',
    geaendert_am TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zahlung_vertrag ON zahlung(mietvertrag_id);
CREATE INDEX IF NOT EXISTS idx_zaehler_einheit ON zaehler(wohneinheit_id);
CREATE INDEX IF NOT EXISTS idx_wohneinheit_immobilie ON wohneinheit(immobilie_id);
CREATE INDEX IF NOT EXISTS idx_vertrag_einheit ON mietvertrag(wohneinheit_id);
'''


ARCHIV_SPALTEN = {
    'immobilie': ('archiviert_am', 'archiv_notiz', 'archiv_grund'),
    'wohneinheit': ('archiviert_am', 'archiv_notiz'),
    'mieter': ('archiviert_am', 'archiv_notiz'),
}


def migrate_archiv(db):
    """Ergänzt die Archivspalten bestehender Datenbanken; idempotent, Daten bleiben unverändert."""
    for tabelle, spalten in ARCHIV_SPALTEN.items():
        vorhanden = {r[1] for r in db.execute(f'PRAGMA table_info({tabelle})')}
        for spalte in spalten:
            if spalte not in vorhanden:
                db.execute(f'ALTER TABLE {tabelle} ADD COLUMN {spalte} TEXT')


def migrate_verbrauchsanteil(db):
    """Ergänzt umlageschluessel.verbrauchsanteil (NULL = 70 %); idempotent."""
    if 'verbrauchsanteil' not in {r[1] for r in db.execute('PRAGMA table_info(umlageschluessel)')}:
        db.execute('ALTER TABLE umlageschluessel ADD COLUMN verbrauchsanteil INTEGER')


def migrate_vorgaenger(db):
    """Ergänzt zaehler.vorgaenger_id (Verweis auf den ersetzten Zähler); idempotent."""
    if 'vorgaenger_id' not in {r[1] for r in db.execute('PRAGMA table_info(zaehler)')}:
        db.execute('ALTER TABLE zaehler ADD COLUMN vorgaenger_id INTEGER NULL')


def migrate_weg_mea(db):
    """Ergänzt immobilie.gesamt_wohnflaeche und rechnet MEA auf Gesamt-MEA 100 um; idempotent."""
    if 'gesamt_wohnflaeche' in {r[1] for r in db.execute('PRAGMA table_info(immobilie)')}:
        return
    db.execute('ALTER TABLE immobilie ADD COLUMN gesamt_wohnflaeche REAL')
    db.execute('UPDATE wohneinheit SET mea = ROUND(mea * 100.0 / '
               '(SELECT gesamt_mea FROM immobilie WHERE id = wohneinheit.immobilie_id), 4) '
               'WHERE mea IS NOT NULL AND immobilie_id IN '
               '(SELECT id FROM immobilie WHERE gesamt_mea > 0 AND gesamt_mea != 100)')
    db.execute('UPDATE immobilie SET gesamt_mea = 100 WHERE gesamt_mea > 0 AND gesamt_mea != 100')
    db.execute('UPDATE immobilie SET gesamt_mea = 100 WHERE ist_weg = 1 AND (gesamt_mea IS NULL OR gesamt_mea = 0)')


ZAEHLER_SPALTEN = ('einheit', 'standort', 'pruefziffer')
ZAEHLER_NEU = '''
CREATE TABLE zaehler_neu(
    id INTEGER PRIMARY KEY,
    wohneinheit_id INTEGER NOT NULL REFERENCES wohneinheit(id),
    art TEXT NOT NULL CHECK (art IN ('kaltwasser', 'warmwasser', 'waerme', 'hkv', 'gas')),
    nummer TEXT NOT NULL,
    angelegt_am TEXT NOT NULL,
    vorgaenger_id INTEGER NULL,
    einheit TEXT,
    standort TEXT,
    pruefziffer TEXT
)'''


def migrate_gesamtwerte(db):
    """Ergänzt immobilie.gesamt_wohneinheiten (optional); idempotent, bestehende Daten bleiben unverändert."""
    if 'gesamt_wohneinheiten' not in {r[1] for r in db.execute('PRAGMA table_info(immobilie)')}:
        db.execute('ALTER TABLE immobilie ADD COLUMN gesamt_wohneinheiten INTEGER')


def migrate_zaehler(db):
    """Ergänzt zaehler.einheit/standort/pruefziffer und erlaubt die Art gas (Tabelle neu aufbauen); idempotent."""
    sql = db.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'zaehler'").fetchone()[0]
    if "'gas'" not in sql:
        db.commit()
        db.execute('PRAGMA foreign_keys = OFF')
        db.execute('BEGIN')
        try:
            vorher = db.execute('PRAGMA foreign_key_check').fetchall()
            verwaist = {r[0] for r in db.execute('SELECT id FROM zaehler WHERE wohneinheit_id NOT IN '
                                                 '(SELECT id FROM wohneinheit)')}
            db.execute('DROP TABLE IF EXISTS zaehler_neu')
            db.execute(ZAEHLER_NEU)
            vorhanden = {r[1] for r in db.execute('PRAGMA table_info(zaehler)')}
            spalten = ', '.join(c for c in ('id', 'wohneinheit_id', 'art', 'nummer', 'angelegt_am', 'vorgaenger_id',
                                            *ZAEHLER_SPALTEN) if c in vorhanden)
            db.execute(f'INSERT INTO zaehler_neu({spalten}) SELECT {spalten} FROM zaehler')
            db.execute('DROP TABLE zaehler')
            db.execute('ALTER TABLE zaehler_neu RENAME TO zaehler')
            db.execute('CREATE INDEX IF NOT EXISTS idx_zaehler_einheit ON zaehler(wohneinheit_id)')
            neu = [r for r in db.execute('PRAGMA foreign_key_check') if not (r[0] == 'zaehler' and r[1] in verwaist)]
            if len(neu) > len([r for r in vorher if r[0] != 'zaehler']):
                raise sqlite3.IntegrityError('Fremdschlüsselprüfung nach der Zähler-Migration fehlgeschlagen')
            db.execute('COMMIT')
        except BaseException:
            db.execute('ROLLBACK')
            raise
        return
    vorhanden = {r[1] for r in db.execute('PRAGMA table_info(zaehler)')}
    for spalte in ZAEHLER_SPALTEN:
        if spalte not in vorhanden:
            db.execute(f'ALTER TABLE zaehler ADD COLUMN {spalte} TEXT')


def migrate_neue_vorauszahlung(db):
    """Legt die Tabellen für die ausgewiesene neue Vorauszahlung an (rein additiv); idempotent."""
    db.executescript('''
CREATE TABLE IF NOT EXISTS nk_neue_vorauszahlung_option(
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    jahr INTEGER NOT NULL,
    aktiv INTEGER NOT NULL DEFAULT 0 CHECK (aktiv IN (0, 1)),
    PRIMARY KEY(immobilie_id, jahr)
);
CREATE TABLE IF NOT EXISTS nk_neue_vorauszahlung_betrag(
    immobilie_id INTEGER NOT NULL REFERENCES immobilie(id),
    jahr INTEGER NOT NULL,
    vertrag_id INTEGER NOT NULL REFERENCES mietvertrag(id),
    betrag_cent INTEGER NOT NULL CHECK (betrag_cent >= 0),
    PRIMARY KEY(immobilie_id, jahr, vertrag_id)
);
CREATE TABLE IF NOT EXISTS nk_neue_vorauszahlung_vertrag(
    vertrag_id INTEGER NOT NULL REFERENCES mietvertrag(id),
    jahr INTEGER NOT NULL,
    aktiv INTEGER NOT NULL DEFAULT 0 CHECK (aktiv IN (0, 1)),
    PRIMARY KEY(vertrag_id, jahr)
);''')


def init_schema(path):
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        migrate_archiv(db)
        migrate_verbrauchsanteil(db)
        migrate_vorgaenger(db)
        migrate_weg_mea(db)
        migrate_gesamtwerte(db)
        migrate_zaehler(db)
        migrate_neue_vorauszahlung(db)


def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


def close_db(_exc=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()
