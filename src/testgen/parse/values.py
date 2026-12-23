"""Normalize messy KiCad value strings.

Accepts the forms that show up on real boards: ``0.1uf``, ``100nf``,
``22uf/10v``, ``1.8pf``, ``3.3uh``, ``0r``, ``4.7k``, ``NM``, an empty
value, and generic tokens such as ``PMOS``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PREFIX = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
}

_NOT_MOUNTED = {"nm", "dnp", "nf", "notmounted", "not_mounted", "do not place"}
# "nf" alone is not-mounted in some BOMs, but "100nf" is a capacitor.
# Only the bare token is treated as not-mounted.

_VALUE = re.compile(
    r"""
    ^\s*
    (?P<num>\d+(?:\.\d+)?)
    \s*
    (?P<prefix>[pnuµμmkKMG])?
    \s*
    (?P<unit>ohm|ohms|r|f|h|v|Ω|Ω)?
    \s*
    (?:/\s*(?P<rating>\d+(?:\.\d+)?)\s*(?P<rating_prefix>[pnuµμmkKMG])?\s*(?P<rating_unit>v))?\s*
    $
    """,
    re.IGNORECASE | re.VERBOSE,
)


@dataclass(frozen=True)
class ParsedValue:
    kind: str
    display: str
    magnitude: float | None = None
    voltage_rating: float | None = None
    not_mounted: bool = False
    generic: str | None = None

    @property
    def ohms(self) -> float | None:
        return self.magnitude if self.kind == "resistance" else None

    @property
    def farads(self) -> float | None:
        return self.magnitude if self.kind == "capacitance" else None

    @property
    def henries(self) -> float | None:
        return self.magnitude if self.kind == "inductance" else None


def _scale(prefix: str | None) -> float:
    if not prefix:
        return 1.0
    if prefix in _PREFIX:
        return _PREFIX[prefix]
    lowered = prefix.lower()
    if lowered == "k":
        return 1e3
    if prefix == "M":
        return 1e6
    if lowered == "m":
        return 1e-3
    return _PREFIX.get(lowered, 1.0)


def parse_value(raw: str | None) -> ParsedValue:
    text = "" if raw is None else str(raw).strip()
    if text in {"", "~", "-", "—"}:
        return ParsedValue(kind="empty", display=text)
    token = text.lower().replace(" ", "")
    if token in _NOT_MOUNTED or token in {"n/a", "na", "dnf"}:
        return ParsedValue(kind="not_mounted", display=text, not_mounted=True)
    match = _VALUE.fullmatch(text)
    if match is None:
        return ParsedValue(kind="generic", display=text, generic=text)
    number = float(match.group("num"))
    prefix = match.group("prefix")
    unit = (match.group("unit") or "").lower()
    # A bare "m" before an explicit farad/henry is milli; before nothing it is
    # still milli. "M" with no unit is megaohms (4.7M). "k" with no unit is
    # kilohms, which is how 4.7k / 160k are written.
    if prefix == "M" and not unit:
        scale = 1e6
    elif prefix and prefix.lower() == "k" and not unit:
        scale = 1e3
    elif prefix and prefix.lower() == "m" and unit in {"f", "h"}:
        scale = 1e-3
    else:
        scale = _scale(prefix)
    magnitude = number * scale
    rating = None
    if match.group("rating"):
        rating = float(match.group("rating")) * _scale(match.group("rating_prefix"))
    if unit in {"f"}:
        kind = "capacitance"
    elif unit in {"h"}:
        kind = "inductance"
    elif unit in {"v"}:
        kind = "voltage"
    else:
        kind = "resistance"
    return ParsedValue(
        kind=kind,
        display=text,
        magnitude=magnitude,
        voltage_rating=rating,
    )
