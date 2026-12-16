"""Build the synthetic LTE-breakout stand-in. Not the confidential board."""

from __future__ import annotations

import csv
from pathlib import Path

from testgen.kicad.connectivity import extract_pin_nets
from testgen.kicad.sexpr import NO, YES, Num, Tok, dump, grid_to_mm
from testgen.reference.board_spec import Part
from testgen.reference.library import SYMBOLS, Pin, SymbolDef, symbol_sexpr

HERE = Path(__file__).resolve().parent / "standin_lte_breakout"
NS_NAME = "standin-lte-root"


def _sym(lib_id: str, prefix: str, pins: list[tuple], box: tuple[int, int, int, int]) -> SymbolDef:
    return SymbolDef(
        lib_id=lib_id,
        reference_prefix=prefix,
        units={
            1: tuple(
                Pin(number, name, x, y, angle, etype, length)
                for number, name, x, y, angle, etype, length in pins
            )
        },
        rectangles={0: (box,)},
        hide_pin_numbers=False,
    )


SYMBOLS_LOCAL = dict(SYMBOLS)
SYMBOLS_LOCAL["SY"] = _sym(
    "testgen:SY21195",
    "U",
    [
        ("1", "FB", -12, 4, 0, "input", 2),
        ("2", "EN", -12, -2, 0, "input", 2),
        ("3", "GND", 0, -10, 90, "power_in", 2),
        ("4", "IN", 12, 6, 180, "power_in", 2),
        ("5", "LX", 12, 0, 180, "passive", 2),
        ("6", "BS", 12, -6, 180, "passive", 2),
    ],
    (-8, -8, 8, 8),
)
SYMBOLS_LOCAL["MOD"] = _sym(
    "testgen:EG800K",
    "U",
    [
        ("1", "VBAT", -14, 10, 0, "power_in", 2),
        ("2", "GND", -14, 6, 0, "power_in", 2),
        ("3", "VDD_EXT", 14, 10, 180, "power_out", 2),
        ("4", "RESET", -14, 2, 0, "input", 2),
        ("5", "MAIN_TXD", -14, -2, 0, "bidirectional", 2),
        ("6", "MAIN_RXD", -14, -6, 0, "bidirectional", 2),
        ("7", "MAIN_RTS", 14, 6, 180, "bidirectional", 2),
        ("8", "MAIN_CTS", 14, 2, 180, "bidirectional", 2),
        ("9", "I2C_SDA", 14, -2, 180, "bidirectional", 2),
        ("10", "I2C_SCL", 14, -6, 180, "bidirectional", 2),
        ("11", "ADC0", 14, -10, 180, "input", 2),
        ("12", "NET_STATUS", -14, -10, 0, "output", 2),
        ("13", "USB_BOOT", -14, -14, 0, "input", 2),
        ("14", "MAIN_DTR", -14, 14, 0, "passive", 2),
        ("15", "MAIN_RI", 14, 14, 180, "passive", 2),
        ("16", "MAIN_DCD", -14, 18, 0, "passive", 2),
        ("17", "AUX_TXD", 14, 18, 180, "passive", 2),
        ("18", "AUX_RXD", -14, -18, 0, "passive", 2),
        ("19", "DBG_TXD", 14, -18, 180, "passive", 2),
        ("20", "DBG_RXD", 0, 16, 270, "passive", 2),
        ("21", "ADC1", 0, -20, 90, "passive", 2),
    ],
    (-10, -16, 10, 12),
)
# bidirectional is not in ETYPES. Fix to passive.
SYMBOLS_LOCAL["NPN"] = _sym(
    "testgen:BC817",
    "Q",
    [
        ("1", "B", -8, 0, 0, "input", 2),
        ("2", "C", 0, 8, 270, "passive", 2),
        ("3", "E", 0, -8, 90, "passive", 2),
    ],
    (-3, -5, 3, 5),
)
SYMBOLS_LOCAL["LED"] = _sym(
    "testgen:LED",
    "D",
    [
        ("1", "A", -6, 0, 0, "passive", 2),
        ("2", "K", 6, 0, 180, "passive", 2),
    ],
    (-3, -2, 3, 2),
)
SYMBOLS_LOCAL["LDO"] = _sym(
    "testgen:LDO3",
    "U",
    [
        ("1", "IN", -8, 0, 0, "power_in", 2),
        ("2", "OUT", 8, 0, 180, "power_out", 2),
        ("3", "GND", 0, -8, 90, "power_in", 2),
    ],
    (-5, -5, 5, 5),
)
SYMBOLS_LOCAL["TXB"] = _sym(
    "testgen:TXB0108",
    "U",
    [
        ("1", "VCCA", -10, 4, 0, "power_in", 2),
        ("2", "VCCB", 10, 4, 180, "power_in", 2),
        ("3", "GND", 0, -8, 90, "power_in", 2),
        ("4", "OE", -10, -4, 0, "input", 2),
    ],
    (-6, -6, 6, 6),
)


