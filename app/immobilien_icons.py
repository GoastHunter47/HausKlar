"""Icon-Bilder der Immobilien: Typerkennung an der Dateisignatur, Ablage unter <Immobilien-ID><Endung>."""
import os
import uuid
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024

# (Dateiname-Endung, mime) – Reihenfolge ist die Suchreihenfolge beim Auslesen
TYPEN = (('.png', 'image/png'), ('.jpg', 'image/jpeg'), ('.webp', 'image/webp'))

FEHLER_LEER = 'Das Icon konnte nicht gelesen werden (leere Datei).'
FEHLER_TYP = 'Das Icon muss ein PNG-, JPG- oder WebP-Bild sein.'
FEHLER_GROSS = 'Das Icon ist größer als 2 MB.'


def erkenne(inhalt):
    """Speicherendung anhand der Magic Bytes oder None."""
    if inhalt.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if inhalt.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    if inhalt[:4] == b'RIFF' and inhalt[8:12] == b'WEBP':
        return '.webp'
    return None


def pruefe(datei):
    """(Inhalt, Endung, Fehlertext); ohne gewählte Datei (None, None, None)."""
    if datei is None or not datei.filename:
        return None, None, None
    inhalt = datei.stream.read(MAX_BYTES + 1)
    if not inhalt:
        return None, None, FEHLER_LEER
    ext = erkenne(inhalt)
    if ext is None:
        return None, None, FEHLER_TYP
    if len(inhalt) > MAX_BYTES:
        return None, None, FEHLER_GROSS
    return inhalt, ext, None


def finde(verzeichnis, immobilie_id):
    """(Pfad, mime) des vorhandenen Icons oder None."""
    for ext, mime in TYPEN:
        p = Path(verzeichnis) / f'{int(immobilie_id)}{ext}'
        if p.is_file():
            return p, mime
    return None


def version(verzeichnis, immobilie_id):
    """Änderungszeit als Cache-Busting-Wert oder None, wenn kein Icon vorhanden ist."""
    treffer = finde(verzeichnis, immobilie_id)
    return int(treffer[0].stat().st_mtime_ns) if treffer else None


def entfernen(verzeichnis, immobilie_id):
    for ext, _ in TYPEN:
        (Path(verzeichnis) / f'{int(immobilie_id)}{ext}').unlink(missing_ok=True)


def speichern(verzeichnis, immobilie_id, inhalt, ext):
    """Ersetzt das bisherige Icon; schreibt erst temporär, dann atomar an den Zielnamen."""
    verzeichnis = Path(verzeichnis)
    verzeichnis.mkdir(parents=True, exist_ok=True)
    tmp = verzeichnis / f'.{uuid.uuid4().hex}.tmp'
    try:
        tmp.write_bytes(inhalt)
        entfernen(verzeichnis, immobilie_id)
        os.replace(tmp, verzeichnis / f'{int(immobilie_id)}{ext}')
    finally:
        tmp.unlink(missing_ok=True)
