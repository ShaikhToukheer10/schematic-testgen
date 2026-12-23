"""Build a connectivity graph from a KiCad 10 schematic, netlist, and BOM."""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from sexpdata import Symbol, loads

from testgen.kicad.connectivity import canonical_net_name, extract_pin_nets
from testgen.parse.bom import BomPart, load_bom_parts
from testgen.parse.values import ParsedValue, parse_value
from testgen.tools.locate import find_kicad_cli


def _atom(value: object) -> str:
    return value.value() if isinstance(value, Symbol) else str(value)


def _children(node: list, name: str) -> list[list]:
    return [child for child in node if isinstance(child, list) and child and _atom(child[0]) == name]


def _child(node: list, name: str) -> list | None:
    found = _children(node, name)
    return found[0] if found else None


def normalize_pin_name(name: str) -> str:
    """Compare pin names after dropping KiCad subscript markup.

    The official TXB0108 symbol names its supplies ``V_{CCA}`` and ``V_{CCB}``.
    Stripping ``{``, ``}``, and ``_`` makes those match ``VCCA`` and ``VCCB``.
    """

    return name.replace("{", "").replace("}", "").replace("_", "").upper()


@dataclass
class PinInfo:
    number: str
    name: str
    net: str


@dataclass
class Component:
    ref: str
    value: str
    parsed: ParsedValue
    footprint: str
    description: str
    tolerance: str | None
    pins: list[PinInfo] = field(default_factory=list)
    not_mounted: bool = False
    manufacturer_part: str = ""

    def pin_net(self, name_or_number: str) -> str | None:
        key = name_or_number.lower()
        normalized = normalize_pin_name(name_or_number)
        for pin in self.pins:
            if pin.number == name_or_number or pin.name.lower() == key:
                return pin.net
            if normalize_pin_name(pin.name) == normalized:
                return pin.net
        return None

    def nets_named(self, *names: str) -> dict[str, str]:
        wanted = {normalize_pin_name(name) for name in names}
        found: dict[str, str] = {}
        for pin in self.pins:
            if normalize_pin_name(pin.name) in wanted:
                found[pin.name.upper() if pin.name.isupper() else pin.name] = pin.net
                found[pin.name] = pin.net
        return found


@dataclass
class BoardGraph:
    components: dict[str, Component]
    pin_nets: dict[tuple[str, str], str]
    source: str
    warnings: tuple[str, ...] = ()
    eda: str = ""
    raw_nets: tuple[str, ...] = ()

    def nets_of(self, ref: str) -> list[str]:
        return [pin.net for pin in self.components[ref].pins] if ref in self.components else []

    def components_on(self, net: str) -> list[Component]:
        found = []
        for component in self.components.values():
            if any(pin.net == net for pin in component.pins):
                found.append(component)
        return found


def _pin_names_by_lib(tree: list) -> dict[str, dict[str, str]]:
    lib_symbols = _child(tree, "lib_symbols")
    names: dict[str, dict[str, str]] = {}
    if lib_symbols is None:
        return names
    for symbol in _children(lib_symbols, "symbol"):
        lib_id = _atom(symbol[1])
        short = lib_id.split(":")[-1]
        mapping: dict[str, str] = {}
        for child in _children(symbol, "symbol"):
            for pin in _children(child, "pin"):
                number = _child(pin, "number")
                name = _child(pin, "name")
                if number is None or name is None:
                    continue
                mapping[_atom(number[1])] = _atom(name[1])
        if mapping:
            names[lib_id] = mapping
            names[short] = mapping
    return names


def _property(symbol: list, name: str) -> str:
    for prop in _children(symbol, "property"):
        if len(prop) >= 3 and _atom(prop[1]) == name:
            return _atom(prop[2])
    return ""


def _schematic_components(text: str) -> dict[str, dict[str, str]]:
    tree = loads(text)
    records: dict[str, dict[str, str]] = {}
    for symbol in _children(tree, "symbol"):
        reference = _property(symbol, "Reference")
        if not reference or reference.startswith("#"):
            continue
        current = records.get(reference)
        value = _property(symbol, "Value")
        if current is None:
            records[reference] = {
                "value": value,
                "footprint": _property(symbol, "Footprint"),
                "description": _property(symbol, "Description"),
                "tolerance": _property(symbol, "Tolerance"),
                "lib_id": _atom(_child(symbol, "lib_id")[1]) if _child(symbol, "lib_id") else "",
            }
        elif value and not current["value"]:
            current["value"] = value
    return records


