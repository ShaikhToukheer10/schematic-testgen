"""Parse EasyEDA Pro ``.epru`` project logs.

Each line is ``<header_json>||<body_json>|``. A ``DOCHEAD`` row starts a
document whose ``docType`` is one of FOOTPRINT, SYMBOL, DEVICE, BOARD, SCH,
SCH_PAGE, PCB, CONFIG, or BLOB. PCB ``PAD_NET`` rows are the authoritative
pin-to-net map when they are present.
"""

from __future__ import annotations

import json
import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from testgen.adapters.base import ComponentRecord, _as_point, connect_geometry

_DOC_TYPES = {
    "FOOTPRINT",
    "SYMBOL",
    "DEVICE",
    "BOARD",
    "SCH",
    "SCH_PAGE",
    "PCB",
    "CONFIG",
    "BLOB",
}
_PIN_NAME_KEYS = {"Pin Name", "NAME", "Name"}
_PIN_NUMBER_KEYS = {"Pin Number", "NUMBER", "Number"}
_SYMBOL_REF_KEYS = ("Symbol", "SymbolName", "Symbols")
_DEVICE_REF_KEYS = ("Device", "DeviceName", "Devices")
_SCHEMATIC_DOC_TYPES = {"SCH", "SCH_PAGE", "SYMBOL", "SIM_SCH", "SIMULATION"}


@dataclass
class _Doc:
    doc_type: str
    uuid: str
    records: list[tuple[dict, dict | None]] = field(default_factory=list)


@dataclass
class _SymbolPin:
    pin_id: str
    x: float
    y: float
    name: str = ""
    number: str = ""
    part_id: str = ""


@dataclass
class _SymbolDoc:
    uuid: str
    title: str = ""
    pins: list[_SymbolPin] = field(default_factory=list)
    parts: list[tuple[str, str]] = field(default_factory=list)


def looks_like_epru_text(text: str) -> bool:
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "||" not in line:
            return False
        header_text = line.split("||", 1)[0]
        try:
            header = json.loads(header_text)
        except json.JSONDecodeError:
            return False
        return isinstance(header, dict) and header.get("type") == "DOCHEAD"
    return False


def looks_like_epru_file(path: Path) -> bool:
    candidate = Path(path)
    if not candidate.is_file():
        return False
    if candidate.suffix.lower() == ".epru":
        return True
    try:
        sample = candidate.read_text(encoding="utf-8-sig")[:4000]
    except (OSError, UnicodeDecodeError):
        return False
    return looks_like_epru_text(sample)


def zip_contains_epru(path: Path) -> bool:
    if not zipfile.is_zipfile(path):
        return False
    try:
        with zipfile.ZipFile(path) as archive:
            return any(name.lower().endswith(".epru") for name in archive.namelist())
    except zipfile.BadZipFile:
        return False


def _parse_line(line: str) -> tuple[dict, dict | None] | None:
    text = line.strip()
    if not text:
        return None
    if text.endswith("|"):
        text = text[:-1]
    if "||" not in text:
        return None
    header_text, body_text = text.split("||", 1)
    try:
        header = json.loads(header_text)
    except json.JSONDecodeError:
        return None
    if not isinstance(header, dict):
        return None
    body: dict | None
    if not body_text.strip():
        body = None
    else:
        try:
            parsed = json.loads(body_text)
        except json.JSONDecodeError:
            return None
        body = parsed if isinstance(parsed, dict) else None
    return header, body


