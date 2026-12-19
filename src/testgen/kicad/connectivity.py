"""Recover pin-to-net connectivity from a generated KiCad schematic.

Wires join their endpoints. A local label, or a power symbol other than
PWR_FLAG, names that island. The reference board is checked with this so the
schematic, netlist, and BOM cannot drift apart.
"""

from __future__ import annotations

from pathlib import Path

import re

from sexpdata import Symbol, loads

from testgen.kicad.sexpr import mm_to_grid

_GROUND_NAME = re.compile(r"^GND(?:_\d+)?$", re.IGNORECASE)

Point = tuple[int, int]


def _atom(value: object) -> str:
    if isinstance(value, Symbol):
        return value.value()
    return str(value)


def _head(node: list) -> str:
    return _atom(node[0]) if node else ""


def _children(node: list, name: str) -> list[list]:
    return [child for child in node if isinstance(child, list) and child and _head(child) == name]


def _child(node: list, name: str) -> list | None:
    found = _children(node, name)
    return found[0] if found else None


def canonical_net_name(name: str) -> str:
    """Normalize a KiCad net name.

    ``kicad-cli`` prefixes a root-sheet local label with ``/`` (``/NET_3V3``).
    Ground aliases ``GND``, ``GND_1``, and ``/GND`` collapse onto ``GND``.
    """

    token = name.strip().lstrip("/")
    if _GROUND_NAME.fullmatch(token):
        return "GND"
    return token


def rotate_offset(x: int, y: int, angle: int) -> tuple[int, int]:
    """Rotate a library offset. Library Y grows upward."""

    if angle == 0:
        return x, y
    if angle == 90:
        return -y, x
    if angle == 180:
        return -x, -y
    if angle == 270:
        return y, -x
    raise ValueError(f"Unsupported rotation {angle}")


def schematic_pin_offset(x: int, y: int, angle: int) -> tuple[int, int]:
    """Map a library pin offset onto the schematic sheet.

    KiCad symbol libraries use Y upward. The schematic sheet uses Y downward,
    so the rotated library Y is negated. Verified against kicad-cli 10.0.9:
    a connector pin at library (5, 2) lands at sheet offset (5, -2) when the
    symbol angle is 0.
    """

    rotated_x, rotated_y = rotate_offset(x, y, angle)
    return rotated_x, -rotated_y


def _xy(node: list) -> Point:
    return (mm_to_grid(node[1]), mm_to_grid(node[2]))


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[Point, Point] = {}

    def add(self, point: Point) -> None:
        self.parent.setdefault(point, point)

    def find(self, point: Point) -> Point:
        self.add(point)
        while self.parent[point] != point:
            self.parent[point] = self.parent[self.parent[point]]
            point = self.parent[point]
        return point

    def union(self, left: Point, right: Point) -> None:
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left != root_right:
            self.parent[root_right] = root_left


def _lib_pins(lib_symbol: list) -> dict[int, list[tuple[str, int, int]]]:
    full_name = _atom(lib_symbol[1])
    short = full_name.split(":")[-1]
    prefix = short + "_"
    by_unit: dict[int, list[tuple[str, int, int]]] = {}
    for child in _children(lib_symbol, "symbol"):
        child_name = _atom(child[1])
        if not child_name.startswith(prefix):
            continue
        unit_text = child_name[len(prefix) :].split("_", 1)[0]
        unit = int(unit_text)
        pins: list[tuple[str, int, int]] = []
        for pin in _children(child, "pin"):
            at = _child(pin, "at")
            number = _child(pin, "number")
            if at is None or number is None:
                continue
            pins.append((_atom(number[1]), mm_to_grid(at[1]), mm_to_grid(at[2])))
        by_unit.setdefault(unit, []).extend(pins)
    return by_unit


def _is_power_lib(lib_symbol: list) -> bool:
    for child in lib_symbol:
        if isinstance(child, Symbol) and child.value() == "power":
            return True
        if isinstance(child, list) and child and _atom(child[0]) == "power":
            return True
    return False


def _property(symbol: list, name: str) -> str | None:
    for prop in _children(symbol, "property"):
        if len(prop) >= 3 and _atom(prop[1]) == name:
            return _atom(prop[2])
    return None


def extract_pin_nets(schematic_text: str) -> dict[tuple[str, str], str]:
    """Return ``{(reference, pin number): net name}`` for placed parts."""

    tree = loads(schematic_text)
    if _head(tree) != "kicad_sch":
        raise ValueError("Not a KiCad schematic")
    lib_symbols = _child(tree, "lib_symbols")
    if lib_symbols is None:
        raise ValueError("Schematic has no lib_symbols")

    pin_geometry: dict[str, dict[int, list[tuple[str, int, int]]]] = {}
    power_libs: set[str] = set()
    for symbol in _children(lib_symbols, "symbol"):
        lib_id = _atom(symbol[1])
        pin_geometry[lib_id] = _lib_pins(symbol)
        if _is_power_lib(symbol):
            power_libs.add(lib_id)

    islands = _UnionFind()
    for wire in _children(tree, "wire"):
        pts = _child(wire, "pts")
        if pts is None:
            continue
        coords = [_xy(point) for point in _children(pts, "xy")]
        if len(coords) == 2:
            islands.union(coords[0], coords[1])

    names: dict[Point, str] = {}

    def name_island(point: Point, net: str) -> None:
        net = canonical_net_name(net)
        root = islands.find(point)
        previous = names.get(root)
        if previous is not None and previous != net:
            raise ValueError(f"Net conflict at {point}: {previous} vs {net}")
        names[root] = net

    for kind in ("label", "global_label", "hierarchical_label"):
        for label in _children(tree, kind):
            at = _child(label, "at")
            if at is not None and len(label) > 1:
                name_island(_xy(at), _atom(label[1]))

    pending: list[tuple[str, str, Point]] = []
    for symbol in _children(tree, "symbol"):
        lib_node = _child(symbol, "lib_id")
        at = _child(symbol, "at")
        unit_node = _child(symbol, "unit")
        if lib_node is None or at is None or unit_node is None:
            continue
        lib_id = _atom(lib_node[1])
        origin = _xy(at)
        angle = int(at[3]) if len(at) > 3 else 0
        unit = int(_atom(unit_node[1]))
        reference = _property(symbol, "Reference") or ""
        value = _property(symbol, "Value") or ""
        for number, local_x, local_y in pin_geometry.get(lib_id, {}).get(unit, []):
            dx, dy = schematic_pin_offset(local_x, local_y, angle)
            world = (origin[0] + dx, origin[1] + dy)
            if lib_id in power_libs and value != "PWR_FLAG":
                name_island(world, value)
            if reference.startswith("#"):
                continue
            pending.append((reference, number, world))

    connections: dict[tuple[str, str], str] = {}
    missing: list[str] = []
    for reference, number, world in pending:
        net = names.get(islands.find(world))
        if net is None:
            missing.append(f"{reference} pin {number} at {world}")
            continue
        connections[(reference, number)] = net
    if missing:
        raise ValueError("Unnamed pins: " + "; ".join(missing))
    return connections


def load_pin_nets(path: Path) -> dict[tuple[str, str], str]:
    return extract_pin_nets(Path(path).read_text(encoding="utf-8"))
