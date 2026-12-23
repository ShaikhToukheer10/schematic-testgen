"""Shared adapter interface and graph assembly.

Each EDA adapter produces component records plus pin-to-net connectivity.
``assemble_graph`` turns that pair and a CSV BOM into the ``BoardGraph``
that ``solve.engine.derive_ir`` already consumes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from testgen.kicad.connectivity import canonical_net_name
from testgen.parse.bom import load_bom_parts
from testgen.parse.schematic import BoardGraph, Component, PinInfo
from testgen.parse.values import parse_value


@dataclass
class ComponentRecord:
    ref: str
    value: str = ""
    footprint: str = ""
    description: str = ""
    tolerance: str | None = None
    pin_names: dict[str, str] = field(default_factory=dict)


class EDAAdapter(Protocol):
    """Load one board from a project path into the shared graph model."""

    name: str

    def matches(self, path: Path) -> bool:
        """Return True when this adapter can read ``path``."""

    def load(self, path: Path, bom: Path) -> BoardGraph:
        """Parse the board and BOM into a connectivity graph."""


def assemble_graph(
    records: dict[str, ComponentRecord],
    pin_nets: dict[tuple[str, str], str],
    bom_path: Path,
    source: str,
    warnings: tuple[str, ...] = (),
    eda: str = "",
) -> BoardGraph:
    """Build a ``BoardGraph`` from normalized records, pin nets, and a BOM."""

    raw_nets = tuple(sorted({net for net in pin_nets.values() if net}))
    normalized = {
        (ref, pin): canonical_net_name(net) if net else net
        for (ref, pin), net in pin_nets.items()
    }
    bom_by_ref = {part.ref: part for part in load_bom_parts(bom_path)}
    refs = set(records) | {ref for ref, _pin in normalized}
    bom_warnings = tuple(
        f"BOM designator {ref} is not in the schematic. It was not added as a component."
        for ref in sorted(bom_by_ref)
        if ref not in refs
    )
    components: dict[str, Component] = {}
    for ref in refs:
        record = records.get(ref, ComponentRecord(ref=ref))
        bom = bom_by_ref.get(ref)
        value = (bom.value if bom and bom.value else record.value) or ""
        parsed = parse_value(value)
        names = record.pin_names
        pins = []
        for (pin_ref, number), net in sorted(normalized.items()):
            if pin_ref != ref:
                continue
            pins.append(PinInfo(number=number, name=names.get(number, number), net=net))
        components[ref] = Component(
            ref=ref,
            value=value,
            parsed=parsed,
            footprint=(bom.footprint if bom and bom.footprint else record.footprint),
            description=(bom.description if bom and bom.description else record.description),
            tolerance=(bom.tolerance if bom and bom.tolerance else record.tolerance),
            pins=pins,
            not_mounted=parsed.not_mounted,
            manufacturer_part=(bom.manufacturer_part if bom and bom.manufacturer_part else ""),
        )
    return BoardGraph(
        components=components,
        pin_nets=normalized,
        source=source,
        warnings=warnings + bom_warnings,
        eda=eda,
        raw_nets=raw_nets,
    )


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[tuple[int, int], tuple[int, int]] = {}

    def add(self, point: tuple[int, int]) -> None:
        self.parent.setdefault(point, point)

    def find(self, point: tuple[int, int]) -> tuple[int, int]:
        self.add(point)
        while self.parent[point] != point:
            self.parent[point] = self.parent[self.parent[point]]
            point = self.parent[point]
        return point

    def union(self, left: tuple[int, int], right: tuple[int, int]) -> None:
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left != root_right:
            self.parent[root_right] = root_left


def _as_point(x: float | int | str, y: float | int | str) -> tuple[int, int]:
    return (int(round(float(x))), int(round(float(y))))


def _on_segment(
    point: tuple[int, int],
    start: tuple[int, int],
    end: tuple[int, int],
) -> bool:
    (px, py), (ax, ay), (bx, by) = point, start, end
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if cross != 0:
        return False
    return min(ax, bx) <= px <= max(ax, bx) and min(ay, by) <= py <= max(ay, by)


def connect_geometry(
    wires: list[list[tuple[int, int]]],
    junctions: list[tuple[int, int]],
    named: list[tuple[tuple[int, int], str]],
    pins: list[tuple[str, str, tuple[int, int]]],
) -> dict[tuple[str, str], str]:
    """Union wires, junctions, labels, and pins, then name each island."""

    islands = _UnionFind()
    wire_segments: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for wire in wires:
        for point in wire:
            islands.add(point)
        for start, end in zip(wire, wire[1:]):
            islands.union(start, end)
            wire_segments.append((start, end))
    hotspots = [point for point, _name in named] + [point for _ref, _pin, point in pins] + list(junctions)
    for point in hotspots:
        islands.add(point)
        for start, end in wire_segments:
            if point == start or point == end or _on_segment(point, start, end):
                islands.union(point, start)
    names: dict[tuple[int, int], str] = {}

    def name_island(point: tuple[int, int], net: str) -> None:
        net = canonical_net_name(net)
        if not net:
            return
        root = islands.find(point)
        previous = names.get(root)
        if previous is not None and previous != net:
            raise ValueError(f"Net conflict at {point}: {previous} vs {net}")
        names[root] = net

    for point, net in named:
        name_island(point, net)

    unnamed = 1
    connections: dict[tuple[str, str], str] = {}
    for ref, pin, point in pins:
        root = islands.find(point)
        net = names.get(root)
        if net is None:
            net = f"N${unnamed}"
            unnamed += 1
            names[root] = net
        connections[(ref, pin)] = net
    return connections