def parse_epru_documents(text: str) -> list[_Doc]:
    docs: list[_Doc] = []
    current: _Doc | None = None
    latest: dict[tuple[str, str], tuple[int, dict, dict | None]] = {}

    def flush() -> None:
        nonlocal current, latest
        if current is None:
            return
        kept = []
        for (_doc, _rid), (_ticket, header, body) in latest.items():
            if body is None:
                continue
            kept.append((header, body))
        current.records = kept
        docs.append(current)
        current = None
        latest = {}

    for raw in text.splitlines():
        parsed = _parse_line(raw)
        if parsed is None:
            continue
        header, body = parsed
        kind = str(header.get("type") or "")
        if kind == "DOCHEAD":
            flush()
            payload = body or {}
            doc_type = str(payload.get("docType") or "")
            current = _Doc(doc_type=doc_type, uuid=str(payload.get("uuid") or ""))
            latest = {}
            continue
        if current is None:
            continue
        record_id = str(header.get("id") or kind)
        ticket = int(header.get("ticket") or 0)
        key = (kind, record_id)
        previous = latest.get(key)
        if previous is None or ticket >= previous[0]:
            latest[key] = (ticket, header, body)
    flush()
    return docs


def _attr_map(records: list[tuple[dict, dict | None]]) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for header, body in records:
        if str(header.get("type") or "") != "ATTR" or not body:
            continue
        parent = str(body.get("parentId") or "")
        key = str(body.get("key") or "")
        if not parent or not key:
            continue
        found.setdefault(parent, {})[key] = str(body.get("value") or "")
    return found


def _component_attrs(body: dict) -> dict[str, str]:
    raw = body.get("attrs") or {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items() if value is not None}


def _record_id(header: dict) -> str:
    value = header.get("id")
    if isinstance(value, list):
        return json.dumps(value, separators=(",", ":"))
    return str(value or "")


def _parse_pad_id(header_id: object) -> list[str]:
    if isinstance(header_id, list):
        return [str(item) for item in header_id]
    text = str(header_id or "")
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    return [text] if text else []


def _resolve_pad_component(
    parts: list[str],
    body: dict,
    by_id: dict[str, str],
    by_ref: dict[str, str],
) -> tuple[str | None, str | None]:
    pad_num = str(body.get("padNum") or "") or None
    component_id = None
    for item in parts:
        if item in by_id:
            component_id = item
            break
        if item in by_ref:
            component_id = by_ref[item]
            break
    if component_id is None:
        body_id = str(body.get("componentId") or body.get("parentId") or "")
        if body_id in by_id:
            component_id = body_id
        elif body_id in by_ref:
            component_id = by_ref[body_id]
    if pad_num is None and len(parts) >= 3:
        pad_num = parts[2] or None
    if pad_num is None and len(parts) >= 2 and parts[0] != "PAD_NET":
        pad_num = parts[1] or None
    if not pad_num:
        pad_num = str(body.get("padId") or "") or None
    return component_id, pad_num


def _ci_get(meta: dict[str, str] | None, *keys: str) -> str:
    if not meta:
        return ""
    lowered = {str(key).strip().lower(): str(value) for key, value in meta.items() if value not in (None, "")}
    for key in keys:
        value = lowered.get(key.strip().lower())
        if value:
            return value
    return ""


