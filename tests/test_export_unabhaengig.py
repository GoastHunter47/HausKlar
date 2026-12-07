import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent

# Muster werden zusammengesetzt, damit diese Datei sich nicht selbst trifft.
SKIP = re.compile('|'.join(['pytest' + r'\.skip', 'pytest' + r'\.mark\.skip', 'pytest' + r'\.importorskip',
                            r'\bxfail' + r'\b']))
ZUGRIFF = re.compile('|'.join([r'\bdep' + r'loy\b', r'\bdo' + r'cs\b', r'\.fac' + r'tory', r'factory' + r'\.lock',
                               r'\.g' + r'it\b', r'READ' + r'ME', r'Docker' + r'file']))


def dateien_unter_tests():
    return sorted(TESTS.rglob('*.py'))


def treffer(muster, dateien):
    return [d.name for d in dateien if muster.search(d.read_text(encoding='utf-8'))]


def test_keine_skips_unter_tests():
    assert treffer(SKIP, dateien_unter_tests()) == []


def test_keine_zugriffe_auf_exportfremde_dateien():
    assert treffer(ZUGRIFF, dateien_unter_tests()) == []


def test_erkennung_findet_verstoesse(tmp_path):
    a = tmp_path / 'test_a.py'
    a.write_text('import pytest\npytest.' + "skip('x')\n", encoding='utf-8')
    b = tmp_path / 'test_b.py'
    b.write_text("(ROOT / 'dep" + "loy' / 'x').read_text()\n", encoding='utf-8')
    c = tmp_path / 'test_c.py'
    c.write_text('def test_x():\n    assert True\n', encoding='utf-8')
    assert treffer(SKIP, [a, b, c]) == ['test_a.py']
    assert treffer(ZUGRIFF, [a, b, c]) == ['test_b.py']
