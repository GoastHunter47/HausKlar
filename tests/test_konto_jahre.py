"""Mietkonto je Jahr aufklappbar, Offene Posten ohne Scrollleiste (10b)."""
import re
from pathlib import Path

from tests.test_mietkonto import kapp, kclient, vertrag, zahle  # noqa: F401


def offene_jahre(html, prefix):
    return {int(j): 'open' in rest for j, rest in re.findall(rf'<details class="jahr" id="{prefix}-(\d{{4}})"([^>]*)>', html)}


def test_jahresgruppen_summen_und_oeffnung(kclient):
    vid = vertrag(kclient, beginn='2024-01-01', ende=None)  # HEUTE 04.12.2026
    html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert offene_jahre(html, 'jahr') == {2024: True, 2025: True, 2026: True}
    assert re.search(r'<summary>2024 · Soll [^<]+ · getilgt 0,00 € · offen [^<]+</summary>', html)
    assert html.count('id="monat-bestaetigen"') == 1
    assert re.search(r'id="jahr-2024"[^>]*open.*id="monat-2024-01".*id="monat-bestaetigen"', html, re.S)
    assert 'id="konto-saldo"' in html and 'id="alle-bestaetigen"' in html and 'Zahlungen insgesamt' in html


def test_ausgeglichene_jahre_eingeklappt_und_zahlungsjahre(kclient):
    vid = vertrag(kclient, beginn='2025-11-01', ende=None, kaltmiete='500', nk_vorauszahlung='100')
    zahle(kclient, vid, '2025-12-31', '1200,00')  # 2 Monate 2025 getilgt, Rest auf 2026
    zahle(kclient, vid, '2026-03-01', '600,00')
    html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert offene_jahre(html, 'jahr') == {2025: False, 2026: True}
    assert '<summary>2025 · Soll 1.200,00 € · getilgt 1.200,00 € · offen 0,00 €</summary>' in html
    assert offene_jahre(html, 'zahlungen') == {2025: False, 2026: True}
    assert '<summary>2025 · 1 Zahlung · 1.200,00 €</summary>' in html
    assert 'zahlungen-2024' not in html
    assert html.count('class="zahlung-bearbeiten"') == 2


def test_zahlungsjahr_plural_und_offener_betrag(kclient):
    vid = vertrag(kclient, beginn='2024-01-01', ende=None, kaltmiete='500', nk_vorauszahlung='100')
    zahle(kclient, vid, '2024-02-01', '100,00')
    zahle(kclient, vid, '2024-03-01', '50,00')
    html = kclient.get(f'/vertraege/{vid}/konto').get_data(as_text=True)
    assert '<summary>2024 · 2 Zahlungen · 150,00 €</summary>' in html
    assert offene_jahre(html, 'zahlungen') == {2024: True}


def test_offene_posten_knopf_und_css(kclient):
    vid = vertrag(kclient, beginn='2026-01-01', ende=None)
    html = kclient.get('/offene-posten').get_data(as_text=True)
    assert re.search(rf'id="op-bestaetigen-{vid}"[^>]*aria-label="Ältesten offenen Monat bestätigen"[^>]*>.*?Bestätigen</a>',
                     html, re.S)
    css = (Path(__file__).parent.parent / 'app/static/style.css').read_text()
    assert 'main:has(#offene-posten){max-width:75rem' in css
    assert not re.search(r'#offene-posten[^{]*\{[^}]*min-width:\s*[1-9]', css)
