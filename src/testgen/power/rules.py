"""Small regulator rule library.

Numbers that are not in a rule stay ``needs_rule``. Nothing here invents a
rail voltage from a generic part such as ``PMOS``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from testgen.parse.schematic import Component


@dataclass(frozen=True)
class RegulatorRule:
    name: str
    kind: str  # fb_divider, fixed
    vref: float | None
    vref_tolerance_percent: float
    fixed_voltage: float | None = None
    fixed_tolerance_percent: float | None = None
    vin_min: float | None = None
    vin_max: float | None = None
    fb_pin: str = "FB"
    vin_pin: str = "IN"
    vout_pin: str | None = None
    lx_pin: str | None = None
    vref_min: float | None = None
    vref_max: float | None = None
    channel: str = ""
    requires_board_tolerance: bool = False
    fb_tied_to_output: bool = False


def _value_key(value: str) -> str:
    return re.sub(r"[^A-Z0-9.]+", "", value.upper())


# SY21195 feedback is 0.6 V. The rule default tolerance is 1 percent;
# a board config can override vref_tolerance_percent.
SY21195 = RegulatorRule(
    name="SY21195",
    kind="fb_divider",
    vref=0.6,
    vref_tolerance_percent=1.0,
    vin_min=4.5,
    vin_max=18.0,
    fb_pin="FB",
    vin_pin="IN",
    lx_pin="LX",
)

LM2596_5 = RegulatorRule(
    name="LM2596-5.0",
    kind="fixed",
    vref=None,
    vref_tolerance_percent=0.0,
    fixed_voltage=5.0,
    fixed_tolerance_percent=4.0,
    vin_min=7.0,
    vin_max=40.0,
    vout_pin="OUTPUT",
    vin_pin="VIN",
)

LM2596_ADJ = RegulatorRule(
    name="LM2596-ADJ",
    kind="fb_divider",
    vref=1.23,
    vref_tolerance_percent=2.0,
    vin_min=4.5,
    vin_max=40.0,
    fb_pin="FB",
    vin_pin="VIN",
    lx_pin="OUTPUT",
)

AMS1117_33 = RegulatorRule(
    name="AMS1117-3.3",
    kind="fixed",
    vref=None,
    vref_tolerance_percent=0.0,
    fixed_voltage=3.3,
    fixed_tolerance_percent=1.5,
    vin_min=4.75,
    vin_max=12.0,
    vout_pin="VOUT",
    vin_pin="VIN",
)

# TI LM2717-ADJ (SNVS407C): dual adjustable buck. Datasheet Vfb is 1.258 V
# typical, 1.236 V to 1.286 V over the specified range.
LM2717_FB1 = RegulatorRule(
    name="LM2717-ADJ",
    kind="fb_divider",
    vref=1.258,
    vref_tolerance_percent=2.23,
    vin_min=4.0,
    vin_max=20.0,
    fb_pin="FB1",
    vin_pin="VIN",
    lx_pin="SW1",
    vref_min=1.236,
    vref_max=1.286,
    channel="1",
)

LM2717_FB2 = RegulatorRule(
    name="LM2717-ADJ",
    kind="fb_divider",
    vref=1.258,
    vref_tolerance_percent=2.23,
    vin_min=4.0,
    vin_max=20.0,
    fb_pin="FB2",
    vin_pin="VIN",
    lx_pin="SW2",
    vref_min=1.236,
    vref_max=1.286,
    channel="2",
)

# TI LM2717 (SNVS253D): buck 1 is a fixed 3.3 V output. FB1 is meant to
# connect directly to that output. The electrical table prints only typical
# VFB1 (3.3 V) and VFB2 (1.267 V), with no min or max, so pass limits need
# regulator_tolerance_percent from the board config.
LM2717_FIXED_FB1 = RegulatorRule(
    name="LM2717",
    kind="fixed",
    vref=3.3,
    vref_tolerance_percent=0.0,
    fixed_voltage=3.3,
    vin_min=4.0,
    vin_max=20.0,
    fb_pin="FB1",
    vin_pin="VIN",
    lx_pin="SW1",
    channel="1",
    requires_board_tolerance=True,
    fb_tied_to_output=True,
)

LM2717_FIXED_FB2 = RegulatorRule(
    name="LM2717",
    kind="fb_divider",
    vref=1.267,
    vref_tolerance_percent=0.0,
    vin_min=4.0,
    vin_max=20.0,
    fb_pin="FB2",
    vin_pin="VIN",
    lx_pin="SW2",
    channel="2",
    requires_board_tolerance=True,
)

_LM2717_TOKEN = re.compile(r"LM2717[A-Z0-9./+_#-]*", re.IGNORECASE)
_FIXED_LM2717_KEYS = frozenset(
    {
        "LM2717",
        "LM2717MT",
        "LM2717MTX",
        "LM2717NOPB",
        "LM2717MTNOPB",
        "LM2717MTXNOPB",
    }
)


def _marking_tokens(text: str) -> list[str]:
    compact = re.sub(r"\s+", "", (text or "").upper())
    return _LM2717_TOKEN.findall(compact)


def _token_variant(token: str) -> str | None:
    key = _value_key(token)
    if not key.startswith("LM2717"):
        return None
    if "ADJ" in key:
        return "adj"
    if key in _FIXED_LM2717_KEYS:
        return "fixed"
    return "unknown"


def _variants_in(text: str) -> set[str]:
    found: set[str] = set()
    for token in _marking_tokens(text):
        variant = _token_variant(token)
        if variant:
            found.add(variant)
    return found


def lm2717_variant(component: Component) -> str | None:
    """Tell LM2717 from LM2717-ADJ using value, manufacturer part, then description.

    Returns ``adj``, ``fixed``, ``ambiguous``, or None when the part is not an
    LM2717. Value and manufacturer part win over a family name in the
    description, so ``LM2717-ADJ`` plus a description that only says ``LM2717``
    stays adjustable. Conflicting value and manufacturer part are ambiguous.
    """

    labelled = (
        ("value", _variants_in(component.value)),
        ("mpn", _variants_in(getattr(component, "manufacturer_part", "") or "")),
        ("description", _variants_in(component.description)),
    )
    primary = [variants for label, variants in labelled if label in {"value", "mpn"} and variants]
    use = primary or [variants for _label, variants in labelled if variants]
    if not use:
        return None
    combined: set[str] = set()
    for variants in use:
        combined |= variants
    if "unknown" in combined or ("adj" in combined and "fixed" in combined):
        return "ambiguous"
    if "adj" in combined:
        return "adj"
    if "fixed" in combined:
        return "fixed"
    return "ambiguous"


def lm2717_match_problem(component: Component) -> str | None:
    if lm2717_variant(component) != "ambiguous":
        return None
    return (
        f"{component.ref} is marked as an LM2717, but the value, manufacturer part, "
        "or description do not agree on LM2717 versus LM2717-ADJ. "
        "No voltage is invented until the fitted part is identified."
    )

# Quectel-style module rail. The voltage is a datasheet rule for this pin
# name, not a calculation from the upstream buck.
MODULE_OUTPUTS = {
    "VDD_EXT": (1.8, 5.0),
}


def match_regulator_channels(component: Component) -> tuple[RegulatorRule, ...]:
    variant = lm2717_variant(component)
    if variant == "adj":
        return (LM2717_FB1, LM2717_FB2)
    if variant == "fixed":
        return (LM2717_FIXED_FB1, LM2717_FIXED_FB2)
    if variant == "ambiguous":
        return ()
    rule = match_regulator(component)
    return (rule,) if rule is not None else ()


def match_regulator(component: Component) -> RegulatorRule | None:
    variant = lm2717_variant(component)
    if variant == "adj":
        return LM2717_FB1
    if variant == "fixed":
        return LM2717_FIXED_FB1
    if variant == "ambiguous":
        return None
    key = _value_key(component.value)
    if "SY21195" in key:
        return SY21195
    if "LM2596" in key and ("50" in key or "5.0" in component.value):
        return LM2596_5
    if "LM2596" in key and "ADJ" in key:
        return LM2596_ADJ
    if "AMS1117" in key and "3.3" in component.value:
        return AMS1117_33
    if "AMS1117" in key and "5.0" in component.value:
        return RegulatorRule(
            name="AMS1117-5.0",
            kind="fixed",
            vref=None,
            vref_tolerance_percent=0.0,
            fixed_voltage=5.0,
            fixed_tolerance_percent=1.5,
            vout_pin="VOUT",
            vin_pin="VIN",
        )
    # A part that exposes FB is a divider regulator only when we know Vref.
    if component.pin_net("FB") and component.pin_net("IN") and "SY21195" not in key:
        return None
    return None


def looks_like_unruled_regulator(component: Component) -> bool:
    if match_regulator(component) is not None:
        return False
    if component.parsed.kind in {"resistance", "capacitance", "inductance"}:
        return False
    names = {pin.name.upper() for pin in component.pins}
    numbers = {pin.number.upper() for pin in component.pins}
    labels = names | numbers
    if {"IN", "OUT"}.issubset(labels) or {"VIN", "VOUT"}.issubset(labels):
        return True
    if {"SW", "FB"}.issubset(labels):
        return True
    if {"SW1", "FB1"}.issubset(labels) or {"SW2", "FB2"}.issubset(labels):
        return True
    return False
