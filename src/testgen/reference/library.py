"""Embedded KiCad symbols for the reference board.

Pin coordinates are integer multiples of 1.27 mm. The pin ``at`` position is
the connection point. The pin angle points from that point back toward the
body, matching the Device:R symbol in KiCad (top pin angle 270).
"""

from __future__ import annotations

from dataclasses import dataclass

from testgen.kicad.sexpr import (
    DEFAULT,
    INPUT,
    LINE,
    NO,
    NONE,
    Num,
    OUTPUT,
    PASSIVE,
    POWER_IN,
    POWER_OUT,
    YES,
    grid_to_mm,
)

ETYPES = {
    "passive": PASSIVE,
    "power_in": POWER_IN,
    "power_out": POWER_OUT,
    "input": INPUT,
    "output": OUTPUT,
}


@dataclass(frozen=True)
class Pin:
    number: str
    name: str
    x: int
    y: int
    angle: int
    etype: str
    length: int = 1


@dataclass(frozen=True)
class SymbolDef:
    lib_id: str
    reference_prefix: str
    units: dict[int, tuple[Pin, ...]]
    rectangles: dict[int, tuple[tuple[int, int, int, int], ...]]
    hide_pin_numbers: bool = True
    hide_pin_names: bool = False
    power: bool = False
    in_bom: bool = True

    @property
    def short_name(self) -> str:
        return self.lib_id.split(":")[-1]


def _font() -> list:
    return ["font", ["size", Num("1.27"), Num("1.27")]]


def _effects() -> list:
    return ["effects", _font()]


def _rect(x1: int, y1: int, x2: int, y2: int) -> list:
    return [
        "rectangle",
        ["start", grid_to_mm(x1), grid_to_mm(y1)],
        ["end", grid_to_mm(x2), grid_to_mm(y2)],
        ["stroke", ["width", Num("0.254")], ["type", DEFAULT]],
        ["fill", ["type", NONE]],
    ]


def _pin(pin: Pin) -> list:
    return [
        "pin",
        ETYPES[pin.etype],
        LINE,
        ["at", grid_to_mm(pin.x), grid_to_mm(pin.y), pin.angle],
        ["length", grid_to_mm(pin.length)],
        ["name", pin.name, _effects()],
        ["number", pin.number, _effects()],
    ]


def _lib_property(name: str, value: str, hide: bool = False) -> list:
    node = [
        "property",
        name,
        value,
        ["at", Num("0"), Num("0"), 0],
        ["show_name", NO],
        ["do_not_autoplace", NO],
        _effects(),
    ]
    if hide:
        node.insert(6, ["hide", YES])
    return node


def symbol_sexpr(defn: SymbolDef) -> list:
    pin_names: list = ["pin_names", ["offset", Num("0.254")]]
    if defn.hide_pin_names:
        pin_names.append(["hide", YES])
    body: list = [
        "symbol",
        defn.lib_id,
        ["pin_numbers", ["hide", YES if defn.hide_pin_numbers else NO]],
        pin_names,
        ["exclude_from_sim", NO],
        ["in_bom", YES if defn.in_bom else NO],
        ["on_board", YES if defn.in_bom else NO],
        ["in_pos_files", YES if defn.in_bom else NO],
        ["duplicate_pin_numbers_are_jumpers", NO],
        _lib_property("Reference", defn.reference_prefix),
        _lib_property("Value", defn.short_name),
        _lib_property("Footprint", "", hide=True),
        _lib_property("Datasheet", "", hide=True),
        _lib_property("Description", defn.short_name, hide=True),
    ]
    if defn.power:
        # KiCad writes this as a nested list, (power), not a bare atom.
        body.insert(2, ["power"])
    for unit in sorted(set(defn.units) | set(defn.rectangles)):
        child: list = ["symbol", f"{defn.short_name}_{unit}_1"]
        for rect in defn.rectangles.get(unit, ()):
            child.append(_rect(*rect))
        for pin in defn.units.get(unit, ()):
            child.append(_pin(pin))
        body.append(child)
    body.append(["embedded_fonts", NO])
    return body


def _two_pin(
    lib_id: str,
    prefix: str,
    left_name: str,
    right_name: str,
    left_num: str = "1",
    right_num: str = "2",
    etype: str = "passive",
) -> SymbolDef:
    """Horizontal two-pin part. Pin 1 on the left, pin 2 on the right."""

    return SymbolDef(
        lib_id=lib_id,
        reference_prefix=prefix,
        units={
            1: (
                Pin(left_num, left_name, -4, 0, 0, etype, length=2),
                Pin(right_num, right_name, 4, 0, 180, etype, length=2),
            )
        },
        rectangles={0: ((-2, -1, 2, 1),)},
        hide_pin_names=True,
    )


