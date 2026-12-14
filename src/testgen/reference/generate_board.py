"""Write the reference board schematic, netlist, and BOM from board_spec.

The schematic uses net labels on short pin stubs instead of long wires, so the
connectivity check does not depend on a router. Run:

    python -m testgen.reference.generate_board
"""

from __future__ import annotations

import csv
import json
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from testgen import __version__
from testgen.kicad.connectivity import extract_pin_nets
from testgen.kicad.sexpr import NO, YES, Num, Tok, dump, grid_to_mm
from testgen.reference.board_spec import (
    BOARD_REVISION,
    BOARD_TITLE,
    PARTS,
    PROJECT_NAME,
    ROOT_UUID_NAME,
    STAGE_NOTES,
    Part,
)
from testgen.reference.library import SYMBOLS, Pin, SymbolDef

STUB = 5
NS = uuid.UUID("8f3c1c2e-7b4a-4d6e-9c11-2a6e5b7d4f10")
Point = tuple[int, int]


def uid(name: str) -> str:
    return str(uuid.uuid5(NS, name))


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _rotate(x: int, y: int, angle: int) -> tuple[int, int]:
    if angle == 0:
        return x, y
    if angle == 90:
        return -y, x
    if angle == 180:
        return -x, -y
    if angle == 270:
        return y, -x
    raise ValueError(f"Unsupported rotation {angle}")


def _outward(dx: int, dy: int) -> tuple[int, int]:
    if dx == 0 and dy == 0:
        return (0, -1)
    if abs(dx) >= abs(dy):
        return (1 if dx > 0 else -1, 0)
    return (0, 1 if dy > 0 else -1)


@dataclass(frozen=True)
class Stub:
    part_ref: str
    pin: str
    net: str
    start: Point
    end: Point


def _symbol_pins(part: Part) -> tuple[Pin, ...]:
    return SYMBOLS[part.symbol].units[part.unit]


def _assigned(part: Part) -> dict[str, str]:
    pins = _symbol_pins(part)
    assigned = dict(part.pins)
    expected = {pin.number for pin in pins}
    if set(assigned) != expected:
        raise ValueError(
            f"{part.ref} unit {part.unit} pins {sorted(expected)} "
            f"but spec has {sorted(assigned)}"
        )
    return assigned


def build_stubs(parts: tuple[Part, ...] | list[Part]) -> list[Stub]:
    stubs: list[Stub] = []
    for part in parts:
        if part.symbol == "TP":
            continue
        assigned = _assigned(part)
        for pin in _symbol_pins(part):
            dx, dy = _rotate(pin.x, pin.y, part.angle)
            start = (part.x + dx, part.y + dy)
            ox, oy = _outward(dx, dy)
            end = (start[0] + ox * STUB, start[1] + oy * STUB)
            stubs.append(Stub(part.ref, pin.number, assigned[pin.number], start, end))
    _reject_shorts(stubs)
    return stubs


def _on_segment(point: Point, start: Point, end: Point) -> bool:
    px, py = point
    x1, y1 = start
    x2, y2 = end
    if x1 == x2:
        return px == x1 and min(y1, y2) <= py <= max(y1, y2)
    if y1 == y2:
        return py == y1 and min(x1, x2) <= px <= max(x1, x2)
    return False


def _reject_shorts(stubs: list[Stub]) -> None:
    for index, stub in enumerate(stubs):
        for other in stubs[index + 1 :]:
            if stub.net == other.net:
                continue
            shared = (
                _on_segment(stub.start, other.start, other.end)
                or _on_segment(stub.end, other.start, other.end)
                or _on_segment(other.start, stub.start, stub.end)
                or _on_segment(other.end, stub.start, stub.end)
            )
            if shared:
                raise ValueError(
                    f"Stub short between {stub.part_ref}.{stub.pin} ({stub.net}) "
                    f"and {other.part_ref}.{other.pin} ({other.net})"
                )