def _as_ref_id(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if text[0] in "{[":
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(parsed, dict):
            return str(parsed.get("uuid") or parsed.get("UUID") or parsed.get("id") or "").strip()
        if isinstance(parsed, list) and parsed:
            first = parsed[0]
            if isinstance(first, dict):
                return str(first.get("uuid") or first.get("UUID") or first.get("id") or "").strip()
            return str(first).strip()
    return text


def _flatten_mapping(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    found: dict[str, str] = {}
    for key, value in raw.items():
        if value is None:
            continue
        if isinstance(value, dict):
            nested = _as_ref_id(json.dumps(value, separators=(",", ":")))
            if nested:
                found[str(key)] = nested
            continue
        found[str(key)] = str(value)
    return found


def _symbol_pins(doc: _Doc) -> list[_SymbolPin]:
    attrs = _attr_map(doc.records)
    pins: list[_SymbolPin] = []
    for header, body in doc.records:
        if str(header.get("type") or "") != "PIN" or not body:
            continue
        pin_id = _record_id(header)
        meta = attrs.get(pin_id, {})
        name = ""
        number = ""
        for key in _PIN_NAME_KEYS:
            if meta.get(key):
                name = meta[key]
                break
        if not name:
            name = _ci_get(meta, *_PIN_NAME_KEYS)
        for key in _PIN_NUMBER_KEYS:
            if meta.get(key):
                number = meta[key]
                break
        if not number:
            number = _ci_get(meta, *_PIN_NUMBER_KEYS)
        pins.append(
            _SymbolPin(
                pin_id=pin_id,
                x=float(body.get("x", body.get("positionX", 0.0)) or 0.0),
                y=float(body.get("y", body.get("positionY", 0.0)) or 0.0),
                name=name or number,
                number=number or name,
                part_id=str(body.get("partId") or ""),
            )
        )
    return pins


def _uses_y_up(docs: list[_Doc]) -> bool:
    """True when schematic-family records are tagged Y-up (eprj3 local files).

    Cloud / ``.epru`` exports omit ``yAxisDirection``; a missing field means
    Y-down screen coordinates. ``rotation`` itself is never flipped.
    """

    for doc in docs:
        if doc.doc_type not in _SCHEMATIC_DOC_TYPES:
            continue
        for _header, body in doc.records:
            if body and str(body.get("yAxisDirection") or "").lower() == "up":
                return True
    return False


def _transform_pin(
    pin_x: float,
    pin_y: float,
    origin_x: float,
    origin_y: float,
    rotation: float,
    mirror: bool,
    *,
    y_up: bool = False,
) -> tuple[int, int]:
    """Place a symbol pin onto the schematic page.

    EasyEDA Pro rotates counter-clockwise, then mirrors horizontally when
    ``isMirror`` is set, then translates. ``.epru`` / cloud coordinates are
    Y-down, so the stored CCW angle is applied as a clockwise mathematical
    rotation in Y-up algebra (equivalently: negate the angle). Local files
    tagged ``yAxisDirection: up`` keep the Y-up CCW formula.
    """

    angle = rotation if y_up else -rotation
    radians = math.radians(angle)
    cos_a = math.cos(radians)
    sin_a = math.sin(radians)
    rotated_x = pin_x * cos_a - pin_y * sin_a
    rotated_y = pin_x * sin_a + pin_y * cos_a
    if mirror:
        rotated_x = -rotated_x
    return _as_point(origin_x + rotated_x, origin_y + rotated_y)


def _wire_polylines(body: dict) -> list[list[tuple[int, int]]]:
    wires: list[list[tuple[int, int]]] = []
    dots = body.get("dots")
    if isinstance(dots, list):
        for segment in dots:
            if not isinstance(segment, list) or len(segment) < 4:
                continue
            points = []
            for index in range(0, len(segment) - 1, 2):
                points.append(_as_point(segment[index], segment[index + 1]))
            if len(points) >= 2:
                wires.append(points)
    if all(key in body for key in ("startX", "startY", "endX", "endY")):
        wires.append(
            [
                _as_point(body["startX"], body["startY"]),
                _as_point(body["endX"], body["endY"]),
            ]
        )
    return wires


def _device_index(docs: list[_Doc]) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for doc in docs:
        if doc.doc_type != "DEVICE":
            continue
        meta: dict[str, str] = {"uuid": doc.uuid}
        for header, body in doc.records:
            kind = str(header.get("type") or "")
            if kind == "META" and body:
                title = str(body.get("title") or body.get("name") or "")
                if title:
                    meta["Name"] = title
                meta.update({key: value for key, value in _flatten_mapping(body.get("attributes")).items() if key not in meta or not meta[key]})
                meta.update({key: value for key, value in _flatten_mapping(body.get("attrs")).items() if key not in meta or not meta[key]})
            if kind == "ATTR" and body:
                key = str(body.get("key") or "")
                if key:
                    meta[key] = str(body.get("value") or "")
        found[doc.uuid] = meta
        name = meta.get("Name") or _ci_get(meta, "Name", "Manufacturer Part") or ""
        if name:
            found[name] = meta
    return found


def _symbol_catalog(docs: list[_Doc]) -> dict[str, _SymbolDoc]:
    catalog: dict[str, _SymbolDoc] = {}
    for doc in docs:
        if doc.doc_type != "SYMBOL":
            continue
        title = ""
        parts: list[tuple[str, str]] = []
        for header, body in doc.records:
            kind = str(header.get("type") or "")
            if kind == "META" and body:
                title = str(body.get("title") or body.get("name") or title)
            if kind == "PART" and body is not None:
                parts.append((_record_id(header), str(body.get("title") or "")))
        catalog[doc.uuid] = _SymbolDoc(uuid=doc.uuid, title=title, pins=_symbol_pins(doc), parts=parts)
        if title and title not in catalog:
            catalog[title] = catalog[doc.uuid]
    return catalog


def _unique_symbol_for_part(catalog: dict[str, _SymbolDoc], part_id: str) -> str:
    token = (part_id or "").strip()
    if not token or token in {"-1", "0"}:
        return ""
    matches: list[str] = []
    seen: set[str] = set()
    for symbol in catalog.values():
        if symbol.uuid in seen:
            continue
        seen.add(symbol.uuid)
        if symbol.uuid == token or symbol.title == token:
            matches.append(symbol.uuid)
            continue
        for part_key, part_title in symbol.parts:
            if token in {part_key, part_title}:
                matches.append(symbol.uuid)
                break
    unique = list(dict.fromkeys(matches))
    return unique[0] if len(unique) == 1 else ""


def _lookup_device(devices: dict[str, dict[str, str]], ref: str) -> dict[str, str] | None:
    key = _as_ref_id(ref)
    if not key:
        return None
    if key in devices:
        return devices[key]
    lowered = key.lower()
    for name, meta in devices.items():
        if name.lower() == lowered or str(meta.get("uuid") or "").lower() == lowered:
            return meta
    return None


def _catalog_uuid(catalog: dict[str, _SymbolDoc], candidate: str) -> str:
    if not candidate:
        return ""
    if candidate in catalog:
        return catalog[candidate].uuid
    lowered = candidate.lower()
    seen: set[str] = set()
    for symbol in catalog.values():
        if symbol.uuid in seen:
            continue
        seen.add(symbol.uuid)
        if symbol.uuid.lower() == lowered or symbol.title.lower() == lowered:
            return symbol.uuid
    return ""


def _resolve_symbol_id(
    meta: dict[str, str],
    body: dict,
    devices: dict[str, dict[str, str]],
    catalog: dict[str, _SymbolDoc],
) -> str:
    body_attrs = _component_attrs(body)
    candidates = [
        _as_ref_id(_ci_get(meta, *_SYMBOL_REF_KEYS)),
        _as_ref_id(_ci_get(body_attrs, *_SYMBOL_REF_KEYS)),
    ]
    device = _lookup_device(
        devices,
        _ci_get(meta, *_DEVICE_REF_KEYS) or _ci_get(body_attrs, *_DEVICE_REF_KEYS),
    )
    if device:
        candidates.append(_as_ref_id(_ci_get(device, *_SYMBOL_REF_KEYS)))
    for candidate in candidates:
        matched = _catalog_uuid(catalog, candidate)
        if matched:
            return matched
    part_id = str(body.get("partId") or _ci_get(meta, "partId", "Part", "Part ID") or "")
    matched = _unique_symbol_for_part(catalog, part_id)
    if matched:
        return matched
    # A dangling uuid is still returned so the caller can warn that pins
    # were not placed, rather than silently inventing another symbol.
    return next((candidate for candidate in candidates if candidate), "")


def _pins_for_part(symbol: _SymbolDoc | None, part_id: str) -> list[_SymbolPin]:
    if symbol is None:
        return []
    token = (part_id or "").strip()
    if token and any(pin.part_id for pin in symbol.pins):
        selected = [pin for pin in symbol.pins if pin.part_id == token]
        if selected:
            return selected
    return list(symbol.pins)


def _merge_record(records: dict[str, ComponentRecord], record: ComponentRecord) -> None:
    current = records.get(record.ref)
    if current is None:
        records[record.ref] = record
        return
    if record.value and not current.value:
        current.value = record.value
    if record.footprint and not current.footprint:
        current.footprint = record.footprint
    if record.description and not current.description:
        current.description = record.description
    current.pin_names.update(record.pin_names)


def _value_from(meta: dict[str, str], device: dict[str, str] | None) -> str:
    for key in ("Value", "Name", "Comment"):
        if meta.get(key):
            return meta[key]
        found = _ci_get(meta, key)
        if found:
            return found
    if device:
        for key in ("Value", "Name", "Manufacturer Part"):
            if device.get(key):
                return device[key]
            found = _ci_get(device, key)
            if found:
                return found
    return ""


def _parse_pcb(
    docs: list[_Doc],
    devices: dict[str, dict[str, str]],
    catalog: dict[str, _SymbolDoc],
) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str]]:
    records: dict[str, ComponentRecord] = {}
    pin_nets: dict[tuple[str, str], str] = {}
    for doc in docs:
        if doc.doc_type != "PCB":
            continue
        attrs = _attr_map(doc.records)
        by_id: dict[str, str] = {}
        by_ref: dict[str, str] = {}
        pending: dict[str, ComponentRecord] = {}
        for header, body in doc.records:
            if str(header.get("type") or "") != "COMPONENT" or not body:
                continue
            component_id = _record_id(header)
            meta = {**_component_attrs(body), **attrs.get(component_id, {})}
            ref = _ci_get(meta, "Designator") or meta.get("Designator") or ""
            if not ref:
                continue
            device = _lookup_device(devices, _ci_get(meta, *_DEVICE_REF_KEYS))
            symbol_id = _resolve_symbol_id(meta, body, devices, catalog)
            symbol = catalog.get(symbol_id)
            pin_names = {
                pin.number: pin.name or pin.number
                for pin in _pins_for_part(symbol, str(body.get("partId") or ""))
                if pin.number
            }
            record = ComponentRecord(
                ref=ref,
                value=_value_from(meta, device),
                footprint=_ci_get(meta, "Footprint") or (_ci_get(device, "Footprint") if device else "") or "",
                description=_ci_get(meta, "Name") or "",
                pin_names=pin_names,
            )
            pending[component_id] = record
            by_id[component_id] = component_id
            by_ref[ref] = component_id
            _merge_record(records, record)
        id_to_ref = {component_id: record.ref for component_id, record in pending.items()}
        for header, body in doc.records:
            if str(header.get("type") or "") != "PAD_NET" or not body:
                continue
            net = str(body.get("padNet") or "")
            if not net:
                continue
            parts = _parse_pad_id(header.get("id"))
            component_id, pad_num = _resolve_pad_component(parts, body, by_id, by_ref)
            if not component_id or not pad_num:
                continue
            ref = id_to_ref.get(component_id) or id_to_ref.get(by_ref.get(component_id, ""), "")
            if not ref:
                continue
            pin_nets[(ref, str(pad_num))] = net
    return records, pin_nets


