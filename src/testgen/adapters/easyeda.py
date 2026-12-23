"""EasyEDA Standard JSON, EasyEDA Pro .epro/.epru archives, and JSON netlists."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from testgen.adapters.base import ComponentRecord, _as_point, assemble_graph, connect_geometry
from testgen.adapters.epru import looks_like_epru_file, parse_epru_path, zip_contains_epru
from testgen.parse.schematic import BoardGraph


def _load_json(path: Path) -> object:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _cpara(text: str) -> dict[str, str]:
    parts = text.split("`")
    found: dict[str, str] = {}
    for index in range(0, len(parts) - 1, 2):
        key = parts[index].strip().lower()
        if key:
            found[key] = parts[index + 1]
    return found


def _text_value(shape: str) -> str:
    fields = shape.split("~")
    if len(fields) > 12:
        return fields[12]
    return ""


def _pin_from_shape(shape: str) -> tuple[str, str, tuple[int, int]] | None:
    if not shape.startswith("P~"):
        return None
    segments = shape.split("^^")
    config = segments[0].split("~")
    if len(config) < 6:
        return None
    number = config[3]
    if len(segments) > 1 and "~" in segments[1]:
        dot = segments[1].split("~")
        point = _as_point(dot[0], dot[1])
    else:
        point = _as_point(config[4], config[5])
    name = number
    if len(segments) > 3:
        name_fields = segments[3].split("~")
        if len(name_fields) > 4 and name_fields[4]:
            name = name_fields[4]
    return number, name, point


def _wire_points(shape: str) -> list[tuple[int, int]]:
    fields = shape.split("~")
    if len(fields) < 2:
        return []
    tokens = fields[1].split()
    points = []
    for index in range(0, len(tokens) - 1, 2):
        points.append(_as_point(tokens[index], tokens[index + 1]))
    return points


def _flag_name_and_point(shape: str) -> tuple[tuple[int, int], str] | None:
    segments = shape.split("^^")
    config = segments[0].split("~")
    if len(config) < 4:
        return None
    point = _as_point(config[2], config[3])
    if len(segments) > 1 and "~" in segments[1]:
        dot = segments[1].split("~")
        if len(dot) >= 2:
            point = _as_point(dot[0], dot[1])
    name = ""
    if len(segments) > 2:
        mark = segments[2].split("~")
        # A net name may itself contain '~', as in the KiCad overbar form ~{RESET}.
        name = mark[0] if mark[0] else ("~" + mark[1] if len(mark) > 1 else "")
    if not name and len(config) > 1:
        kind = config[1].lower()
        if "gnd" in kind:
            name = "GND"
        elif "vcc" in kind:
            name = "VCC"
    if not name:
        return None
    return point, name


def _sheet_shapes(document: object) -> list[str]:
    if not isinstance(document, dict):
        return []
    if isinstance(document.get("shape"), list):
        return [str(item) for item in document["shape"]]
    data = document.get("dataStr")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            data = None
    if isinstance(data, dict):
        return _sheet_shapes(data)
    return []


def _iter_sheets(document: object) -> list[object]:
    if isinstance(document, dict) and isinstance(document.get("schematics"), list):
        return list(document["schematics"])
    return [document]


def parse_standard_document(document: object) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str]]:
    records: dict[str, ComponentRecord] = {}
    pin_nets: dict[tuple[str, str], str] = {}
    for sheet in _iter_sheets(document):
        shapes = _sheet_shapes(sheet)
        wires: list[list[tuple[int, int]]] = []
        junctions: list[tuple[int, int]] = []
        named: list[tuple[tuple[int, int], str]] = []
        pins: list[tuple[str, str, tuple[int, int]]] = []
        for shape in shapes:
            if shape.startswith("LIB~"):
                head, *children = shape.split("#@$")
                fields = head.split("~")
                params = _cpara(fields[3] if len(fields) > 3 else "")
                ref = params.get("designator") or params.get("ref") or ""
                value = params.get("value") or params.get("name") or ""
                footprint = params.get("package") or params.get("footprint") or ""
                pin_names: dict[str, str] = {}
                for child in children:
                    if child.startswith("T~P~"):
                        ref = _text_value(child) or ref
                    elif child.startswith("T~N~"):
                        value = _text_value(child) or value
                    parsed = _pin_from_shape(child)
                    if parsed is None:
                        continue
                    number, name, point = parsed
                    pin_names[number] = name
                    if ref:
                        pins.append((ref, number, point))
                if ref and not ref.startswith("#"):
                    current = records.get(ref, ComponentRecord(ref=ref))
                    current.value = value or current.value
                    current.footprint = footprint or current.footprint
                    current.description = params.get("description") or current.description
                    current.tolerance = params.get("tolerance") or current.tolerance
                    current.pin_names.update(pin_names)
                    records[ref] = current
            elif shape.startswith("W~"):
                wires.append(_wire_points(shape))
            elif shape.startswith("J~"):
                fields = shape.split("~")
                if len(fields) >= 3:
                    junctions.append(_as_point(fields[1], fields[2]))
            elif shape.startswith("N~"):
                fields = shape.split("~")
                if len(fields) >= 6:
                    gid_index = next(
                        (index for index, field in enumerate(fields) if field.startswith("gge")),
                        6,
                    )
                    net_name = "~".join(fields[5:gid_index])
                    named.append((_as_point(fields[1], fields[2]), net_name))
            elif shape.startswith("F~"):
                flagged = _flag_name_and_point(shape)
                if flagged is not None:
                    named.append(flagged)
        pin_nets.update(connect_geometry(wires, junctions, named, pins))
    return records, pin_nets


def parse_pro_netlist(document: object) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str]]:
    if not isinstance(document, dict) or not isinstance(document.get("components"), dict):
        raise ValueError("EasyEDA Pro netlist has no components object")
    records: dict[str, ComponentRecord] = {}
    pin_nets: dict[tuple[str, str], str] = {}
    for component in document["components"].values():
        if not isinstance(component, dict):
            continue
        props = component.get("props") or {}
        ref = str(props.get("Designator") or props.get("designator") or "")
        if not ref:
            continue
        record = ComponentRecord(
            ref=ref,
            value=str(props.get("Value") or props.get("Name") or ""),
            footprint=str(props.get("FootprintName") or props.get("Footprint") or ""),
            description=str(props.get("Description") or ""),
            tolerance=str(props["Tolerance"]) if props.get("Tolerance") else None,
        )
        pins = component.get("pinInfoMap") or {}
        for key, pin in pins.items():
            if not isinstance(pin, dict):
                continue
            number = str(pin.get("number") or key)
            record.pin_names[number] = str(pin.get("name") or number)
            net = str(pin.get("net") or "")
            if net:
                pin_nets[(ref, number)] = net
        records[ref] = record
    return records, pin_nets


def _looks_like_pro_netlist(document: object) -> bool:
    if not isinstance(document, dict):
        return False
    components = document.get("components")
    if not isinstance(components, dict) or not components:
        return False
    sample = next(iter(components.values()))
    return isinstance(sample, dict) and "pinInfoMap" in sample


def _looks_like_standard(document: object) -> bool:
    if not isinstance(document, dict):
        return False
    if "shape" in document or "schematics" in document:
        return True
    head = document.get("head")
    if isinstance(head, dict) and str(head.get("docType", "")) in {"1", "5"}:
        return True
    return str(document.get("docType", "")) in {"1", "5"}


def _parse_esch(text: str) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str]]:
    """Best-effort EasyEDA Pro sheet parse when no netlist is in the archive."""

    records: dict[str, ComponentRecord] = {}
    attrs: dict[str, dict[str, str]] = {}
    wires: list[list[tuple[int, int]]] = []
    named: list[tuple[tuple[int, int], str]] = []
    pins: list[tuple[str, str, tuple[int, int]]] = []
    components: dict[str, tuple[str, float, float]] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, list) or not row:
            continue
        kind = row[0]
        if kind == "COMPONENT" and len(row) >= 5:
            components[str(row[1])] = (str(row[1]), float(row[3]), float(row[4]))
        elif kind == "ATTR" and len(row) >= 5:
            parent = str(row[2] or "")
            attrs.setdefault(parent, {})[str(row[3])] = str(row[4])
            if str(row[3]) in {"NET", "Global Net Name", "Name"} and parent:
                pass
        elif kind == "WIRE" and len(row) >= 3 and isinstance(row[2], list):
            for segment in row[2]:
                if isinstance(segment, list) and len(segment) >= 4:
                    points = []
                    for index in range(0, len(segment) - 1, 2):
                        points.append(_as_point(segment[index], segment[index + 1]))
                    wires.append(points)
    for component_id, (_cid, _x, _y) in components.items():
        meta = attrs.get(component_id, {})
        ref = meta.get("Designator") or ""
        if not ref:
            continue
        records[ref] = ComponentRecord(
            ref=ref,
            value=meta.get("Value") or meta.get("Name") or "",
            footprint=meta.get("Footprint") or "",
            description=meta.get("Description") or "",
        )
    # Pin geometry lives in symbol documents. Without a netlist, connectivity
    # can still be recovered when the archive also stored pin attributes.
    for parent, meta in attrs.items():
        net = meta.get("NET") or meta.get("Global Net Name")
        if net and "x" in meta and "y" in meta:
            named.append((_as_point(meta["x"], meta["y"]), net))
    pin_nets = connect_geometry(wires, [], named, pins) if pins else {}
    return records, pin_nets


def _parse_epro(path: Path) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str], str]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        json_docs: list[tuple[str, object]] = []
        esch_texts: list[str] = []
        for name in names:
            lower = name.lower()
            if lower.endswith((".json", ".enet")):
                try:
                    payload = json.loads(archive.read(name).decode("utf-8-sig"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                json_docs.append((name, payload))
            elif lower.endswith(".esch") or "/sheet/" in lower.replace("\\", "/"):
                try:
                    esch_texts.append(archive.read(name).decode("utf-8-sig"))
                except UnicodeDecodeError:
                    continue
        for name, payload in json_docs:
            if _looks_like_pro_netlist(payload):
                records, pin_nets = parse_pro_netlist(payload)
                return records, pin_nets, f"{path.name}:{name}"
        merged_records: dict[str, ComponentRecord] = {}
        merged_nets: dict[tuple[str, str], str] = {}
        found_standard = False
        for name, payload in json_docs:
            if _looks_like_standard(payload):
                records, pin_nets = parse_standard_document(payload)
                merged_records.update(records)
                merged_nets.update(pin_nets)
                found_standard = True
        if found_standard:
            return merged_records, merged_nets, path.name
        for text in esch_texts:
            stripped = text.lstrip()
            if stripped.startswith("{"):
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    payload = None
                if _looks_like_standard(payload):
                    records, pin_nets = parse_standard_document(payload)
                    merged_records.update(records)
                    merged_nets.update(pin_nets)
                    found_standard = True
                    continue
            records, pin_nets = _parse_esch(text)
            merged_records.update(records)
            merged_nets.update(pin_nets)
        if merged_records or merged_nets:
            return merged_records, merged_nets, path.name
    raise ValueError(f"No EasyEDA schematic or netlist inside {path}")


def find_easyeda_source(path: Path) -> Path:
    candidate = Path(path)
    if candidate.is_file():
        return candidate
    if candidate.is_dir():
        for pattern in ("*.epru", "*.epro2", "*.epro", "*.zip", "*.json", "*.enet"):
            matches = sorted(candidate.glob(pattern))
            for match in matches:
                suffix = match.suffix.lower()
                if suffix == ".json":
                    try:
                        payload = _load_json(match)
                    except (OSError, json.JSONDecodeError):
                        continue
                    if _looks_like_standard(payload) or _looks_like_pro_netlist(payload):
                        return match
                elif suffix == ".zip":
                    if zip_contains_epru(match):
                        return match
                else:
                    return match
    raise FileNotFoundError(f"No EasyEDA schematic, archive, or netlist at {path}")


class EasyEDAAdapter:
    name = "easyeda"

    def matches(self, path: Path) -> bool:
        try:
            find_easyeda_source(path)
        except (FileNotFoundError, OSError, ValueError):
            return False
        return True

    def load(self, path: Path, bom: Path) -> BoardGraph:
        source = find_easyeda_source(path)
        suffix = source.suffix.lower()
        warnings: tuple[str, ...] = ()
        if suffix == ".epru" or looks_like_epru_file(source) or zip_contains_epru(source):
            records, pin_nets, label, warnings = parse_epru_path(source)
        elif suffix in {".epro", ".epro2"} or zipfile.is_zipfile(source):
            records, pin_nets, label = _parse_epro(source)
        else:
            payload = _load_json(source)
            if _looks_like_pro_netlist(payload):
                records, pin_nets = parse_pro_netlist(payload)
            elif _looks_like_standard(payload):
                records, pin_nets = parse_standard_document(payload)
            else:
                raise ValueError(f"{source} is not an EasyEDA schematic or netlist")
            label = source.name
        return assemble_graph(
            records,
            pin_nets,
            bom,
            source=label,
            warnings=warnings,
            eda="easyeda",
        )
