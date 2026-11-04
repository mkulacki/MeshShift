import pytest

from meshshift.core.units import DEFAULT_UNIT, UNITS, convert, unit_by_key


def test_lookup_and_fallback():
    assert unit_by_key("in").symbol == "in"
    assert unit_by_key("bogus") is DEFAULT_UNIT
    assert unit_by_key(None) is DEFAULT_UNIT
    assert len({u.key for u in UNITS}) == len(UNITS)


def test_convert():
    inch, mm, cm = unit_by_key("in"), unit_by_key("mm"), unit_by_key("cm")
    assert convert(1.0, inch, mm) == pytest.approx(25.4)
    assert convert(25.0, mm, cm) == pytest.approx(2.5)


def test_format():
    cm = unit_by_key("cm")
    assert cm.format_length(1234.5, 1) == "1,234.5 cm"
    assert cm.format_area(2, 0) == "2 cm²"
    assert cm.format_volume(2, 0) == "2 cm³"
