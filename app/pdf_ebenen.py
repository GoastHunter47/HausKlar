"""Dunkle Bildschirmfassung der Mieter-PDFs mit optionalen Inhaltsebenen (Optional Content Groups).

Jede eigene Seite (reportlab, helle Fassung) wird in drei Teile zerlegt:
- Ebene „Bildschirm“: dunkler Hintergrund und die Nicht-Text-Inhalte mit dunklen Farben (Belegbilder zusätzlich abgedunkelt),
- Ebene „Druck“: weißer Hintergrund und die unveränderten Nicht-Text-Inhalte,
- den Text, der nur einmal im Inhalt steht (Textclip, Modus 7); gefüllt wird er je Ebene mit heller bzw. schwarzer Farbe.
So bleibt der extrahierbare Text identisch zur hellen Fassung. Betrachter ohne Ebenen-Unterstützung zeigen die helle Fassung.
"""
import re

from pypdf.generic import (ArrayObject, BooleanObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject,
                           NumberObject, TextStringObject)

EBENE_BILDSCHIRM = 'Bildschirm'
EBENE_DRUCK = 'Druck'
MARKE_BILDSCHIRM = '/OCBild'
MARKE_DRUCK = '/OCDruck'
GS_ABDUNKELN = '/GSAbdunkeln'
SEITE_DUNKEL = (0.075, 0.095, 0.085)
TEXT_HELL = (0.9, 0.93, 0.91)
ABDUNKELUNG = 0.15

_TOKEN = re.compile(rb'\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f\s]*>|/[^\s/<>()\[\]]*|\[|\]|[^\s/<>()\[\]]+', re.S)
_ZAHL = re.compile(rb'^[+-]?(\d+\.?\d*|\.\d+)$')
_PFAD_MALEN = {b'f', b'F', b'f*', b'S', b's', b'B', b'B*', b'b', b'b*'}
_TEXTZUSTAND = {b'Tf', b'TL', b'Tc', b'Tw', b'Tz', b'Ts'}
_TEXT_ZEIGEN = {b'Tj', b'TJ', b"'", b'"'}
_GROSS = 5000


def _operationen(daten):
    """Zerlegt einen Inhaltsstrom in (Operanden, Operator)."""
    ops, operanden = [], []
    for t in _TOKEN.findall(daten):
        if t[:1] in b'(/[<' or t == b']' or _ZAHL.match(t):
            operanden.append(t)
        else:
            ops.append((operanden, t))
            operanden = []
    return ops


def _zahl(x):
    return ('%.4f' % x).rstrip('0').rstrip('.') or '0'


def _zeile(operanden, op):
    return b' '.join(operanden + [op])


def _dunkel_fuell(x):
    return 0.075 + 0.4 * (1 - x)


def _dunkel_strich(x):
    return 0.85 - 0.8 * x


def _farbe_dunkel(operanden, op):
    """Dunkle Entsprechung einer Farbangabe (nur Nicht-Text-Inhalt: Flächen und Linien)."""
    fuellung = op in (b'rg', b'g', b'k')
    f = _dunkel_fuell if fuellung else _dunkel_strich
    werte = [float(x) for x in operanden]
    if op in (b'rg', b'RG'):
        rgb = werte
    elif op in (b'g', b'G'):
        rgb = [werte[0]] * 3
    else:
        c, m, y, k = werte
        rgb = [(1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)]
    return [_zahl(f(x)).encode() for x in rgb], b'rg' if fuellung else b'RG'


def _ohne_text(ops):
    """Alle Operationen außerhalb von BT…ET."""
    ergebnis, im_text = [], False
    for operanden, op in ops:
        if op == b'BT':
            im_text = True
        elif op == b'ET':
            im_text = False
        elif not im_text:
            ergebnis.append((operanden, op))
    return ergebnis


def _text_fuellung(farbe_bildschirm=TEXT_HELL):
    hell = ' '.join(_zahl(x) for x in farbe_bildschirm)
    rechteck = f'{-_GROSS} {-_GROSS} {2 * _GROSS} {2 * _GROSS} re f'
    return (f'{MARKE_BILDSCHIRM_BDC} {hell} rg {rechteck} EMC {MARKE_DRUCK_BDC} 0 g {rechteck} EMC').encode()


MARKE_BILDSCHIRM_BDC = f'/OC {MARKE_BILDSCHIRM} BDC'
MARKE_DRUCK_BDC = f'/OC {MARKE_DRUCK} BDC'


def _nur_text(ops):
    """Text einmal als Clip; Nicht-Text-Malbefehle entfallen, die Zustandsbefehle (q, Q, cm, …) bleiben erhalten."""
    ausgabe, zustand, stapel = [], {}, []
    block = None
    for operanden, op in ops:
        if op == b'BT':
            block = []
            continue
        if op == b'ET':
            hat_text = any(o in _TEXT_ZEIGEN for _, o in block)
            if not hat_text:
                ausgabe += [_zeile(*b) for b in block]
                block = None
                continue
            ausgabe.append(b'q')
            ausgabe += [_zeile(z, name) for name, z in zustand.items()]
            ausgabe.append(b'BT 7 Tr')
            ausgabe += [_zeile(*b) for b in block]
            ausgabe += [b'ET', _text_fuellung(), b'Q']
            block = None
            continue
        if block is not None:
            block.append((operanden, op))
            if op in _TEXTZUSTAND:
                zustand[op] = operanden
            continue
        if op == b'q':
            stapel.append(dict(zustand))
        elif op == b'Q':
            zustand = stapel.pop() if stapel else {}
        elif op in _TEXTZUSTAND:
            zustand[op] = operanden
        if op in _PFAD_MALEN:
            ausgabe.append(b'n')
        elif op in (b'sh', b'Do'):
            continue
        else:
            ausgabe.append(_zeile(operanden, op))
    return b'\n'.join(ausgabe)