def _fix_mod_pin_types() -> None:
    pins = []
    for pin in SYMBOLS_LOCAL["MOD"].units[1]:
        etype = "passive" if pin.etype == "bidirectional" else pin.etype
        pins.append(Pin(pin.number, pin.name, pin.x, pin.y, pin.angle, etype, pin.length))
    SYMBOLS_LOCAL["MOD"] = SymbolDef(
        lib_id="testgen:EG800K",
        reference_prefix="U",
        units={1: tuple(pins)},
        rectangles={0: ((-12, -22, 12, 20),)},
        hide_pin_numbers=False,
    )


_fix_mod_pin_types()


def _p(ref, symbol, value, x, y, pins, angle=0, tolerance="n/a", footprint="standin:ref", description=""):
    return Part(
        ref=ref,
        symbol=symbol,
        value=value,
        x=x,
        y=y,
        angle=angle,
        unit=1,
        footprint=footprint,
        tolerance=tolerance,
        mpn="n/a",
        description=description or value,
        pins=tuple(pins),
    )


def _led_parts() -> list[Part]:
    parts: list[Part] = []
    for index, ref, x in ((0, "Q1", 200), (1, "Q3", 280), (2, "Q4", 360), (3, "Q5", 440)):
        base = f"NET_{ref}_B"
        anode = f"NET_LED{index}_A"
        cathode = f"NET_LED{index}_K"
        parts.append(_p(ref, "NPN", "BC817", x, 40, (("1", base), ("2", cathode), ("3", "GND"))))
        parts.append(_p(f"R{40 + index}", "R", "4.7k", x, 70, (("1", "NET_3V3"), ("2", base)), tolerance="1%"))
        parts.append(_p(f"R{44 + index}", "R", "47k", x - 15, 40, (("1", base), ("2", "GND")), angle=270, tolerance="1%"))
        parts.append(_p(f"R{48 + index}", "R", "1k", x + 20, 70, (("1", "NET_3V3"), ("2", anode)), tolerance="1%"))
        parts.append(_p(f"D{10 + index}", "LED", "PLCC-2835", x + 20, 40, (("1", anode), ("2", cathode))))
    return parts


