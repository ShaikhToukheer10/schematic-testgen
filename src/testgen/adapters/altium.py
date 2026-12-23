"""Altium Protel netlists and OLE2 ``.SchDoc`` schematics."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import olefile

from testgen.adapters.base import ComponentRecord, _as_point, assemble_graph, connect_geometry
from testgen.parse.schematic import BoardGraph

_LOG = logging.getLogger(__name__)
_PIN_TOKEN = re.compile(r"^([A-Za-z]+[A-Za-z0-9]*)-(.+)$")
_DIR = {0: (1, 0), 1: (0, 1), 2: (-1, 0), 3: (0, -1)}


def _read_text(path: Path) -> str:
    data = Path(path).read_bytes()
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def looks_like_protel_netlist(path: Path) -> bool:
    try:
        text = _read_text(path).lstrip()
    except OSError:
        return False
    return text.startswith("[") or text.startswith("(")


def parse_protel_netlist(text: str) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str]]:
    records: dict[str, ComponentRecord] = {}
    pin_nets: dict[tuple[str, str], str] = {}
    lines = [line.rstrip("\r") for line in text.splitlines()]
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if line == "[":
            block: list[str] = []
            index += 1
            while index < len(lines) and lines[index].strip() != "]":
                block.append(lines[index].strip())
                index += 1
            nonempty = [item for item in block if item]
            if nonempty:
                ref = nonempty[0]
                footprint = nonempty[1] if len(nonempty) > 1 else ""
                value = nonempty[2] if len(nonempty) > 2 else ""
                records[ref] = ComponentRecord(ref=ref, value=value, footprint=footprint, description=value)
        elif line == "(":
            block = []
            index += 1
            while index < len(lines) and lines[index].strip() != ")":
                item = lines[index].strip()
                if item:
                    block.append(item)
                index += 1
            if block:
                net = block[0]
                for token in block[1:]:
                    match = _PIN_TOKEN.match(token)
                    if match is None:
                        continue
                    ref, pin = match.group(1), match.group(2)
                    pin_nets[(ref, pin)] = net
                    records.setdefault(ref, ComponentRecord(ref=ref))
        index += 1
    if not pin_nets:
        raise ValueError("Protel netlist has no nets")
    return records, pin_nets


def _parse_record_payload(payload: bytes) -> dict[str, str]:
    text = payload.decode("latin-1", errors="replace").strip("\x00")
    fields: dict[str, str] = {}
    for piece in text.split("|"):
        if not piece or "=" not in piece:
            continue
        key, value = piece.split("=", 1)
        fields[key.upper()] = value
    return fields


def parse_fileheader(stream: bytes) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    offset = 0
    while offset + 4 <= len(stream):
        length = int.from_bytes(stream[offset : offset + 4], "little")
        offset += 4
        if length <= 0 or offset + length > len(stream):
            break
        payload = stream[offset : offset + length]
        offset += length
        records.append(_parse_record_payload(payload))
    if not records:
        # Fallback for files that were stored as concatenated pipe records.
        text = stream.decode("latin-1", errors="replace")
        for chunk in text.split("\x00"):
            if "RECORD=" in chunk.upper() or "HEADER=" in chunk.upper():
                records.append(_parse_record_payload(chunk.encode("latin-1", errors="replace")))
    return records


def _coord(record: dict[str, str], axis: str) -> int:
    whole = record.get(f"LOCATION.{axis}", record.get(axis, "0")) or "0"
    frac = record.get(f"LOCATION.{axis}_FRAC", "0") or "0"
    try:
        value = float(whole) + float(frac) / 100000.0
    except ValueError:
        value = 0.0
    return int(round(value))


def _owner_record(records: list[dict[str, str]], owner: str) -> dict[str, str] | None:
    try:
        index = int(owner)
    except ValueError:
        return None
    for candidate in (index + 1, index, index - 1):
        if 0 <= candidate < len(records) and records[candidate].get("RECORD") == "1":
            return records[candidate]
    return None


def parse_schdoc(path: Path) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str], tuple[str, ...]]:
    if not olefile.isOleFile(str(path)):
        raise ValueError(f"{path} is not an OLE2 compound document")
    with olefile.OleFileIO(str(path)) as ole:
        if not ole.exists("FileHeader"):
            raise ValueError(f"{path} has no FileHeader stream")
        stream = ole.openstream("FileHeader").read()
    records = parse_fileheader(stream)
    warnings: list[str] = []
    components_by_index: dict[int, ComponentRecord] = {}
    records_out: dict[str, ComponentRecord] = {}
    wires: list[list[tuple[int, int]]] = []
    junctions: list[tuple[int, int]] = []
    named: list[tuple[tuple[int, int], str]] = []

    for index, record in enumerate(records):
        kind = record.get("RECORD", "")
        if kind == "1":
            comment = record.get("COMMENT") or record.get("LIBREFERENCE") or ""
            components_by_index[index] = ComponentRecord(
                ref="",
                value=comment,
                footprint=record.get("FOOTPRINT") or record.get("PATTERN") or "",
                description=record.get("COMPONENTDESCRIPTION") or record.get("LIBREFERENCE") or "",
            )
        elif kind in {"15", "16"}:
            warnings.append(
                "Altium hierarchical sheet symbol or sheet entry was found. "
                "Cross-sheet connectivity is merged by net name when labels match."
            )
        elif kind == "27":
            count = int(record.get("LOCATIONCOUNT") or "0")
            points = []
            for item in range(1, count + 1):
                points.append(_as_point(record.get(f"X{item}", "0"), record.get(f"Y{item}", "0")))
            if len(points) >= 2:
                wires.append(points)
        elif kind == "29":
            junctions.append((_coord(record, "X"), _coord(record, "Y")))
        elif kind == "25":
            named.append(((_coord(record, "X"), _coord(record, "Y")), record.get("TEXT") or ""))
        elif kind == "17":
            named.append(((_coord(record, "X"), _coord(record, "Y")), record.get("TEXT") or ""))
        elif kind == "18":
            named.append(((_coord(record, "X"), _coord(record, "Y")), record.get("NAME") or record.get("TEXT") or ""))

    for index, record in enumerate(records):
        kind = record.get("RECORD", "")
        owner = _owner_record(records, record.get("OWNERINDEX", ""))
        owner_index = None
        if owner is not None:
            owner_index = records.index(owner)
        if kind == "34" and owner_index is not None:
            ref = record.get("TEXT") or ""
            component = components_by_index[owner_index]
            component.ref = ref
            if ref:
                existing = records_out.get(ref)
                if existing is None:
                    records_out[ref] = component
                else:
                    existing.pin_names.update(component.pin_names)
                    if component.value and not existing.value:
                        existing.value = component.value
        elif kind == "41" and owner_index is not None:
            component = components_by_index[owner_index]
            name = (record.get("NAME") or "").lstrip("=").upper()
            text = record.get("TEXT") or ""
            if name in {"VALUE", "COMMENT"} and text:
                component.value = text
            elif name == "TOLERANCE" and text:
                component.tolerance = text
            elif name in {"DESCRIPTION", "COMPONENTDESCRIPTION"} and text:
                component.description = text
            elif name == "FOOTPRINT" and text:
                component.footprint = text
        elif kind == "2":
            if owner_index is None:
                continue
            component = components_by_index[owner_index]
            number = record.get("DESIGNATOR") or ""
            name = record.get("NAME") or number
            if number:
                component.pin_names[number] = name
            length = int(float(record.get("PINLENGTH") or "0"))
            conglomerate = int(float(record.get("PINCONGLOMERATE") or "0"))
            dx, dy = _DIR.get(conglomerate & 3, (1, 0))
            hot = (_coord(record, "X") + dx * length, _coord(record, "Y") + dy * length)

    # Designators are applied after components are created; refresh pin refs.
    pins: list[tuple[str, str, tuple[int, int]]] = []
    for index, record in enumerate(records):
        if record.get("RECORD") != "2":
            continue
        owner = _owner_record(records, record.get("OWNERINDEX", ""))
        if owner is None:
            continue
        owner_index = records.index(owner)
        ref = components_by_index[owner_index].ref
        number = record.get("DESIGNATOR") or ""
        if not ref or not number:
            continue
        length = int(float(record.get("PINLENGTH") or "0"))
        conglomerate = int(float(record.get("PINCONGLOMERATE") or "0"))
        dx, dy = _DIR.get(conglomerate & 3, (1, 0))
        hot = (_coord(record, "X") + dx * length, _coord(record, "Y") + dy * length)
        pins.append((ref, number, hot))
        records_out.setdefault(ref, components_by_index[owner_index])

    pin_nets = connect_geometry(wires, junctions, named, pins)
    unique_warnings = tuple(dict.fromkeys(warnings))
    for warning in unique_warnings:
        _LOG.warning(warning)
    return records_out, pin_nets, unique_warnings


def _glob_one(folder: Path, patterns: tuple[str, ...]) -> list[Path]:
    found: list[Path] = []
    for pattern in patterns:
        found.extend(sorted(folder.glob(pattern)))
    # Deduplicate while preserving order. Windows globs are case-insensitive.
    unique: list[Path] = []
    seen: set[Path] = set()
    for item in found:
        resolved = item.resolve()
        if resolved not in seen:
            unique.append(item)
            seen.add(resolved)
    return unique


def find_altium_sources(path: Path) -> tuple[Path | None, list[Path], Path | None]:
    candidate = Path(path)
    netlist = None
    sheets: list[Path] = []
    project = None
    if candidate.is_file():
        suffix = candidate.suffix.lower()
        if suffix == ".net" and looks_like_protel_netlist(candidate):
            netlist = candidate
            sheets = _glob_one(candidate.parent, ("*.SchDoc", "*.schdoc", "*.SCHDOC"))
        elif suffix == ".schdoc":
            sheets = [candidate]
            siblings = [
                item
                for item in _glob_one(candidate.parent, ("*.NET", "*.net"))
                if looks_like_protel_netlist(item)
            ]
            netlist = siblings[0] if siblings else None
        elif suffix == ".prjpcb":
            project = candidate
            folder = candidate.parent
            sheets = _glob_one(folder, ("*.SchDoc", "*.schdoc", "*.SCHDOC"))
            nets = [item for item in _glob_one(folder, ("*.NET", "*.net")) if looks_like_protel_netlist(item)]
            netlist = nets[0] if nets else None
        else:
            raise FileNotFoundError(f"No Altium schematic or Protel netlist at {path}")
        return netlist, sheets, project
    if candidate.is_dir():
        nets = [item for item in _glob_one(candidate, ("*.NET", "*.net")) if looks_like_protel_netlist(item)]
        sheets = _glob_one(candidate, ("*.SchDoc", "*.schdoc", "*.SCHDOC"))
        projects = _glob_one(candidate, ("*.PrjPcb", "*.prjpcb", "*.PRJPCB"))
        if not nets and not sheets and not projects:
            raise FileNotFoundError(f"No Altium schematic or Protel netlist at {path}")
        return (nets[0] if nets else None), sheets, (projects[0] if projects else None)
    raise FileNotFoundError(f"No Altium schematic or Protel netlist at {path}")


def _merge_records(base: dict[str, ComponentRecord], extra: dict[str, ComponentRecord]) -> None:
    for ref, record in extra.items():
        current = base.get(ref)
        if current is None:
            base[ref] = record
            continue
        if record.value and not current.value:
            current.value = record.value
        if record.footprint and not current.footprint:
            current.footprint = record.footprint
        if record.description and not current.description:
            current.description = record.description
        if record.tolerance and not current.tolerance:
            current.tolerance = record.tolerance
        current.pin_names.update(record.pin_names)


class AltiumAdapter:
    name = "altium"

    def matches(self, path: Path) -> bool:
        try:
            netlist, sheets, project = find_altium_sources(path)
        except (FileNotFoundError, OSError, ValueError):
            return False
        return bool(netlist or sheets or project)

    def load(self, path: Path, bom: Path) -> BoardGraph:
        netlist, sheets, _project = find_altium_sources(path)
        warnings: list[str] = []
        records: dict[str, ComponentRecord] = {}
        pin_nets: dict[tuple[str, str], str] = {}
        source = "altium"
        if netlist is not None:
            records, pin_nets = parse_protel_netlist(_read_text(netlist))
            source = netlist.name
        sch_records: dict[str, ComponentRecord] = {}
        sch_nets: dict[tuple[str, str], str] = {}
        for sheet in sheets:
            parsed_records, parsed_nets, sheet_warnings = parse_schdoc(sheet)
            _merge_records(sch_records, parsed_records)
            sch_nets.update(parsed_nets)
            warnings.extend(sheet_warnings)
        if netlist is None:
            if not sheets:
                raise FileNotFoundError(f"No Altium schematic or Protel netlist at {path}")
            records, pin_nets = sch_records, sch_nets
            source = sheets[0].name
        else:
            _merge_records(records, sch_records)
            if sheets:
                source = f"{netlist.name}+{sheets[0].name}"
            missing_names = [
                ref
                for ref, record in records.items()
                if record.pin_names and any(pin not in record.pin_names for (item, pin) in pin_nets if item == ref)
            ]
            if sheets and missing_names:
                warnings.append(
                    "Some Altium pin names could not be enriched from the schematic. "
                    "The Protel netlist pin numbers were kept."
                )
        unique = tuple(dict.fromkeys(warnings))
        for warning in unique:
            _LOG.warning(warning)
        return assemble_graph(records, pin_nets, bom, source=source, warnings=unique, eda="altium")
