import logging
import os
import secrets
import time
from pathlib import Path

log = logging.getLogger(__name__)


def _lesen(pfad, versuche=20, pause=0.1):
    """Liest den Schlüssel; eine kurz leere Datei (anderer Worker legt sie gerade an) wird abgewartet."""
    for versuch in range(versuche):
        try:
            schluessel = pfad.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeDecodeError):
            raise RuntimeError(f'Schlüsseldatei {pfad} ist nicht lesbar - Rechte und Besitzer prüfen '
                               f'oder APP_SECRET_KEY setzen') from None
        if schluessel:
            return schluessel
        if versuch < versuche - 1:
            time.sleep(pause)
    raise RuntimeError(f'Schlüsseldatei {pfad} ist leer - Datei löschen (es wird ein neuer Schlüssel '
                       f'erzeugt) oder APP_SECRET_KEY setzen')


def schluessel_aus_datei(pfad):
    """Liest den Schlüssel aus der Datei oder legt sie atomar mit neuem Schlüssel an.

    Der Schlüssel wird zuerst in eine temporäre Datei (0600) geschrieben und per os.link
    veröffentlicht; die Zieldatei erscheint damit nie leer oder halb geschrieben.
    """
    pfad = Path(pfad)
    if pfad.exists():
        return _lesen(pfad)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    schluessel = secrets.token_hex(32)
    temp = pfad.with_name(f'.{pfad.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp')
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(schluessel + '\n')
        os.link(temp, pfad)
    except FileExistsError:
        return _lesen(pfad)
    except OSError:
        raise RuntimeError(f'Schlüsseldatei {pfad} kann nicht angelegt werden - Schreibrechte prüfen '
                           f'oder APP_SECRET_KEY setzen') from None
    finally:
        try:
            os.unlink(temp)
        except OSError:
            pass
    log.info('Neuer geheimer Schlüssel wurde unter %s angelegt', pfad)
    return schluessel
