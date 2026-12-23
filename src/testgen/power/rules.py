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

# TI LM2717-ADJ: dual adjustable buck. Datasheet Vfb is 1.258 V typical,
# 1.236 V to 1.286 V over the specified range.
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

# Quectel-style module rail. The voltage is a datasheet rule for this pin
# name, not a calculation from the upstream buck.
MODULE_OUTPUTS = {
    "VDD_EXT": (1.8, 5.0),
}


def match_regulator_channels(component: Component) -> tuple[RegulatorRule, ...]:
    key = _value_key(component.value)
    if "LM2717" in key:
        return (LM2717_FB1, LM2717_FB2)
    rule = match_regulator(component)
    return (rule,) if rule is not None else ()


def match_regulator(component: Component) -> RegulatorRule | None:
    key = _value_key(component.value)
    if "LM2717" in key:
        return LM2717_FB1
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