def _parse_schematic(
    docs: list[_Doc],
    devices: dict[str, dict[str, str]],
    catalog: dict[str, _SymbolDoc],
    *,
    y_up: bool,
) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str], list[str]]:
    records: dict[str, ComponentRecord] = {}
    pin_nets: dict[tuple[str, str], str] = {}
    warnings: list[str] = []
    for doc in docs:
        if doc.doc_type != "SCH_PAGE":
            continue
        attrs = _attr_map(doc.records)
        wires: list[list[tuple[int, int]]] = []
        named: list[tuple[tuple[int, int], str]] = []
        pins: list[tuple[str, str, tuple[int, int]]] = []
        wire_ids: dict[str, list[tuple[int, int]]] = {}
        for header, body in doc.records:
            kind = str(header.get("type") or "")
            if not body:
                continue
            if kind in {"WIRE", "LINE"}:
                polylines = _wire_polylines(body)
                wires.extend(polylines)
                wire_ids[_record_id(header)] = [point for line in polylines for point in line]
                group = str(body.get("lineGroup") or "")
                if group:
                    wire_ids.setdefault(group, []).extend(point for line in polylines for point in line)
            elif kind == "COMPONENT":
                component_id = _record_id(header)
                meta = {**_component_attrs(body), **attrs.get(component_id, {})}
                ref = _ci_get(meta, "Designator")
                device = _lookup_device(devices, _ci_get(meta, *_DEVICE_REF_KEYS))
                symbol_id = _resolve_symbol_id(meta, body, devices, catalog)
                symbol = catalog.get(symbol_id)
                origin_x = float(body.get("positionX", body.get("x", 0.0)) or 0.0)
                origin_y = float(body.get("positionY", body.get("y", 0.0)) or 0.0)
                rotation = float(body.get("rotation", body.get("angle", 0.0)) or 0.0)
                mirror = bool(body.get("isMirror") or body.get("mirror"))
                part_id = str(body.get("partId") or "")
                pin_names: dict[str, str] = {}
                symbol_pins = _pins_for_part(symbol, part_id)
                if ref and not ref.startswith("#") and not symbol_pins:
                    warnings.append(
                        f"Schematic part {ref} has no resolved symbol, so its pins were not placed."
                    )
                for pin in symbol_pins:
                    number = pin.number or pin.name
                    if not number:
                        continue
                    pin_names[number] = pin.name or number
                    if ref and not ref.startswith("#"):
                        point = _transform_pin(
                            pin.x,
                            pin.y,
                            origin_x,
                            origin_y,
                            rotation,
                            mirror,
                            y_up=y_up,
                        )
                        pins.append((ref, number, point))
                if ref and not ref.startswith("#"):
                    _merge_record(
                        records,
                        ComponentRecord(
                            ref=ref,
                            value=_value_from(meta, device),
                            footprint=_ci_get(meta, "Footprint")
                            or (_ci_get(device, "Footprint") if device else "")
                            or "",
                            description=_ci_get(meta, "Name") or "",
                            pin_names=pin_names,
                        ),
                    )
        for header, body in doc.records:
            if str(header.get("type") or "") != "ATTR" or not body:
                continue
            if str(body.get("key") or "") not in {"NET", "Global Net Name", "Name"}:
                continue
            net = str(body.get("value") or "")
            parent = str(body.get("parentId") or "")
            points = wire_ids.get(parent) or []
            if net and points:
                named.append((points[0], net))
            elif net and body.get("positionX") is not None and body.get("positionY") is not None:
                named.append((_as_point(body["positionX"], body["positionY"]), net))
            elif net and body.get("x") is not None and body.get("y") is not None:
                named.append((_as_point(body["x"], body["y"]), net))
        if pins:
            try:
                pin_nets.update(connect_geometry(wires, [], named, pins))
            except ValueError:
                pin_nets.update(connect_geometry(wires, [], [], pins))
    return records, pin_nets, warnings


