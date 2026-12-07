"""PDF der Einzelabrechnung (reportlab, Standardschrift Helvetica, unkomprimiert und deterministisch)."""
from datetime import timedelta
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer,
                                Table, TableStyle)

from . import belege_anhang
from .abrechnung import schaetzung_zeile
from .formatting import format_date, format_eur
from .mietkonto import MONATE
from .vermieter import iban_gruppen

MONATSAUFSTELLUNG_ENTFALLEN = 'Die Monatsaufstellung entfällt, weil sich die Zahlungsdaten seit der Festschreibung geändert haben.'


def _esc(text):
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _absaetze(text, jahr, stil):
    text = text.replace('{jahr}', str(jahr))
    return [Paragraph(_esc(block.strip()).replace('\n', '<br/>'), stil)
            for block in text.replace('\r', '').split('\n\n') if block.strip()]


def _fuss_zeilen(vermieter):
    kontakt = ' · '.join(x for x in (f'Telefon {vermieter["telefon"]}' if vermieter['telefon'] else '',
                                     f'E-Mail {vermieter["email"]}' if vermieter['email'] else '') if x)
    bank = ', '.join(x for x in (vermieter['kontoinhaber'], f'IBAN {iban_gruppen(vermieter["iban"])}',
                                 vermieter['bank']) if x)
    return [z for z in (kontakt, f'Bankverbindung: {bank}') if z]


FUSS_BREITE = A4[0] - 36 * mm
FUSS_ZEILENHOEHE = 4 * mm
FUSS_UNTEN = 20 * mm


def _umbrechen(zeile, breite=FUSS_BREITE, schrift='Helvetica', groesse=8):
    """Bricht eine Fußzeile an Wortgrenzen (zu lange Wörter zeichenweise) auf die Breite um."""
    ergebnis, aktuell = [], ''
    for wort in zeile.split(' '):
        while stringWidth(wort, schrift, groesse) > breite:
            if aktuell:
                ergebnis.append(aktuell)
                aktuell = ''
            n = len(wort)
            while n > 1 and stringWidth(wort[:n], schrift, groesse) > breite:
                n -= 1
            ergebnis.append(wort[:n])
            wort = wort[n:]
        probe = f'{aktuell} {wort}' if aktuell else wort
        if aktuell and stringWidth(probe, schrift, groesse) > breite:
            ergebnis.append(aktuell)
            aktuell = wort
        else:
            aktuell = probe
    if aktuell or not ergebnis:
        ergebnis.append(aktuell)
    return ergebnis


def _fuss_umbrochen(zeilen):
    return [t for z in zeilen for t in _umbrechen(z)]