def _parts() -> list[Part]:
    items = [
        _p("J1", "J", "5V_IN", 20, 160, (("1", "NET_VIN"), ("2", "GND")), description="2-pin screw terminal"),
        _p("D1", "D", "SMAJ5.0CA", 70, 150, (("1", "NET_VIN"), ("2", "GND")), angle=270, description="TVS"),
        _p("D2", "D", "SMAJ5.0CA", 90, 150, (("1", "NET_VIN"), ("2", "GND")), angle=270, description="TVS"),
        _p("C1", "C", "100nf", 110, 140, (("1", "NET_VIN"), ("2", "GND")), angle=270),
        _p("C9", "C", "100nf", 130, 140, (("1", "NET_3V3"), ("2", "GND")), angle=270),
        _p("U1", "SY", "SY21195IADC", 180, 160, (
            ("1", "NET_FB"), ("2", "NET_VIN"), ("3", "GND"), ("4", "NET_VIN"), ("5", "NET_LX"), ("6", "NET_BS"),
        ), description="synchronous buck"),
        _p("L1", "L", "3.3uh", 240, 170, (("1", "NET_LX"), ("2", "NET_VBAT"))),
        _p("C2", "C", "22uf/10v", 280, 150, (("1", "NET_VBAT"), ("2", "GND")), angle=270),
        _p("C3", "CP", "100uF", 300, 150, (("1", "NET_VBAT"), ("2", "GND")), angle=270),
        _p("C4", "C", "0.1uf", 220, 140, (("1", "NET_BS"), ("2", "NET_LX"))),
        _p("R1", "R", "160k", 200, 120, (("1", "NET_VBAT"), ("2", "NET_FB")), tolerance="1%"),
        _p("R2", "R", "30k", 160, 100, (("1", "NET_FB"), ("2", "GND")), angle=270, tolerance="1%"),
        _p("R30", "R", "0r", 330, 170, (("1", "NET_VBAT"), ("2", "NET_VBAT_LINK"))),
        _p("U2", "MOD", "EG800K", 400, 150, (
            ("1", "NET_VBAT"), ("2", "GND"), ("3", "NET_VDD_EXT"), ("4", "~{RESET}"),
            ("5", "NET_MAIN_TXD"), ("6", "NET_MAIN_RXD"), ("7", "NET_MAIN_RTS"), ("8", "NET_MAIN_CTS"),
            ("9", "NET_I2C_SDA"), ("10", "NET_I2C_SCL"),             ("11", "NET_ADC0"), ("12", "NET_STATUS"),
            ("13", "NET_USB_BOOT"),
            ("14", "NET_MAIN_DTR"), ("15", "NET_MAIN_RI"), ("16", "NET_MAIN_DCD"),
            ("17", "NET_AUX_TXD"), ("18", "NET_AUX_RXD"),
            ("19", "NET_DBG_TXD"), ("20", "NET_DBG_RXD"), ("21", "NET_ADC1"),
        )),
        _p("J8", "J", "AUX", 760, 80, (("1", "NET_AUX_TXD"), ("2", "NET_AUX_RXD"))),
        _p("J9", "J", "DBG", 800, 80, (("1", "NET_DBG_TXD"), ("2", "GND"))),
        _p("J3", "J", "3V3", 20, 80, (("1", "NET_3V3"), ("2", "GND")), description="3.3 V header"),
        _p("U3", "TXB", "TXB0108PW", 80, 80, (
            ("1", "NET_3V3"), ("2", "NET_VDD_EXT"), ("3", "GND"), ("4", "NET_3V3"),
        )),
        _p("J4", "J", "UART", 140, 80, (("1", "NET_MAIN_TXD"), ("2", "GND"))),
        _p("J5", "J", "SIM", 480, 150, (("1", "NET_SIM"), ("2", "GND"))),
        _p("J6", "J", "U.FL", 520, 150, (("1", "NET_ANT"), ("2", "GND"))),
        _p("J7", "J", "TP2P", 560, 150, (("1", "NET_VBAT_LINK"), ("2", "GND")), description="2-pole test point"),
        _p("U9", "LDO", "MYSTERY_LDO", 480, 80, (("1", "NET_VBAT"), ("2", "NET_MYSTERY"), ("3", "GND"))),
        _p("Q2", "PMOS", "PMOS", 600, 150, (("1", "NET_Q2_G"), ("2", "NET_Q2_D"), ("3", "NET_VBAT"))),
        _p("C5", "C", "1.8pf", 640, 150, (("1", "NET_ANT"), ("2", "GND"))),
        _p("C6", "C", "NM", 680, 150, (("1", "NET_VBAT"), ("2", "GND"))),
        _p("C8", "C", "", 720, 150, (("1", "NET_VBAT"), ("2", "GND")), description="empty value"),
    ]
    return items + _led_parts()


def _rotate(x: int, y: int, angle: int) -> tuple[int, int]:
    if angle == 0:
        return x, y
    if angle == 90:
        return -y, x
    if angle == 180:
        return -x, -y
    if angle == 270:
        return y, -x
    raise ValueError(angle)


def _outward(dx: int, dy: int) -> tuple[int, int]:
    if dx == 0 and dy == 0:
        return 0, -1
    if abs(dx) >= abs(dy):
        return (1 if dx > 0 else -1), 0
    return 0, (1 if dy > 0 else -1)