R = _two_pin("testgen:R", "R", "~", "~")
F = _two_pin("testgen:F", "F", "~", "~")
L = _two_pin("testgen:L", "L", "1", "2")
C = _two_pin("testgen:C", "C", "~", "~")
CP = _two_pin("testgen:CP", "C", "+", "-")
D = SymbolDef(
    lib_id="testgen:D",
    reference_prefix="D",
    units={
        1: (
            Pin("1", "K", -4, 0, 0, "passive", length=2),
            Pin("2", "A", 4, 0, 180, "passive", length=2),
        )
    },
    rectangles={0: ((-2, -2, 2, 2),)},
    hide_pin_names=False,
)
Z = SymbolDef(
    lib_id="testgen:Z",
    reference_prefix="D",
    units=D.units,
    rectangles={0: ((-2, -2, 2, 2),)},
    hide_pin_names=False,
)
J = SymbolDef(
    lib_id="testgen:J",
    reference_prefix="J",
    units={
        1: (
            Pin("1", "1", 5, 2, 180, "passive", length=2),
            Pin("2", "2", 5, -2, 180, "passive", length=2),
        )
    },
    rectangles={0: ((-3, -4, 3, 4),)},
    hide_pin_names=False,
)
TP = SymbolDef(
    lib_id="testgen:TP",
    reference_prefix="TP",
    units={1: (Pin("1", "1", 0, 0, 0, "passive", length=0),)},
    rectangles={0: ((-2, -2, 2, 2),)},
    hide_pin_names=True,
)
BUCK = SymbolDef(
    lib_id="testgen:LM2596",
    reference_prefix="U",
    units={
        1: (
            Pin("1", "VIN", -10, 4, 0, "power_in", length=2),
            Pin("5", "~{ON/OFF}", -10, -4, 0, "input", length=2),
            Pin("3", "GND", 0, -8, 90, "power_in", length=2),
            Pin("2", "OUTPUT", 10, 4, 180, "power_out", length=2),
            Pin("4", "FB", 10, -2, 180, "input", length=2),
        )
    },
    rectangles={0: ((-8, -6, 8, 6),)},
    hide_pin_numbers=False,
)
LDO = SymbolDef(
    lib_id="testgen:AMS1117",
    reference_prefix="U",
    units={
        1: (
            Pin("3", "VIN", -9, 2, 0, "power_in", length=2),
            Pin("1", "GND", 0, -7, 90, "power_in", length=2),
            Pin("2", "VOUT", 9, 2, 180, "power_out", length=2),
            Pin("4", "TAB", 9, -2, 180, "power_out", length=2),
        )
    },
    rectangles={0: ((-7, -5, 7, 5),)},
    hide_pin_numbers=False,
)
OA = SymbolDef(
    lib_id="testgen:LM358",
    reference_prefix="U",
    units={
        1: (
            Pin("3", "+", -10, 2, 0, "input", length=2),
            Pin("2", "-", -10, -2, 0, "input", length=2),
            Pin("1", "OUT", 10, 0, 180, "output", length=2),
        ),
        2: (
            Pin("5", "+", -10, 2, 0, "input", length=2),
            Pin("6", "-", -10, -2, 0, "input", length=2),
            Pin("7", "OUT", 10, 0, 180, "output", length=2),
        ),
        3: (
            Pin("8", "VCC", 0, 8, 270, "power_in", length=2),
            Pin("4", "VEE", 0, -8, 90, "power_in", length=2),
        ),
    },
    rectangles={
        1: ((-8, -5, 8, 5),),
        2: ((-8, -5, 8, 5),),
        3: ((-4, -6, 4, 6),),
    },
    hide_pin_numbers=False,
)
OPTO = SymbolDef(
    lib_id="testgen:PC817",
    reference_prefix="U",
    units={
        1: (
            Pin("1", "A", -10, 2, 0, "passive", length=2),
            Pin("2", "K", -10, -2, 0, "passive", length=2),
            Pin("4", "C", 10, 2, 180, "passive", length=2),
            Pin("3", "E", 10, -2, 180, "passive", length=2),
        )
    },
    rectangles={0: ((-8, -5, 8, 5),)},
    hide_pin_numbers=False,
)
PMOS = SymbolDef(
    lib_id="testgen:Q_PMOS",
    reference_prefix="Q",
    units={
        1: (
            Pin("1", "G", -8, 0, 0, "input", length=2),
            Pin("2", "D", 0, 8, 270, "passive", length=2),
            Pin("3", "S", 0, -8, 90, "passive", length=2),
        )
    },
    rectangles={0: ((-3, -5, 3, 5),)},
    hide_pin_numbers=False,
)
GND = SymbolDef(
    lib_id="testgen:GND",
    reference_prefix="#PWR",
    units={1: (Pin("1", "GND", 0, 0, 270, "power_in", length=0),)},
    rectangles={0: ((-2, -1, 2, 0),)},
    hide_pin_names=True,
    power=True,
    in_bom=False,
)
PWR_FLAG = SymbolDef(
    lib_id="testgen:PWR_FLAG",
    reference_prefix="#FLG",
    units={1: (Pin("1", "pwr", 0, 0, 90, "power_out", length=0),)},
    rectangles={0: ((-2, -1, 2, 1),)},
    hide_pin_names=True,
    power=True,
    in_bom=False,
)

SYMBOLS: dict[str, SymbolDef] = {
    "R": R,
    "F": F,
    "L": L,
    "C": C,
    "CP": CP,
    "D": D,
    "Z": Z,
    "J": J,
    "TP": TP,
    "BUCK": BUCK,
    "LDO": LDO,
    "OA": OA,
    "OPTO": OPTO,
    "PMOS": PMOS,
    "GND": GND,
    "PWR_FLAG": PWR_FLAG,
}