def place_test_points(stubs: list[Stub]) -> list[Part]:
    anchors: dict[str, Point] = {}
    for stub in stubs:
        anchors.setdefault(stub.net, stub.end)
    placed: list[Part] = [part for part in PARTS if part.symbol != "TP"]
    for part in PARTS:
        if part.symbol != "TP":
            continue
        net = part.pins[0][1]
        if net not in anchors:
            raise ValueError(f"{part.ref} net {net} has no stub to land on")
        ax, ay = anchors[net]
        placed.append(replace(part, x=ax, y=ay))
    return placed


def _ref_key(ref: str) -> tuple[str, int]:
    prefix = "".join(ch for ch in ref if ch.isalpha())
    digits = "".join(ch for ch in ref if ch.isdigit())
    return (prefix, int(digits) if digits else 0)


def _effects() -> list:
    return ["effects", ["font", ["size", Num("1.27"), Num("1.27")]]]


def _property(
    name: str,
    value: str,
    x: int,
    y: int,
    *,
    hide: bool = False,
) -> list:
    node: list = [
        "property",
        name,
        value,
        ["at", grid_to_mm(x), grid_to_mm(y), 0],
        ["show_name", NO],
        ["do_not_autoplace", YES],
    ]
    if hide:
        node.append(["hide", YES])
    node.append(_effects())
    return node


def _instance_symbol(
    part: Part,
    root_uuid: str,
    *,
    reference: str | None = None,
    value: str | None = None,
    hide_reference: bool = False,
    hide_value: bool = False,
) -> list:
    defn: SymbolDef = SYMBOLS[part.symbol]
    reference = part.ref if reference is None else reference
    value = part.value if value is None else value
    node: list = [
        "symbol",
        ["lib_id", defn.lib_id],
        ["at", grid_to_mm(part.x), grid_to_mm(part.y), part.angle],
        ["unit", part.unit],
        ["body_style", 1],
        ["exclude_from_sim", NO],
        ["in_bom", YES if part.in_bom else NO],
        ["on_board", YES if part.in_bom else NO],
        ["in_pos_files", YES if part.in_bom else NO],
        ["dnp", NO],
        ["uuid", uid(f"sym-{reference}-{part.unit}-{part.x}-{part.y}")],
        _property("Reference", reference, part.x, part.y + 7, hide=hide_reference),
        _property("Value", value, part.x, part.y - 7, hide=hide_value),
        _property("Footprint", part.footprint, part.x, part.y, hide=True),
        _property("Datasheet", part.datasheet, part.x, part.y, hide=True),
        _property("Description", part.description, part.x, part.y, hide=True),
        _property("Tolerance", part.tolerance, part.x, part.y, hide=True),
        _property("Manufacturer Part Number", part.mpn, part.x, part.y, hide=True),
    ]
    for pin in _symbol_pins(part):
        node.append(["pin", pin.number, ["uuid", uid(f"pin-{reference}-{part.unit}-{pin.number}")]])
    node.append(
        [
            "instances",
            [
                "project",
                PROJECT_NAME,
                [
                    "path",
                    "/" + root_uuid,
                    ["reference", reference],
                    ["unit", part.unit],
                    ["value", value],
                ],
            ],
        ]
    )
    return node


