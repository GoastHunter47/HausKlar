"""PDF der Einzelabrechnung (reportlab, Standardschrift Helvetica, unkomprimiert und deterministisch)."""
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
from .anschreiben import anschreiben_daten
from .formatting import format_date, format_eur
from .mietkonto import MONATE
from .vermieter import iban_gruppen

MONATSAUFSTELLUNG_ENTFALLEN = 'Die Monatsaufstellung entfällt, weil sich die Zahlungsdaten seit der Festschreibung geändert haben.'


def _esc(text):
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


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


def _anschreiben(daten, stile):
    normal = stile['Normal']
    teile = [Paragraph(_esc(daten['absender_zeile']), stile['BodyText']), Spacer(1, 4 * mm)]
    teile += [Paragraph(_esc(z), normal) for z in daten['empfaenger']]
    teile += [Spacer(1, 6 * mm), Paragraph(_esc(daten['ort_datum']), stile['Datum']), Spacer(1, 6 * mm),
              Paragraph(f'<b>{_esc(daten["betreff"])}</b>', normal), Spacer(1, 5 * mm),
              Paragraph(_esc(daten['anrede']), normal), Spacer(1, 3 * mm)]
    for absatz in daten['einleitung']:
        teile += [Paragraph(_esc(absatz).replace('\n', '<br/>'), normal), Spacer(1, 3 * mm)]
    zeilen = [[a, b] for a, b in daten['uebersicht']] + [[daten['ergebnis_label'], daten['ergebnis_betrag']]]
    tab = Table(zeilen, colWidths=[110 * mm, 40 * mm], hAlign='LEFT')
    tab.setStyle(TableStyle([('ALIGN', (1, 0), (1, -1), 'RIGHT'), ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
                             ('LINEABOVE', (0, -1), (-1, -1), 0.75, colors.black),
                             ('LINEBELOW', (0, 0), (-1, -2), 0.25, colors.grey)]))
    teile += [tab, Spacer(1, 4 * mm), Paragraph(_esc(daten['zahlung']), normal)]
    if daten['konto']:
        teile += [Paragraph(_esc(f'{k}: {w}'), normal) for k, w in daten['konto']]
    teile += [Spacer(1, 3 * mm), Paragraph(_esc(daten['belegeinsicht']), normal), Spacer(1, 5 * mm),
              Paragraph(_esc(daten['abschluss']), normal), Spacer(1, 8 * mm),
              Paragraph(_esc(daten['vermieter_name']), normal), PageBreak()]
    return teile


def _belegliste(belege, stile):
    teile = [CondPageBreak(60 * mm), Spacer(1, 8 * mm), Paragraph('Belegliste', stile['Heading2'])]
    if not belege:
        return teile + [Paragraph('Keine Belege vorhanden.', stile['Normal'])]
    klein = ParagraphStyle('BelegKlein', parent=stile['Normal'], fontSize=7, leading=8.5)
    zeilen = [['Anlage', 'Datum', 'Kostenart', 'Rechnungssteller/Beschreibung', 'Betrag', 'Zuordnung', 'Datei', 'Status']]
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
            monate=None, belege=None, anlagen=(), tabelle=None, mietertage=None, dunkel=False):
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
    mini = ParagraphStyle('KostenKlein', parent=klein, fontSize=6.5, leading=8)
    mini_fett = ParagraphStyle('KostenKopf', parent=mini, fontName='Helvetica-Bold')
    mini_rechts = ParagraphStyle('KostenRechts', parent=mini, alignment=TA_RIGHT)
    kopf_zeile = [Paragraph(t, mini_fett) for t in ('Kostenart', 'Gesamt', 'Verteilerschlüssel', 'Gesamtwert',
                                                    'Wert Mieter', 'Einheit', 'Kosten Mieter', 'Bemerkung')]
    zeilen = [kopf_zeile]
    for z in tabelle['zeilen']:
        zeilen.append([Paragraph(_esc(z['name']), mini), Paragraph(format_eur(z['gesamt_cent']), mini_rechts),
                       Paragraph(_esc(z['schluessel_name']), mini), Paragraph(_esc(z['gesamtwert']), mini_rechts),
                       Paragraph(_esc(z['wert_mieter']), mini_rechts), Paragraph(_esc(z['masseinheit']), mini),
                       Paragraph(format_eur(z['kosten_cent']), mini_rechts), Paragraph(_esc(z['bemerkung']), mini)])
    zeilen.append([Paragraph('Summe', mini_fett), Paragraph(f'<b>{format_eur(tabelle["summe_gesamt_cent"])}</b>', mini_rechts),
                   '', '', '', '', Paragraph(f'<b>{format_eur(tabelle["summe_kosten_cent"])}</b>', mini_rechts), ''])
    tab = Table(zeilen, colWidths=[22 * mm, 20 * mm, 28 * mm, 17 * mm, 17 * mm, 15 * mm, 20 * mm, 35 * mm], repeatRows=1)
    tab.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e1e6e4')), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('LINEBELOW', (0, 0), (-1, -1), 0.25, colors.grey), ('LINEABOVE', (0, -1), (-1, -1), 0.75, colors.black)]))
    teile = [NextPageTemplate('weitere')]
    if vermieter is not None:
        teile += _anschreiben(anschreiben_daten(jahr, v, i, vermieter, heute, tabelle['summe_kosten_cent']), stile)
    teile += [Paragraph(titel, stile['Title']), kopf_tabelle, Spacer(1, 6 * mm)]
    if v['positionen']:
        teile += [Paragraph(f'Abrechnungszeitraum: {format_date(v["von"])} – {format_date(v["bis"])}, '
                            f'Abrechnungstage: {mietertage} von {a["jahrestage"]}', normal), Spacer(1, 2 * mm), tab,
                  Spacer(1, 4 * mm), Paragraph('<b>Rechenweg</b>', normal)]
        teile += [Paragraph(_esc(f'{p["name"]}: {p["anteil_text"] or "–"}')
                            + (f'<br/>{_esc(p["erlaeuterung"])}' if p.get('erlaeuterung') else ''), klein)
                  for p in v['positionen']]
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
