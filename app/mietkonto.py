"""Mietkonto (reine Funktionen, ohne Flask und Datenbank).

Soll je Kalendermonat = Kaltmiete + Nebenkostenvorauszahlung (Monatsregel wie bei der Soll-Vorauszahlung der
Nebenkostenabrechnung). Zahlungen werden der Reihe nach auf die ältesten offenen Monate angerechnet.
"""
import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from .abrechnung import vorauszahlung_soll

MONATE = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober',
          'November', 'Dezember')


def monat_name(jahr, monat):
    return f'{MONATE[monat - 1]} {jahr}'


def soll_monate(beginn, ende, monatlich_cent, heute, aenderungen=(), zusatz_cent=0):
    """Liste (Jahr, Monat, Soll in Cent) vom Beginnmonat bis zum aktuellen Monat, höchstens bis zum Endemonat.

    monatlich_cent ist die Vorauszahlung als Anfangswert, aenderungen die datierten Änderungen, zusatz_cent die
    Kaltmiete (fest).
    """
    beginn = date.fromisoformat(beginn)
    ende = date.fromisoformat(ende) if ende else None
    letzter = (heute.year, heute.month)
    if ende:
        letzter = min(letzter, (ende.year, ende.month))
    monate = []
    jahr, monat = beginn.year, beginn.month
    while (jahr, monat) <= letzter:
        erster = date(jahr, monat, 1)
        letzter_tag = date(jahr, monat, calendar.monthrange(jahr, monat)[1])
        von = max(beginn, erster)
        bis = min(ende, letzter_tag) if ende else letzter_tag
        monate.append((jahr, monat, vorauszahlung_soll(monatlich_cent, von, bis, aenderungen, zusatz_cent)))
        jahr, monat = (jahr + 1, 1) if monat == 12 else (jahr, monat + 1)
    return monate


def mietkonto(beginn, ende, kaltmiete_cent, nk_vorauszahlung_cent, zahlungen, heute, aenderungen=()):
    """Kontoauszug eines Vertrags.

    zahlungen: Dicts mit datum (ISO), id und betrag_cent. Ergebnis: Monate mit Soll, getilgt und offen, Summen,
    Saldo (Soll − Zahlungen; > 0 Rückstand, < 0 Guthaben) und ältester offener Monat. aenderungen: datierte
    Änderungen der Nebenkostenvorauszahlung (Gültig-ab, Cent); nk_vorauszahlung_cent ist der Anfangswert.
    """
    verfuegbar = 0
    for z in sorted(zahlungen, key=lambda z: (z['datum'], z['id'])):
        verfuegbar += z['betrag_cent']
    zahlungen_summe = verfuegbar
    monate = []
    nk_soll = [s for _, _, s in soll_monate(beginn, ende, nk_vorauszahlung_cent, heute, aenderungen)]
    for (jahr, monat, soll), nk in zip(soll_monate(beginn, ende, nk_vorauszahlung_cent, heute, aenderungen,
                                                   kaltmiete_cent), nk_soll):
        getilgt = min(soll, verfuegbar)
        verfuegbar -= getilgt
        monate.append({'jahr': jahr, 'monat': monat, 'name': monat_name(jahr, monat), 'soll': soll,
                       'nk_soll': nk, 'getilgt': getilgt, 'offen': soll - getilgt})
    soll_summe = sum(m['soll'] for m in monate)
    saldo = soll_summe - zahlungen_summe
    aeltester = next((m['name'] for m in monate if m['offen'] > 0), None)
    return {'monate': monate, 'soll': soll_summe, 'getilgt': sum(m['getilgt'] for m in monate),
            'offen': sum(m['offen'] for m in monate), 'zahlungen': zahlungen_summe, 'saldo': saldo,
            'rueckstand': max(saldo, 0), 'guthaben': max(-saldo, 0), 'aeltester_offener_monat': aeltester}


def ist_monate(jahr, beginn, ende, kaltmiete_cent, nk_vorauszahlung_cent, zahlungen, heute, aenderungen=()):
    """Ist der Nebenkostenvorauszahlung je Monat des Jahres: {Monat: Cent}, je Monat kaufmännisch gerundet."""
    konto = mietkonto(beginn, ende, kaltmiete_cent, nk_vorauszahlung_cent, zahlungen, heute, aenderungen)
    return {m['monat']: int((Decimal(m['getilgt']) * m['nk_soll'] / m['soll']).quantize(Decimal(1),
                                                                                     rounding=ROUND_HALF_UP))
            for m in konto['monate'] if m['jahr'] == jahr and m['soll']}


def ist_vorauszahlung(jahr, beginn, ende, kaltmiete_cent, nk_vorauszahlung_cent, zahlungen, heute, aenderungen=()):
    """Tatsächlich gezahlte Nebenkostenvorauszahlung (Cent) für die Monate des Abrechnungsjahres.

    Je Monat des Mietkontos im Jahr: getilgt × NK-Soll / Gesamt-Soll, je Monat kaufmännisch auf Cent gerundet
    (Gesamt-Soll 0 ergibt 0). Guthaben (Überzahlung) zählt nicht mit, das Ist ist daher nie größer als das Soll.
    """
    return sum(ist_monate(jahr, beginn, ende, kaltmiete_cent, nk_vorauszahlung_cent, zahlungen, heute,
                          aenderungen).values())


def offene_monate(konto):
    """Monate des Kontoauszugs mit offenem Betrag > 0, ältester zuerst."""
    return [m for m in konto['monate'] if m['offen'] > 0]