def _dunkel(ops, bilder):
    ausgabe = []
    for operanden, op in _ohne_text(ops):
        if op in (b'rg', b'RG', b'g', b'G', b'k', b'K'):
            operanden, op = _farbe_dunkel(operanden, op)
        ausgabe.append(_zeile(operanden, op))
        if op == b'Do' and operanden and operanden[0].decode('latin1') in bilder:
            ausgabe.append(f'q {GS_ABDUNKELN} gs 0 g 0 0 1 1 re f Q'.encode())
    return b'\n'.join(ausgabe)


def _hell(ops):
    return b'\n'.join(_zeile(*o) for o in _ohne_text(ops))


def schichten(inhalt, box, bilder=()):
    """Inhaltsstrom der hellen Seite → Inhaltsstrom mit den Ebenen Bildschirm und Druck."""
    ops = _operationen(inhalt)
    x0, y0, x1, y1 = (_zahl(float(v)) for v in box)
    flaeche = f'{x0} {y0} {_zahl(float(box[2]) - float(box[0]))} {_zahl(float(box[3]) - float(box[1]))} re f'
    dunkel = ' '.join(_zahl(x) for x in SEITE_DUNKEL)
    teile = [f'{MARKE_BILDSCHIRM_BDC}\nq\n{dunkel} rg\n{flaeche}'.encode(), _dunkel(ops, bilder), b'Q\nEMC',
             f'{MARKE_DRUCK_BDC}\nq\n1 g\n{flaeche}'.encode(), _hell(ops), b'Q\nEMC',
             b'q', _nur_text(ops), b'Q']
    return b'\n'.join(teile) + b'\n'


def seite_umstellen(schreiber, seite):
    """Ersetzt den Inhalt einer (aus dem Schreiber stammenden) Seite durch die Ebenenfassung."""
    resources = seite['/Resources'].get_object() if '/Resources' in seite else DictionaryObject()
    resources = DictionaryObject({k: v for k, v in resources.items()})
    xobjekte = resources.get('/XObject')
    bilder = set()
    if xobjekte is not None:
        for name, ref in xobjekte.get_object().items():
            if ref.get_object().get('/Subtype') == '/Image':
                bilder.add(str(name))
    inhalt = seite.get_contents().get_data() if seite.get_contents() is not None else b''
    strom = DecodedStreamObject()
    strom.set_data(schichten(inhalt, [float(v) for v in seite.mediabox], bilder))
    seite[NameObject('/Contents')] = schreiber._add_object(strom)
    eigenschaften = DictionaryObject(dict(resources['/Properties'].get_object())) if '/Properties' in resources else DictionaryObject()
    eigenschaften[NameObject(MARKE_BILDSCHIRM)] = schreiber._ocg_bildschirm
    eigenschaften[NameObject(MARKE_DRUCK)] = schreiber._ocg_druck
    resources[NameObject('/Properties')] = eigenschaften
    zustaende = DictionaryObject(dict(resources['/ExtGState'].get_object())) if '/ExtGState' in resources else DictionaryObject()
    zustaende[NameObject(GS_ABDUNKELN)] = DictionaryObject({NameObject('/Type'): NameObject('/ExtGState'),
                                                             NameObject('/ca'): FloatObject(ABDUNKELUNG),
                                                             NameObject('/CA'): FloatObject(ABDUNKELUNG)})
    resources[NameObject('/ExtGState')] = zustaende
    seite[NameObject('/Resources')] = resources


def ebenen_anlegen(schreiber):
    """Legt die beiden OCGs an (vor dem Umstellen der Seiten aufrufen)."""
    def ebene(name, ansicht, druck):
        return schreiber._add_object(DictionaryObject({
            NameObject('/Type'): NameObject('/OCG'), NameObject('/Name'): TextStringObject(name),
            NameObject('/Usage'): DictionaryObject({
                NameObject('/View'): DictionaryObject({NameObject('/ViewState'): NameObject('/ON' if ansicht else '/OFF')}),
                NameObject('/Print'): DictionaryObject({NameObject('/PrintState'): NameObject('/ON' if druck else '/OFF')})})}))
    schreiber._ocg_bildschirm = ebene(EBENE_BILDSCHIRM, True, False)
    schreiber._ocg_druck = ebene(EBENE_DRUCK, False, True)


def ebenen_eintragen(schreiber):
    """Trägt /OCProperties in den Katalog ein: Bildschirm sichtbar, Druck aus; /AS für View und Print."""
    b, d = schreiber._ocg_bildschirm, schreiber._ocg_druck

    def auto(ereignis):
        return DictionaryObject({NameObject('/Event'): NameObject(f'/{ereignis}'),
                                 NameObject('/Category'): ArrayObject([NameObject(f'/{ereignis}')]),
                                 NameObject('/OCGs'): ArrayObject([b, d])})
    schreiber._root_object[NameObject('/OCProperties')] = DictionaryObject({
        NameObject('/OCGs'): ArrayObject([b, d]),
        NameObject('/D'): DictionaryObject({
            NameObject('/Name'): TextStringObject('Standard'), NameObject('/BaseState'): NameObject('/ON'),
            NameObject('/ON'): ArrayObject([b]), NameObject('/OFF'): ArrayObject([d]),
            NameObject('/Order'): ArrayObject([b, d]), NameObject('/AS'): ArrayObject([auto('View'), auto('Print')])})})
    schreiber.pdf_header = b'%PDF-1.5'
