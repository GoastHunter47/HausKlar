"""Belegdateien: Typerkennung am Inhalt und Ablage unter zufälligem Namen im Datenverzeichnis."""
import os
import re
import uuid
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
MAX_ANFRAGE_BYTES = MAX_BYTES + 256 * 1024  # Spielraum für Multipart-Rahmen und CSRF-Feld

# (Signatur, mime, Speicherendung, erlaubte Endungen des Originalnamens)
TYPEN = (
    (b'%PDF-', 'application/pdf', '.pdf', ('.pdf',)),
    (b'\xff\xd8\xff', 'image/jpeg', '.jpg', ('.jpg', '.jpeg')),
    (b'\x89PNG\r\n\x1a\n', 'image/png', '.png', ('.png',)),
)
SPEICHERNAME = re.compile(r'[0-9a-f]{32}\.(pdf|jpg|png)')

FEHLER_LEER = 'Bitte eine Datei auswählen.'
FEHLER_TYP = 'Nur PDF, JPEG oder PNG sind erlaubt.'
FEHLER_GROSS = 'Die Datei ist größer als 10 MB.'


def basisname(name):
    name = (name or '').replace('\\', '/').rsplit('/', 1)[-1]
    name = ''.join(c for c in name if c.isprintable()).strip()
    return name[:200]


def erkenne(inhalt, name):
    """(mime, Speicherendung) oder None, wenn Inhalt oder Endung nicht zu einem erlaubten Typ passen."""
    endung = os.path.splitext(name)[1].lower()
    for signatur, mime, ext, endungen in TYPEN:
        if inhalt.startswith(signatur):
            return (mime, ext) if endung in endungen else None
    return None


def speichern(verzeichnis, inhalt, ext):
    """Schreibt erst in eine temporäre Datei, dann atomar an den Zielnamen; gibt den Speichernamen zurück."""
    verzeichnis = Path(verzeichnis)
    verzeichnis.mkdir(parents=True, exist_ok=True)
    speichername = uuid.uuid4().hex + ext
    tmp = verzeichnis / f'.{uuid.uuid4().hex}.tmp'
    try:
        tmp.write_bytes(inhalt)
        os.replace(tmp, verzeichnis / speichername)
    finally:
        tmp.unlink(missing_ok=True)
    return speichername


def pfad(verzeichnis, speichername):
    if not SPEICHERNAME.fullmatch(speichername):
        raise ValueError('ungültiger Speichername')
    return Path(verzeichnis) / speichername