def parse_kicad_netlist(text: str) -> dict[tuple[str, str], str]:
    tree = loads(text)
    nets = next(child for child in tree if isinstance(child, list) and child and _atom(child[0]) == "nets")
    found: dict[tuple[str, str], str] = {}
    for net in nets[1:]:
        name = None
        for item in net:
            if isinstance(item, list) and item and _atom(item[0]) == "name":
                name = canonical_net_name(_atom(item[1]))
        if not name:
            continue
        for item in net:
            if not (isinstance(item, list) and item and _atom(item[0]) == "node"):
                continue
            ref = pin = None
            for piece in item:
                if isinstance(piece, list) and piece and _atom(piece[0]) == "ref":
                    ref = _atom(piece[1])
                if isinstance(piece, list) and piece and _atom(piece[0]) == "pin":
                    pin = _atom(piece[1])
            if ref and pin:
                found[(ref, pin)] = name
    return found


def _export_netlist_text(schematic: Path) -> str | None:
    cli = find_kicad_cli()
    if cli is None:
        return None
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "export.net"
        completed = subprocess.run(
            [
                str(cli),
                "sch",
                "export",
                "netlist",
                "--format",
                "kicadsexpr",
                "-o",
                str(target),
                str(schematic),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode == 0 and target.is_file():
            return target.read_text(encoding="utf-8")
    return None


def load_pin_connectivity(schematic: Path) -> tuple[dict[tuple[str, str], str], str]:
    """Prefer a fresh kicad-cli export, then a committed ``.net``, then the schematic."""

    exported = _export_netlist_text(schematic)
    if exported:
        return parse_kicad_netlist(exported), "kicad-cli"
    sibling = schematic.with_suffix(".net")
    if sibling.is_file():
        return parse_kicad_netlist(sibling.read_text(encoding="utf-8")), sibling.name
    text = schematic.read_text(encoding="utf-8")
    return extract_pin_nets(text), "schematic"


def find_schematic(path: Path) -> Path:
    candidate = Path(path)
    if candidate.is_file() and candidate.suffix == ".kicad_sch":
        return candidate
    if candidate.is_dir():
        matches = sorted(candidate.glob("*.kicad_sch"))
        if len(matches) == 1:
            return matches[0]
        named = candidate / f"{candidate.name}.kicad_sch"
        if named.is_file():
            return named
        if matches:
            return matches[0]
    raise FileNotFoundError(f"No .kicad_sch at {path}")


def build_graph(schematic: Path, bom_path: Path) -> BoardGraph:
    schematic = find_schematic(schematic)
    text = schematic.read_text(encoding="utf-8")
    tree = loads(text)
    pin_names = _pin_names_by_lib(tree)
    records = _schematic_components(text)
    pin_nets, source = load_pin_connectivity(schematic)
    raw_nets = tuple(sorted({net for net in pin_nets.values()} | ({"GND_1"} if "GND_1" in text else set())))
    sibling = schematic.with_suffix(".net")
    if sibling.is_file() and "GND_1" in sibling.read_text(encoding="utf-8"):
        raw_nets = tuple(sorted(set(raw_nets) | {"GND_1"}))
    bom_by_ref = {part.ref: part for part in load_bom_parts(bom_path)}
    components: dict[str, Component] = {}
    refs = set(records) | {ref for ref, _pin in pin_nets}
    warnings = tuple(
        f"BOM designator {ref} is not in the schematic. It was not added as a component."
        for ref in sorted(bom_by_ref)
        if ref not in refs
    )
    for ref in refs:
        record = records.get(ref, {})
        bom = bom_by_ref.get(ref)
        value = (bom.value if bom and bom.value else record.get("value", "")) or ""
        parsed = parse_value(value)
        lib_id = record.get("lib_id", "")
        names = pin_names.get(lib_id) or pin_names.get(lib_id.split(":")[-1], {})
        pins = []
        for (pin_ref, number), net in sorted(pin_nets.items()):
            if pin_ref != ref:
                continue
            pins.append(PinInfo(number=number, name=names.get(number, number), net=net))
        components[ref] = Component(
            ref=ref,
            value=value,
            parsed=parsed,
            footprint=(bom.footprint if bom and bom.footprint else record.get("footprint", "")),
            description=(bom.description if bom and bom.description else record.get("description", "")),
            tolerance=(bom.tolerance if bom and bom.tolerance else record.get("tolerance") or None),
            pins=pins,
            not_mounted=parsed.not_mounted,
            manufacturer_part=(bom.manufacturer_part if bom and bom.manufacturer_part else ""),
        )
    return BoardGraph(
        components=components,
        pin_nets=pin_nets,
        source=source,
        warnings=warnings,
        eda="kicad",
        raw_nets=raw_nets,
    )
