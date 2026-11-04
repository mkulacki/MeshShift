"""Length units. STL and most mesh formats store bare numbers, so the user
says which unit the file was authored in."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Unit:
    key: str
    name: str
    symbol: str
    mm: float  # size of one unit in millimetres

    def format_length(self, value: float, decimals: int = 3) -> str:
        return f"{value:,.{decimals}f} {self.symbol}"

    def format_area(self, value: float, decimals: int = 3) -> str:
        return f"{value:,.{decimals}f} {self.symbol}²"

    def format_volume(self, value: float, decimals: int = 3) -> str:
        return f"{value:,.{decimals}f} {self.symbol}³"


UNITS: tuple[Unit, ...] = (
    Unit("mm", "Millimetres", "mm", 1.0),
    Unit("cm", "Centimetres", "cm", 10.0),
    Unit("m", "Metres", "m", 1000.0),
    Unit("in", "Inches", "in", 25.4),
    Unit("ft", "Feet", "ft", 304.8),
    Unit("um", "Micrometres", "µm", 0.001),
)

DEFAULT_UNIT = UNITS[0]


def unit_by_key(key: str | None) -> Unit:
    for unit in UNITS:
        if unit.key == key:
            return unit
    return DEFAULT_UNIT


def convert(value: float, src: Unit, dst: Unit) -> float:
    return value * src.mm / dst.mm
