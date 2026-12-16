"""Belegliste und Anlagen für das Mieter-PDF: Auswahl, Prüfung der Dateien und Zusammenführung (pypdf)."""
from io import BytesIO

from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdfcanvas

from . import dateien, pdf_ebenen
from .kosten import kostenarten_der_immobilie

MAX_GESAMT_BYTES = 50 * 1024 * 1024

ANGEHAENGT = 'angehängt'
OHNE_DATEI = 'ohne Datei'
NICHT_LESBAR = 'nicht angehängt (Datei nicht lesbar)'
GRENZE = 'nicht angehängt (Größengrenze)'


def _latin(text):
    return text.encode('cp1252', 'replace').decode('cp1252')


def _lade_pdf(inhalt):
    """Seiten des PDFs oder None, wenn es verschlüsselt, defekt oder leer ist."""
    try:
        leser = PdfReader(BytesIO(inhalt))
        if leser.is_encrypted:
            return None
        seiten = list(leser.pages)
        for s in seiten:
            s.extract_text()
        return seiten or None
    except Exception:
        return None


def _bild_seite(inhalt, anlage, name):
    """Einzelne A4-Seite (PDF-Bytes) mit Kopfzeile und eingepasstem Bild; None bei defektem Bild."""
    try:
        with Image.open(BytesIO(inhalt)) as bild:
            bild.load()
            breite, hoehe = bild.size
            bild = bild.convert('RGB')
            roh = BytesIO()
            bild.save(roh, 'PNG')
        roh.seek(0)
        rand = 18 * mm
        kopf_unten = A4[1] - rand - 8 * mm
        fl_b, fl_h = A4[0] - 2 * rand, kopf_unten - 4 * mm - rand
        faktor = min(fl_b / breite, fl_h / hoehe)
        b, h = breite * faktor, hoehe * faktor
        puffer = BytesIO()
        c = pdfcanvas.Canvas(puffer, pagesize=A4, invariant=1, pageCompression=0)
        c.setTitle(f'Anlage {anlage}')
        c.setFont('Helvetica-Bold', 11)
        c.drawString(rand, kopf_unten, _latin(f'Anlage {anlage}: {name}'))
        c.drawImage(ImageReader(roh), rand + (fl_b - b) / 2, rand + (fl_h - h), b, h)
        c.showPage()
        c.save()
        return puffer.getvalue()
    except Exception:
        return None


def sammle(db, verzeichnis, immobilie_id, einheit_id, einheit_name, jahr):
    """(Zeilen der Belegliste, Seiten je angehängter Anlage); prüft alle Dateien."""
    kostenarten = kostenarten_der_immobilie(db, immobilie_id)
    arten = [k for k, _, u in kostenarten if u]
    namen = {k: n for k, n, _ in kostenarten}
    rows = db.execute(
        'SELECT b.id AS beleg_id, b.datum, b.kostenart, b.lieferant, b.beschreibung, b.betrag_cent, '
        'b.wohneinheit_id, d.id AS datei_id, d.dateiname, d.speichername, d.mime FROM beleg b '
        'LEFT JOIN beleg_datei d ON d.beleg_id = b.id WHERE b.immobilie_id = ? AND b.abrechnungsjahr = ? '
        f'AND b.kostenart IN ({",".join("?" * len(arten))}) AND (b.wohneinheit_id IS NULL OR b.wohneinheit_id = ?) '
        'ORDER BY b.datum, b.id, d.id', (immobilie_id, jahr, *arten, einheit_id)).fetchall()
    zeilen, anlagen, summe, nr = [], [], 0, 0
    for r in rows:
        z = dict(nr=None, datum=r['datum'], kostenart=namen.get(r['kostenart'], r['kostenart']),
                 text=' – '.join(x for x in (r['lieferant'], r['beschreibung']) if x), betrag_cent=r['betrag_cent'],
                 zuordnung=einheit_name if r['wohneinheit_id'] is not None else 'Immobilie',
                 datei=r['dateiname'], status=OHNE_DATEI)
        zeilen.append(z)
        if r['datei_id'] is None:
            continue
        nr += 1
        z['nr'] = nr
        try:
            inhalt = dateien.pfad(verzeichnis, r['speichername']).read_bytes()
        except (OSError, ValueError):
            z['status'] = NICHT_LESBAR
            continue
        if r['mime'] == 'application/pdf':
            seiten = _lade_pdf(inhalt)
        else:
            seite = _bild_seite(inhalt, nr, r['dateiname'])
            seiten = _lade_pdf(seite) if seite else None
            for s in seiten or ():
                s.eigene_seite = True
        if seiten is None:
            z['status'] = NICHT_LESBAR
        elif summe + len(inhalt) > MAX_GESAMT_BYTES:
            z['status'] = GRENZE
        else:
            summe += len(inhalt)
            z['status'] = ANGEHAENGT
            anlagen.append(seiten)
    return zeilen, anlagen


def zusammenfuehren(eigener_teil, anlagen, titel, dunkel=False):
    """dunkel: eigene Seiten (Abrechnung und Bildanlagen) erhalten die Ebenen Bildschirm/Druck; hochgeladene PDFs bleiben unverändert."""
    schreiber = PdfWriter()
    if dunkel:
        pdf_ebenen.ebenen_anlegen(schreiber)
    for s in PdfReader(BytesIO(eigener_teil)).pages:
        seite = schreiber.add_page(s)
        if dunkel:
            pdf_ebenen.seite_umstellen(schreiber, seite)
    for seiten in anlagen:
        for s in seiten:
            seite = schreiber.add_page(s)
            if dunkel and getattr(s, 'eigene_seite', False):
                pdf_ebenen.seite_umstellen(schreiber, seite)
    if dunkel:
        pdf_ebenen.ebenen_eintragen(schreiber)
    schreiber.add_metadata({'/Title': titel, '/Author': 'Immobilienverwaltung'})
    ziel = BytesIO()
    schreiber.write(ziel)
    return ziel.getvalue()