def build_schematic(parts: list[Part], stubs: list[Stub]) -> str:
    root_uuid = uid(ROOT_UUID_NAME)
    lib_nodes = ["lib_symbols"]
    for key in (
        "R",
        "F",
        "L",
        "C",
        "CP",
        "D",
        "Z",
        "J",
        "TP",
        "BUCK",
        "LDO",
        "OA",
        "OPTO",
        "PMOS",
        "GND",
        "PWR_FLAG",
    ):
        from testgen.reference.library import symbol_sexpr

        lib_nodes.append(symbol_sexpr(SYMBOLS[key]))

    tree: list = [
        "kicad_sch",
        ["version", 20260306],
        ["generator", "testgen"],
        ["generator_version", __version__],
        ["uuid", root_uuid],
        ["paper", "A3"],
        [
            "title_block",
            ["title", BOARD_TITLE],
            ["date", "2026-12-14"],
            ["rev", BOARD_REVISION],
            ["company", "schematic-testgen"],
            ["comment", 1, "Five-stage reference board. Symbols are embedded."],
            ["comment", 2, "Open in KiCad 10.0. Logic ground and power ground are tied."],
        ],
        lib_nodes,
    ]
    for index, (x, y, text) in enumerate(STAGE_NOTES):
        tree.append(
            [
                "text",
                text,
                ["at", grid_to_mm(x), grid_to_mm(y), 0],
                ["effects", ["font", ["size", Num("1.27"), Num("1.27")]], ["justify", Tok("left"), Tok("bottom")]],
                ["uuid", uid(f"note-{index}")],
            ]
        )
    for index, stub in enumerate(stubs):
        tree.append(
            [
                "wire",
                ["pts", ["xy", grid_to_mm(stub.start[0]), grid_to_mm(stub.start[1])],
                 ["xy", grid_to_mm(stub.end[0]), grid_to_mm(stub.end[1])]],
                ["stroke", ["width", 0], ["type", Tok("default")]],
                ["uuid", uid(f"wire-{index}-{stub.part_ref}-{stub.pin}")],
            ]
        )
        if stub.net == "GND":
            continue
        tree.append(
            [
                "label",
                stub.net,
                ["at", grid_to_mm(stub.end[0]), grid_to_mm(stub.end[1]), 0],
                _effects(),
                ["uuid", uid(f"label-{index}-{stub.part_ref}-{stub.pin}")],
            ]
        )

    gnd_serial = 0
    seen_gnd: set[Point] = set()
    for stub in stubs:
        if stub.net != "GND" or stub.end in seen_gnd:
            continue
        seen_gnd.add(stub.end)
        gnd_serial += 1
        ghost = Part(
            ref=f"#PWR{gnd_serial:02d}",
            symbol="GND",
            value="GND",
            x=stub.end[0],
            y=stub.end[1],
            angle=0,
            unit=1,
            footprint="",
            tolerance="n/a",
            mpn="n/a",
            description="Ground",
            pins=(("1", "GND"),),
            in_bom=False,
        )
        tree.append(
            _instance_symbol(
                ghost,
                root_uuid,
                reference=ghost.ref,
                value="GND",
                hide_reference=True,
            )
        )

    flag_targets = ("NET_24V_PROT", "GND")
    anchors: dict[str, Point] = {}
    for stub in stubs:
        anchors.setdefault(stub.net, stub.end)
    for index, net in enumerate(flag_targets, start=1):
        point = anchors[net]
        flag = Part(
            ref=f"#FLG{index:02d}",
            symbol="PWR_FLAG",
            value="PWR_FLAG",
            x=point[0],
            y=point[1],
            angle=0,
            unit=1,
            footprint="",
            tolerance="n/a",
            mpn="n/a",
            description="Power flag",
            pins=(("1", net),),
            in_bom=False,
        )
        tree.append(
            _instance_symbol(
                flag,
                root_uuid,
                reference=flag.ref,
                value="PWR_FLAG",
                hide_reference=True,
            )
        )

    for part in parts:
        tree.append(_instance_symbol(part, root_uuid))

    tree.append(["sheet_instances", ["path", "/", ["page", "1"]]])
    return dump(tree) + "\n"


