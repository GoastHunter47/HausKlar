"""Parsen und deutsche Formatierung von Zahlen, Beträgen und Datumswerten."""
from datetime import date
from decimal import Decimal, InvalidOperation


def parse_decimal(text):
    """Dezimalzahl mit Komma oder Punkt; None bei ungültiger Eingabe."""
    text = (text or '').strip().replace(' ', '')
    if not text:
        return None
    if ',' in text and '.' in text:
        # Punkt als Tausendertrenner, Komma als Dezimaltrenner (oder umgekehrt)
        if text.rfind(',') > text.rfind('.'):
            text = text.replace('.', '').replace(',', '.')
        else:
            text = text.replace(',', '')
    else:
        text = text.replace(',', '.')
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def parse_cents(text):
    value = parse_decimal(text)
    if value is None:
        return None
    return int((value * 100).to_integral_value())


def parse_int(text):
    value = parse_decimal(text)
    if value is None or value != value.to_integral_value():
        return None
    return int(value)


def parse_date(text):
    try:
        return date.fromisoformat((text or '').strip())
    except ValueError:
        return None


def format_number(value, max_decimals=2):
    """Deutsch formatiert, ohne überflüssige Nachkommastellen: 72,5 / 1.000."""
    if value is None:
        return ''
    text = f'{Decimal(str(value)):,.{max_decimals}f}'
    text = text.replace(',', '\0').replace('.', ',').replace('\0', '.')
    if ',' in text:
        text = text.rstrip('0').rstrip(',')
    return text


def format_eur(cents):
    if cents is None:
        return ''
    text = f'{Decimal(cents) / 100:,.2f}'
    return text.replace(',', '\0').replace('.', ',').replace('\0', '.') + ' €'


def format_area(value):
    return format_number(value) + ' m²'


def format_fixed(value, decimals=2):
    """Deutsch mit fester Anzahl Nachkommastellen: 1.234,50."""
    if value is None:
        return ''
    text = f'{Decimal(str(value)):,.{decimals}f}'
    return text.replace(',', '\0').replace('.', ',').replace('\0', '.')


def format_percent(value):
    return format_fixed(value) + ' %' if value is not None else '–'


def format_area_fixed(value):
    return format_fixed(value) + ' m²'


def format_date(iso):
    if not iso:
        return ''
    return date.fromisoformat(iso).strftime('%d.%m.%Y')


def input_number(value):
    """Wert für Formularfelder (Komma als Dezimaltrenner, ohne Tausendertrenner)."""
    if value is None:
        return ''
    return format_number(value).replace('.', '')


def input_cents(cents):
    return f'{Decimal(cents) / 100:.2f}'.replace('.', ',')


def format_size(n):
    """Dateigröße in KB bzw. MB mit Dezimalkomma."""
    if n < 1024 * 1024:
        return f'{max(1, round(n / 1024))} KB'
    return f'{n / (1024 * 1024):.1f} MB'.replace('.', ',')