def _seitenzaehler(fuss_seite1):
    class SeitenCanvas(pdfcanvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._zustaende = []

        def showPage(self):
            self._zustaende.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            gesamt = len(self._zustaende)
            for zustand in self._zustaende:
                self.__dict__.update(zustand)
                self.setFont('Helvetica', 8)
                if self._pageNumber == 1:
                    for n, zeile in enumerate(reversed(fuss_seite1)):
                        self.drawCentredString(A4[0] / 2, FUSS_UNTEN + n * FUSS_ZEILENHOEHE, zeile)
                self.drawRightString(A4[0] - 18 * mm, 10 * mm, f'Seite {self._pageNumber} von {gesamt}')
                super().showPage()
            super().save()
    return SeitenCanvas


def _anschreiben(jahr, v, vermieter, heute, ergebnis_text, stile):
    normal = stile['Normal']
    vm = vermieter
    i = v['immobilie']
    fett = f'<b>Nebenkostenabrechnung {jahr} – {_esc(v["einheit"])}, {_esc(i["strasse"])}</b>'
    nachname = v['nachname']
    teile = [Paragraph(_esc(f'{vm["name"]} · {vm["strasse"]} · {vm["plz"]} {vm["ort"]}'), stile['BodyText']),
             Spacer(1, 6 * mm),
             Paragraph(_esc(f'{v["vorname"]} {nachname}'), normal), Paragraph(_esc(i['strasse']), normal),
             Paragraph(_esc(v['einheit']), normal), Paragraph(_esc(f'{i["plz"]} {i["ort"]}'), normal),
             Spacer(1, 8 * mm), Paragraph(heute.strftime('%d.%m.%Y'), stile['Datum']), Spacer(1, 8 * mm),
             Paragraph(fett, normal), Spacer(1, 6 * mm),
             Paragraph(_esc(f'Guten Tag {v["vorname"]} {nachname},'), normal), Spacer(1, 3 * mm)]
    for p in _absaetze(vm['anschreiben_text'], jahr, normal):
        teile += [p, Spacer(1, 3 * mm)]
    saldo = v['saldo_cent']
    if saldo > 0:
        faellig = (heute + timedelta(days=vm['zahlungsfrist_tage'])).strftime('%d.%m.%Y')
        konto = ', '.join(x for x in (vm['kontoinhaber'], iban_gruppen(vm['iban']), vm['bank']) if x)
        ergebnis = (f'Aus der Abrechnung ergibt sich eine Nachzahlung von {format_eur(saldo)}. Bitte überweisen Sie '
                    f'den Betrag bis zum {faellig} auf folgendes Konto: {konto}, '
                    f'Verwendungszweck „NK {jahr} {nachname}“.')
    elif saldo < 0:
        ergebnis = (f'Aus der Abrechnung ergibt sich ein Guthaben von {format_eur(-saldo)}. '
                    'Wir überweisen Ihnen den Betrag in den nächsten Tagen.')
    else:
        ergebnis = 'Die Abrechnung ist ausgeglichen; es ist nichts zu zahlen.'
    teile += [Paragraph(_esc(ergebnis), normal), Spacer(1, 6 * mm), Paragraph('Mit freundlichen Grüßen', normal),
              Spacer(1, 10 * mm), Paragraph(_esc(vm['name']), normal), PageBreak()]
    return teile


def _belegliste(belege, stile):
    teile = [CondPageBreak(60 * mm), Spacer(1, 8 * mm), Paragraph('Belegliste', stile['Heading2'])]
    if not belege:
        return teile + [Paragraph('Keine Belege vorhanden.', stile['Normal'])]
    klein = ParagraphStyle('BelegKlein', parent=stile['Normal'], fontSize=7, leading=8.5)
    zeilen = [['Anlage', 'Datum', 'Kostenart', 'Lieferant/Beschreibung', 'Betrag', 'Zuordnung', 'Datei', 'Status']]
    for b in belege:
        zeilen.append([f'Anlage {b["nr"]}' if b['nr'] else '–', format_date(b['datum']),
                       Paragraph(_esc(b['kostenart']), klein), Paragraph(_esc(b['text']), klein),
                       format_eur(b['betrag_cent']), Paragraph(_esc(b['zuordnung']), klein),
                       Paragraph(_esc(b['datei'] or '–'), klein), Paragraph(_esc(b['status']), klein)])
    t = Table(zeilen, colWidths=[15 * mm, 17 * mm, 25 * mm, 30 * mm, 18 * mm, 20 * mm, 25 * mm, 24 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e1e6e4')), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (4, 0), (4, -1), 'RIGHT'), ('LINEBELOW', (0, 0), (-1, -1), 0.25, colors.grey)]))
    return teile + [t]


def erzeuge(jahr, a, v, status, schluessel_namen, ergebnis_text, schaetzungen=(), vermieter=None, heute=None,
            monate=None, belege=None, anlagen=(), dunkel=False):
    """monate: Liste (Monat, Soll, Ist) oder None (dann steht der Entfall-Satz); nur mit v['vorauszahlung_ist_cent'].
    belege: None (kein Anhang) oder Zeilen der Belegliste (belege_anhang.sammle); anlagen: Seiten der angehängten Dateien.
    dunkel: Bildschirmfassung mit Ebenen Bildschirm/Druck (pdf_ebenen); sonst unverändert hell ohne Ebenen."""
    stile = getSampleStyleSheet()
    normal, klein = stile['Normal'], stile['BodyText']
    stile.add(ParagraphStyle('Datum', parent=normal, alignment=TA_RIGHT))
    klein.fontSize = 8
    klein.leading = 10
    titel = f'Nebenkostenabrechnung {jahr}'
    puffer = BytesIO()
    fuss = _fuss_umbrochen(_fuss_zeilen(vermieter)) if vermieter else []
    doc = BaseDocTemplate(puffer, pagesize=A4, title=titel, author='Immobilienverwaltung', invariant=1,
                          pageCompression=0)
    breite, hoehe = A4[0] - 36 * mm, A4[1]
    unten_erste = 18 * mm if not fuss else FUSS_UNTEN + len(fuss) * FUSS_ZEILENHOEHE
    doc.addPageTemplates([
        PageTemplate('erste', [Frame(18 * mm, unten_erste, breite, hoehe - 18 * mm - unten_erste, id='erste',
                                     leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)]),
        PageTemplate('weitere', [Frame(18 * mm, 18 * mm, breite, hoehe - 36 * mm, id='weitere', leftPadding=0,
                                       rightPadding=0, topPadding=0, bottomPadding=0)])])
    i = a['immobilie']
    kopf = [['Immobilie', f'{i["bezeichnung"]}, {i["strasse"]}, {i["plz"]} {i["ort"]}'],
            ['Mieter', f'{v["vorname"]} {v["nachname"]}'], ['Einheit', v['einheit']],
            ['Abrechnungszeitraum', f'01.01.–31.12.{jahr}'],
            ['Zeitraum', f'{format_date(v["von"])} – {format_date(v["bis"])}'],
            ['Tage', f'{v["tage"]} von {a["jahrestage"]}'], ['Personen', str(v['personen'])],
            ['Status', status]]
    kopf_tabelle = Table([[Paragraph(f'<b>{k}</b>', normal), Paragraph(_esc(w), normal)] for k, w in kopf],
                         colWidths=[44 * mm, 130 * mm])
    kopf_tabelle.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    zeilen = [['Kostenart', 'Gesamtkosten', 'Schlüssel', 'Rechenweg', 'Betrag']]
    for p in v['positionen']:
        zeilen.append([Paragraph(_esc(p['name']), klein), format_eur(p['gesamt_cent']),
                       Paragraph(_esc(p.get('schluessel_name') or schluessel_namen[p['schluessel']]), klein),
                       Paragraph(_esc(p['anteil_text'] or '–')
                                 + (f'<br/>{_esc(p["erlaeuterung"])}' if p.get('erlaeuterung') else ''), klein), format_eur(p['betrag_cent'])])
    tabelle = Table(zeilen, colWidths=[34 * mm, 26 * mm, 28 * mm, 60 * mm, 26 * mm], repeatRows=1)
    tabelle.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e1e6e4')), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'), ('ALIGN', (4, 0), (4, -1), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, -1), 0.25, colors.grey)]))
    teile = [NextPageTemplate('weitere')]
    if vermieter is not None:
        teile += _anschreiben(jahr, dict(v, immobilie=i), vermieter, heute, ergebnis_text, stile)
    teile += [Paragraph(titel, stile['Title']), kopf_tabelle, Spacer(1, 6 * mm)]
    if v['positionen']:
        teile.append(tabelle)
    else:
        teile.append(Paragraph(f'Für {jahr} sind keine umlagefähigen Kosten erfasst.', normal))
    if schaetzungen:
        teile += [Spacer(1, 4 * mm), Paragraph('<b>Geschätzte Zählerstände</b>', normal)]
        teile += [Paragraph(_esc(schaetzung_zeile(sz)), klein) for sz in schaetzungen]
    ist = v.get('vorauszahlung_ist_cent')
    teile += [Spacer(1, 6 * mm), Paragraph('<b>Vorauszahlungen je Monat</b>', normal), Spacer(1, 2 * mm)]
    if monate is None:
        teile.append(Paragraph(MONATSAUFSTELLUNG_ENTFALLEN, klein))
    else:
        zeilen_m = [['Monat', 'Soll', 'Ist']] + [[m, format_eur(so), format_eur(i_)] for m, so, i_ in monate]
        zeilen_m.append(['Summe', format_eur(sum(m[1] for m in monate)), format_eur(sum(m[2] for m in monate))])
        tm = Table(zeilen_m, colWidths=[50 * mm, 30 * mm, 30 * mm], repeatRows=1, hAlign='LEFT')
        tm.setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e1e6e4')),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'), ('LINEBELOW', (0, 0), (-1, -1), 0.25, colors.grey)]))
        teile.append(tm)
    teile += [Spacer(1, 6 * mm),
              Paragraph(f'Summe Kostenanteil: {format_eur(v["anteil_cent"])}', normal),
              Paragraph(f'Summe Vorauszahlungen (Soll): {format_eur(v["vorauszahlung_cent"])}', normal),
              Paragraph('Gezahlte Vorauszahlungen (Ist): '
                        + ('–' if ist is None else format_eur(ist)), normal)]
    if (v.get('fehlbetrag_cent') or 0) > 0:
        teile.append(Paragraph(f'Es fehlen Vorauszahlungen in Höhe von {format_eur(v["fehlbetrag_cent"])}.', normal))
    teile += [Spacer(1, 2 * mm),
              Paragraph(f'<b>Ergebnis: {ergebnis_text(v["saldo_cent"], ": ")}</b>', normal)]
    if belege is not None:
        teile += _belegliste(belege, stile)
    doc.build(teile, canvasmaker=_seitenzaehler(fuss))
    if belege is None and not dunkel:
        return puffer.getvalue()
    return belege_anhang.zusammenfuehren(puffer.getvalue(), anlagen, titel, dunkel)