def _emit(parts: list[Part]) -> str:
    import uuid

    root = str(uuid.uuid5(uuid.UUID("8f3c1c2e-7b4a-4d6e-9c11-2a6e5b7d4f10"), NS_NAME))
    lib = ["lib_symbols"]
    for key in ("R", "C", "CP", "L", "D", "J", "TP", "GND", "PMOS", "SY", "MOD", "NPN", "LED", "LDO", "TXB"):
        lib.append(symbol_sexpr(SYMBOLS_LOCAL[key]))
    tree: list = [
        "kicad_sch",
        ["version", 20260306],
        ["generator", "testgen-standin"],
        ["generator_version", "0.1.0"],
        ["uuid", root],
        ["paper", "A2"],
        lib,
    ]
    anchors: dict[str, tuple[int, int]] = {}
    gnd_alias_used = False
    wire_index = 0
    for part in parts:
        if part.symbol == "TP":
            continue
        pins = {pin.number: pin for pin in SYMBOLS_LOCAL[part.symbol].units[part.unit]}
        for number, net in part.pins:
            pin = pins[number]
            dx, dy = _rotate(pin.x, pin.y, part.angle)
            start = (part.x + dx, part.y + dy)
            ox, oy = _outward(dx, dy)
            end = (start[0] + ox * 5, start[1] + oy * 5)
            tree.append(
                [
                    "wire",
                    ["pts", ["xy", grid_to_mm(start[0]), grid_to_mm(start[1])], ["xy", grid_to_mm(end[0]), grid_to_mm(end[1])]],
                    ["stroke", ["width", 0], ["type", Tok("default")]],
                    ["uuid", str(uuid.uuid5(uuid.UUID(root), f"w{wire_index}"))],
                ]
            )
            wire_index += 1
            anchors.setdefault(net, end)
            if net == "GND":
                value = "GND"
                if not gnd_alias_used:
                    value = "GND_1"
                    gnd_alias_used = True
                _add_power(tree, end, value, root, wire_index)
            elif net == "~{RESET}":
                tree.append(
                    [
                        "global_label",
                        "~{RESET}",
                        ["shape", Tok("input")],
                        ["at", grid_to_mm(end[0]), grid_to_mm(end[1]), 0],
                        ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]],
                        ["uuid", str(uuid.uuid5(uuid.UUID(root), f"g{wire_index}"))],
                    ]
                )
            else:
                tree.append(
                    [
                        "label",
                        net,
                        ["at", grid_to_mm(end[0]), grid_to_mm(end[1]), 0],
                        ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]],
                        ["uuid", str(uuid.uuid5(uuid.UUID(root), f"l{wire_index}"))],
                    ]
                )
    tp_nets = {
        "TP1": "NET_VIN",
        "TP2": "NET_VBAT",
        "TP3": "NET_FB",
        "TP4": "NET_VDD_EXT",
        "TP5": "NET_3V3",
        "TP8": "NET_LED0_A",
        "TP9": "NET_MYSTERY",
        "TP10": "GND",
    }
    placed = list(parts)
    for ref, net in tp_nets.items():
        x, y = anchors[net]
        placed.append(
            _p(ref, "TP", "TestPoint", x, y, (("1", net),), description=f"Test point on {net}")
        )
    for part in placed:
        tree.append(_instance(part, root))
    tree.append(["sheet_instances", ["path", "/", ["page", "1"]]])
    return dump(tree) + "\n", placed


def _add_power(tree: list, at: tuple[int, int], value: str, root: str, index: int) -> None:
    import uuid

    part = _p(f"#PWR{index:02d}", "GND", value, at[0], at[1], (("1", "GND"),), description="ground")
    part = Part(
        ref=part.ref,
        symbol="GND",
        value=value,
        x=at[0],
        y=at[1],
        angle=0,
        unit=1,
        footprint="",
        tolerance="n/a",
        mpn="n/a",
        description="ground",
        pins=(("1", "GND"),),
        in_bom=False,
    )
    tree.append(_instance(part, root, hide_reference=True))


def _instance(part: Part, root: str, hide_reference: bool = False) -> list:
    import uuid

    node: list = [
        "symbol",
        ["lib_id", SYMBOLS_LOCAL[part.symbol].lib_id],
        ["at", grid_to_mm(part.x), grid_to_mm(part.y), part.angle],
        ["unit", 1],
        ["body_style", 1],
        ["exclude_from_sim", NO],
        ["in_bom", YES if part.in_bom else NO],
        ["on_board", YES if part.in_bom else NO],
        ["in_pos_files", NO],
        ["dnp", NO],
        ["uuid", str(uuid.uuid5(uuid.UUID(root), part.ref + str(part.x)))],
        ["property", "Reference", part.ref, ["at", grid_to_mm(part.x), grid_to_mm(part.y + 6), 0], ["show_name", NO], ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]],
        ["property", "Value", part.value, ["at", grid_to_mm(part.x), grid_to_mm(part.y - 6), 0], ["show_name", NO], ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]],
        ["property", "Footprint", part.footprint, ["at", grid_to_mm(part.x), grid_to_mm(part.y), 0], ["hide", YES], ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]],
        ["property", "Datasheet", "~", ["at", grid_to_mm(part.x), grid_to_mm(part.y), 0], ["hide", YES], ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]],
        ["property", "Description", part.description, ["at", grid_to_mm(part.x), grid_to_mm(part.y), 0], ["hide", YES], ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]],
        ["property", "Tolerance", part.tolerance, ["at", grid_to_mm(part.x), grid_to_mm(part.y), 0], ["hide", YES], ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]],
    ]
    if hide_reference:
        node[11].insert(5, ["hide", YES])
    for number, _net in part.pins:
        node.append(["pin", number, ["uuid", str(uuid.uuid5(uuid.UUID(root), part.ref + number))]])
    node.append(
        ["instances", ["project", "standin_lte_breakout", ["path", "/" + root, ["reference", part.ref], ["unit", 1]]]]
    )
    return node