def _bom_rows(parts: list[Part]) -> list[dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for part in parts:
        if not part.in_bom:
            continue
        row = {
            "Reference": part.ref,
            "Value": part.value,
            "Tolerance": part.tolerance,
            "Footprint": part.footprint,
            "Manufacturer Part Number": part.mpn,
            "Description": part.description,
        }
        previous = rows.get(part.ref)
        if previous is not None and previous != row:
            raise ValueError(f"Inconsistent BOM fields for {part.ref}")
        rows[part.ref] = row
    return [rows[ref] for ref in sorted(rows, key=_ref_key)]


def write_bom(path: Path, parts: list[Part]) -> None:
    columns = [
        "Reference",
        "Value",
        "Tolerance",
        "Footprint",
        "Manufacturer Part Number",
        "Description",
    ]
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(_bom_rows(parts))


def _pin_map(parts: list[Part]) -> dict[tuple[str, str], str]:
    mapping: dict[tuple[str, str], str] = {}
    for part in parts:
        if not part.in_bom:
            continue
        for number, net in part.pins:
            key = (part.ref, number)
            previous = mapping.get(key)
            if previous is not None and previous != net:
                raise ValueError(f"{part.ref} pin {number} is both {previous} and {net}")
            mapping[key] = net
    return mapping


def build_netlist(parts: list[Part]) -> str:
    rows = {row["Reference"]: row for row in _bom_rows(parts)}
    components: list = ["components"]
    for ref in sorted(rows, key=_ref_key):
        part = next(item for item in parts if item.ref == ref and item.in_bom)
        components.append(
            [
                "comp",
                ["ref", ref],
                ["value", part.value],
                ["footprint", part.footprint],
                ["datasheet", part.datasheet],
                ["description", part.description],
                [
                    "fields",
                    ["field", ["name", "Tolerance"], part.tolerance],
                    ["field", ["name", "Manufacturer Part Number"], part.mpn],
                ],
                ["libsource", ["lib", "testgen"], ["part", SYMBOLS[part.symbol].short_name]],
                ["sheetpath", ["names", "/"], ["tstamps", "/" + uid(ROOT_UUID_NAME)]],
                ["tstamps", uid(f"comp-{ref}")],
            ]
        )
    pin_map = _pin_map(parts)
    by_net: dict[str, list[tuple[str, str]]] = {}
    for (ref, number), net in pin_map.items():
        by_net.setdefault(net, []).append((ref, number))
    net_names = sorted(by_net, key=lambda name: (name != "GND", name))
    nets: list = ["nets"]
    for code, name in enumerate(net_names, start=1):
        net_node: list = ["net", ["code", str(code)], ["name", name]]
        nodes = sorted(by_net[name], key=lambda item: (_ref_key(item[0]), int(item[1])))
        for ref, number in nodes:
            net_node.append(["node", ["ref", ref], ["pin", number]])
        nets.append(net_node)
    tree = [
        "export",
        ["version", "E"],
        [
            "design",
            ["source", f"{PROJECT_NAME}.kicad_sch"],
            ["date", "2026-12-14T00:00:00"],
            ["tool", f"testgen {__version__}"],
        ],
        components,
        nets,
    ]
    return dump(tree) + "\n"


def build_project() -> str:
    payload = {
        "meta": {"filename": f"{PROJECT_NAME}.kicad_pro", "version": 3},
        "sheets": [[uid(ROOT_UUID_NAME), ""]],
        "text_variables": {},
        "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
        "libraries": {"pinned_symbol_libs": [], "pinned_footprint_libs": []},
        "board": {},
        "pcbnew": {},
        "erc": {},
        "net_settings": {},
    }
    return json.dumps(payload, indent=2) + "\n"


def generate(root: Path | None = None) -> Path:
    root = repo_root() if root is None else Path(root)
    board = root / "reference_board"
    board.mkdir(parents=True, exist_ok=True)
    stubs = build_stubs(PARTS)
    parts = place_test_points(stubs)
    schematic = build_schematic(parts, stubs)
    extracted = extract_pin_nets(schematic)
    expected = _pin_map(parts)
    if extracted != expected:
        missing = sorted(set(expected) - set(extracted))
        extra = sorted(set(extracted) - set(expected))
        differ = sorted(key for key in expected.keys() & extracted.keys() if expected[key] != extracted[key])
        details = []
        for key in differ[:12]:
            details.append(f"{key[0]}.{key[1]}: spec {expected[key]} schematic {extracted[key]}")
        raise ValueError(
            "Schematic connectivity does not match the part list. "
            f"missing={missing[:8]} extra={extra[:8]} differ={details}"
        )
    (board / f"{PROJECT_NAME}.kicad_sch").write_text(schematic, encoding="utf-8", newline="\n")
    (board / f"{PROJECT_NAME}.kicad_pro").write_text(build_project(), encoding="utf-8", newline="\n")
    (board / f"{PROJECT_NAME}.net").write_text(build_netlist(parts), encoding="utf-8", newline="\n")
    write_bom(board / f"{PROJECT_NAME}_bom.csv", parts)
    return board


def main() -> None:
    board = generate()
    print(f"Wrote reference board files in {board}")


if __name__ == "__main__":
    main()