def _pin_label(key: tuple[str, str]) -> str:
    return f"{key[0]} pin {key[1]}"


def _groups(
    pin_nets: dict[tuple[str, str], str],
    keys: set[tuple[str, str]],
) -> dict[tuple[str, str], frozenset[tuple[str, str]]]:
    by_net: dict[str, set[tuple[str, str]]] = {}
    for key in keys:
        by_net.setdefault(pin_nets[key], set()).add(key)
    grouped: dict[tuple[str, str], frozenset[tuple[str, str]]] = {}
    for members in by_net.values():
        frozen = frozenset(members)
        for key in members:
            grouped[key] = frozen
    return grouped


def _disagreement_warnings(
    pcb_nets: dict[tuple[str, str], str],
    sch_nets: dict[tuple[str, str], str],
) -> list[str]:
    """Compare pin grouping, not net names.

    Auto-generated names such as ``N$7`` and ``$1N509`` can label the same
    island. Connectivity is the set of comparable pins that share a net.
    """

    warnings: list[str] = []
    pcb_keys = set(pcb_nets)
    sch_keys = set(sch_nets)
    common = pcb_keys & sch_keys
    pcb_only = sorted(pcb_keys - sch_keys)
    sch_only = sorted(sch_keys - pcb_keys)
    if common:
        pcb_groups = _groups(pcb_nets, common)
        sch_groups = _groups(sch_nets, common)
        mismatched = [key for key in sorted(common) if pcb_groups[key] != sch_groups[key]]
        parent = {key: key for key in mismatched}

        def find(key: tuple[str, str]) -> tuple[str, str]:
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        def union(left: tuple[str, str], right: tuple[str, str]) -> None:
            root_left, root_right = find(left), find(right)
            if root_left != root_right:
                parent[root_right] = root_left

        mismatched_set = set(mismatched)
        for key in mismatched:
            for other in pcb_groups[key] | sch_groups[key]:
                if other in mismatched_set:
                    union(key, other)
        clusters: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for key in mismatched:
            clusters.setdefault(find(key), []).append(key)
        for cluster in clusters.values():
            labels = ", ".join(_pin_label(key) for key in sorted(cluster))
            warnings.append(
                f"Schematic and PCB connectivity disagree on {labels}. "
                "PCB PAD_NET connectivity was used."
            )
    missing_bits = []
    if pcb_only:
        missing_bits.append("missing on the schematic: " + ", ".join(_pin_label(key) for key in pcb_only))
    if sch_only:
        missing_bits.append("missing on the PCB: " + ", ".join(_pin_label(key) for key in sch_only))
    if missing_bits:
        warnings.append(
            "Could not compare schematic and PCB connectivity for pins "
            + "; ".join(missing_bits)
            + "."
        )
    return warnings