def _netlist(parts: list[Part]) -> str:
    nets: dict[str, list[tuple[str, str]]] = {}
    for part in parts:
        if not part.in_bom:
            continue
        for number, net in part.pins:
            nets.setdefault(net, []).append((part.ref, number))
    body = ["export", ["version", "E"], ["design", ["source", "standin.kicad_sch"], ["tool", "testgen-standin"]], ["components"]]
    for part in parts:
        if part.in_bom:
            body[3].append(["comp", ["ref", part.ref], ["value", part.value]])
    net_root: list = ["nets"]
    for code, name in enumerate(sorted(nets), start=1):
        item: list = ["net", ["code", str(code)], ["name", name]]
        for ref, number in nets[name]:
            item.append(["node", ["ref", ref], ["pin", number]])
        net_root.append(item)
    body.append(net_root)
    return dump(body) + "\n"


def _write_boms(parts: list[Part], folder: Path) -> None:
    rows = [part for part in parts if part.in_bom and not part.ref.startswith("TP")]
    # TPs are on the board; include them.
    rows = [part for part in parts if part.in_bom]
    with (folder / "bom_kicad.csv").open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["Reference", "Value", "Tolerance", "Footprint", "Manufacturer Part Number", "Description"],
            lineterminator="\n",
        )
        writer.writeheader()
        for part in rows:
            writer.writerow(
                {
                    "Reference": part.ref,
                    "Value": part.value,
                    "Tolerance": part.tolerance,
                    "Footprint": part.footprint,
                    "Manufacturer Part Number": part.mpn,
                    "Description": part.description,
                }
            )
    grouped: dict[tuple[str, str], list[str]] = {}
    for part in rows:
        grouped.setdefault((part.value, part.footprint), []).append(part.ref)
    with (folder / "bom_user.csv").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("Id;Designator;Footprint;Quantity;Designation;Supplier and ref\n")
        for index, ((value, footprint), refs) in enumerate(sorted(grouped.items()), start=1):
            handle.write(
                f"{index};{', '.join(refs)};{footprint};{len(refs)};{value};STANDIN\n"
            )


def build() -> None:
    HERE.mkdir(parents=True, exist_ok=True)
    schematic, placed = _emit(_parts())
    extracted = extract_pin_nets(schematic)
    expected = {}
    for part in placed:
        if not part.in_bom:
            continue
        for number, net in part.pins:
            expected[(part.ref, number)] = "GND" if net == "GND" else net
    if extracted != expected:
        differ = [key for key in expected if extracted.get(key) != expected[key]][:12]
        raise SystemExit(f"stand-in connectivity mismatch {differ} missing {set(expected)-set(extracted)}")
    (HERE / "standin.kicad_sch").write_text(schematic, encoding="utf-8")
    (HERE / "standin.net").write_text(_netlist(placed), encoding="utf-8")
    (HERE / "standin.kicad_pro").write_text(
        '{"meta":{"filename":"standin.kicad_pro","version":3},"sheets":[["%s",""]],"text_variables":{}}\n' % schematic.split('(uuid "')[1].split('"')[0],
        encoding="utf-8",
    )
    _write_boms(placed, HERE)
    (HERE / "board.yaml").write_text(
        """board_name: Stand-in LTE breakout
revision: A
project: standin_lte_breakout
resistor_tolerance_percent: 1
vref_tolerance_percent: 1
inputs:
  - id: vin
    connector: J1
    nominal_voltage_v: 5.0
    tolerance_percent: 2
  - id: v3v3
    connector: J3
    nominal_voltage_v: 3.3
    tolerance_percent: 2
led:
  forward_voltage_v: 2.0
  forward_tolerance_v: 0.2
  vce_sat_v: 0.2
""",
        encoding="utf-8",
    )
    print(f"Wrote {HERE}")


if __name__ == "__main__":
    build()