def parse_epru_text(text: str) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str], tuple[str, ...]]:
    docs = parse_epru_documents(text)
    if not docs:
        raise ValueError("EasyEDA Pro .epru has no documents")
    unknown = [doc.doc_type for doc in docs if doc.doc_type and doc.doc_type not in _DOC_TYPES]
    devices = _device_index(docs)
    catalog = _symbol_catalog(docs)
    y_up = _uses_y_up(docs)
    pcb_records, pcb_nets = _parse_pcb(docs, devices, catalog)
    sch_records, sch_nets, sch_warnings = _parse_schematic(docs, devices, catalog, y_up=y_up)
    records: dict[str, ComponentRecord] = {}
    for source in (sch_records, pcb_records):
        for record in source.values():
            _merge_record(records, record)
    warnings: list[str] = list(sch_warnings)
    if pcb_nets:
        pin_nets = dict(pcb_nets)
        if sch_nets or sch_records:
            warnings.extend(_disagreement_warnings(pcb_nets, sch_nets))
            for key, net in sch_nets.items():
                pin_nets.setdefault(key, net)
    else:
        pin_nets = dict(sch_nets)
    if not records and not pin_nets:
        detail = f" Unrecognized docType values: {', '.join(sorted(set(unknown)))}." if unknown else ""
        raise ValueError("EasyEDA Pro .epru has no PCB or schematic connectivity." + detail)
    return records, pin_nets, tuple(dict.fromkeys(warnings))


def read_epru_source(path: Path) -> tuple[str, str]:
    candidate = Path(path)
    if zipfile.is_zipfile(candidate):
        with zipfile.ZipFile(candidate) as archive:
            names = archive.namelist()
            epru_names = [name for name in names if name.lower().endswith(".epru")]
            if not epru_names:
                raise ValueError(f"{candidate} has no .epru document")
            text = archive.read(epru_names[0]).decode("utf-8-sig")
            label = f"{candidate.name}:{Path(epru_names[0]).name}"
            return text, label
    return candidate.read_text(encoding="utf-8-sig"), candidate.name


def parse_epru_path(path: Path) -> tuple[dict[str, ComponentRecord], dict[tuple[str, str], str], str, tuple[str, ...]]:
    text, label = read_epru_source(path)
    records, pin_nets, warnings = parse_epru_text(text)
    return records, pin_nets, label, warnings
