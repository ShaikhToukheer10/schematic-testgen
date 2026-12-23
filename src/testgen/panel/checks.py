"""Parts checks, wiring checks, and reviewer findings from parsed tables."""

from __future__ import annotations

import re
from collections import defaultdict

from testgen.panel.config import PanelConfig
from testgen.panel.designators import expand_designators, looks_like_terminal_strip
from testgen.panel.models import (
    ConnectionRow,
    Destination,
    EquipmentRow,
    Finding,
    NameplateRow,
    PartsCheck,
    ProbePoint,
    WiringCheck,
)
from testgen.panel.textutil import CONFIRM, collapse, is_blank_marker

NOTES = [
    "All power off before any continuity check.",
    "A parallel path through a coil, lamp, or other load can make a continuity check pass.",
    "Wires that run directly between devices do not appear in the terminal connection tables and are not covered by this pack.",
    "This pack does not assume a supply voltage.",
    "Findings are items to check, not proven faults.",
]


def expected_text(value: str) -> str:
    if is_blank_marker(value):
        return CONFIRM
    return collapse(value)


def quantity_status(raw: str) -> tuple[str, str | None]:
    text = collapse(raw)
    if text == "":
        return "", "blank"
    if set(text) <= {",", " "}:
        return text, "malformed"
    if re.fullmatch(r"\d+", text):
        return text, None
    return text, "malformed"


def infer_panel_ref(
    config: PanelConfig,
    equipment: list[EquipmentRow],
    connections: list[ConnectionRow],
) -> str:
    if config.panel_ref:
        return config.panel_ref
    refs = [row.strip_panel for row in connections if row.strip_panel]
    if refs:
        return max(set(refs), key=refs.count)
    return ""


def continuity_limit_text(config: PanelConfig) -> str:
    if config.continuity_limit_ohm is None:
        return "Record reading; limit to be confirmed"
    value = config.continuity_limit_ohm
    rendered = f"{value:g}"
    return f"Pass if the reading is at most {rendered} ohm"


def build_parts_checks(
    equipment: list[EquipmentRow],
    nameplates: list[NameplateRow],
    connections: list[ConnectionRow],
) -> list[PartsCheck]:
    mounting_by_ref = _nameplate_mounting(nameplates)
    strip_counts = _terminal_counts(connections)
    checks: list[PartsCheck] = []
    sequence = 1
    for row in equipment:
        expansion = expand_designators(row.fun_ref)
        qty_text, qty_problem = quantity_status(row.quantity)
        flags: list[str] = []
        if expansion.flag:
            flags.append(expansion.flag)
        if qty_problem:
            flags.append(f"quantity is {qty_problem}")
        designators = list(expansion.designators)
        assembly = (
            qty_problem is None
            and qty_text == "1"
            and not expansion.flag
            and len(designators) == 2
            and "&" in row.fun_ref
        )
        if (
            qty_problem is None
            and qty_text.isdigit()
            and not expansion.flag
            and int(qty_text) != len(designators)
            and not assembly
        ):
            flags.append(
                f"quantity {qty_text} disagrees with {len(designators)} designator(s)"
            )
        if assembly:
            flags.append("quantity 1 with two designators may be one assembly")
        grouped_keep = bool(expansion.flag)
        targets = (
            [(row.fun_ref, True)]
            if grouped_keep
            else [(item.ref, False) for item in designators]
        )
        for designator, grouped in targets:
            mounting = expected_text(row.mounting)
            plate = mounting_by_ref.get(designator)
            if plate and not is_blank_marker(row.mounting) and collapse(plate) != collapse(row.mounting):
                flags_for_item = flags + [
                    f"mounting conflict: equipment list {row.mounting!r}, name plate list {plate!r}"
                ]
                mounting = CONFIRM
            elif plate and is_blank_marker(row.mounting):
                flags_for_item = list(flags)
                mounting = collapse(plate)
            else:
                flags_for_item = list(flags)
            quantity_note = None
            quantity_out = CONFIRM if qty_problem else qty_text
            if (
                (looks_like_terminal_strip(designator, row.description) or designator in strip_counts)
                and qty_problem in {"blank", "malformed"}
                and designator in strip_counts
            ):
                quantity_note = (
                    f"Counted {strip_counts[designator]} terminals from the connection table "
                    "on the drawing. This is not the specified quantity."
                )
            type_text = expected_text(row.type)
            checks.append(
                PartsCheck(
                    id=f"part_{sequence}",
                    sequence=sequence,
                    designator=designator,
                    grouped=grouped or expansion.grouped and grouped_keep,
                    source_fun_ref=row.fun_ref,
                    page=row.page,
                    row_index=row.row_index,
                    description=expected_text(row.description),
                    specification=expected_text(row.specification),
                    maker=expected_text(row.maker),
                    type=type_text,
                    mounting=mounting,
                    quantity=quantity_out,
                    quantity_note=quantity_note,
                    flags=flags_for_item,
                )
            )
            sequence += 1
    return checks


def build_wiring_checks(
    connections: list[ConnectionRow],
    panel_ref: str,
    config: PanelConfig,
) -> tuple[list[WiringCheck], list[WiringCheck]]:
    limit = continuity_limit_text(config)
    wires = _collect_wires(connections, panel_ref)
    links = _collect_links(connections, panel_ref)
    local: list[WiringCheck] = []
    other: list[WiringCheck] = []
    sequence = 1
    for item in wires + links:
        check = WiringCheck(
            id=f"{'wire' if item['kind'] == 'wire' else 'link'}_{sequence}",
            sequence=sequence,
            kind=item["kind"],
            probe_a=item["probe_a"],
            probe_b=item["probe_b"],
            pages=item["pages"],
            cross_refs=item["cross_refs"],
            instruction=item["instruction"],
            limit_text=limit,
            other_panel=item["other_panel"],
        )
        sequence += 1
        if item["other_panel"]:
            other.append(check)
        else:
            local.append(check)
    return local, other


def build_findings(
    coverage_pages: list,
    equipment: list[EquipmentRow],
    nameplates: list[NameplateRow],
    connections: list[ConnectionRow],
    panel_ref: str,
) -> list[Finding]:
    findings: list[Finding] = []
    seq = 1

    def add(pages: list[int], text: str) -> None:
        nonlocal seq
        findings.append(Finding(id=f"finding_{seq}", pages=pages, text=text))
        seq += 1

    for page in coverage_pages:
        if page.kind == "no_readable_text":
            add(
                [page.page],
                f"Check page {page.page}: the sheet has no readable text layer and needs OCR or manual reading.",
            )

    known_refs: set[str] = set()
    strip_refs: set[str] = set()
    for row in equipment:
        expansion = expand_designators(row.fun_ref)
        qty_text, qty_problem = quantity_status(row.quantity)
        if qty_problem:
            add(
                [row.page],
                f"Check page {row.page}: quantity for {row.fun_ref} is blank or malformed ({row.quantity!r}).",
            )
        if is_blank_marker(row.type):
            add(
                [row.page],
                f"Check page {row.page}: type for {row.fun_ref} is blank or malformed ({row.type!r}).",
            )
        if expansion.flag:
            add(
                [row.page],
                f"Check page {row.page}: grouped reference {row.fun_ref!r} was kept together ({expansion.flag}).",
            )
        elif (
            qty_problem is None
            and qty_text.isdigit()
            and int(qty_text) != len(expansion.designators)
            and not (qty_text == "1" and len(expansion.designators) == 2 and "&" in row.fun_ref)
        ):
            add(
                [row.page],
                f"Check page {row.page}: quantity {qty_text} for {row.fun_ref} does not match "
                f"{len(expansion.designators)} designator(s).",
            )
        elif qty_text == "1" and len(expansion.designators) == 2 and "&" in row.fun_ref:
            add(
                [row.page],
                f"Check page {row.page}: {row.fun_ref} has quantity 1. This may be one assembly.",
            )
        for item in expansion.designators:
            known_refs.add(item.ref)
            if looks_like_terminal_strip(item.ref, row.description):
                strip_refs.add(item.ref)

    plate_mount = _nameplate_mounting(nameplates)
    equip_mount: dict[str, tuple[str, int]] = {}
    for row in equipment:
        expansion = expand_designators(row.fun_ref)
        if expansion.flag:
            continue
        for item in expansion.designators:
            if not is_blank_marker(row.mounting):
                equip_mount[item.ref] = (collapse(row.mounting), row.page)
    for ref, plate in plate_mount.items():
        if ref in equip_mount and collapse(plate) != equip_mount[ref][0]:
            pages = sorted({equip_mount[ref][1], _nameplate_page(nameplates, ref)})
            add(
                pages,
                f"Check pages {', '.join(str(p) for p in pages)}: mounting for {ref} differs "
                f"between the equipment list ({equip_mount[ref][0]}) and the name plate list ({plate}).",
            )

    tables_by_strip: dict[str, list[ConnectionRow]] = defaultdict(list)
    missing: dict[str, set[int]] = defaultdict(set)
    known_strips = set(tables_by_strip)
    for row in connections:
        tables_by_strip[row.strip].append(row)
        known_strips.add(row.strip)
    for row in connections:
        for dest in (row.termination_a, row.termination_b):
            if dest.is_empty():
                continue
            dest_panel = dest.panel or panel_ref
            if panel_ref and dest_panel and dest_panel != panel_ref:
                continue
            item_ref = _match_designator(dest.item, known_refs)
            if item_ref and item_ref not in known_refs and item_ref not in known_strips:
                missing[item_ref].add(row.page)
    for item_ref, pages in sorted(missing.items()):
        page_list = sorted(pages)
        add(
            page_list,
            f"Check pages {', '.join(str(page) for page in page_list)}: designator {item_ref} "
            "appears in a connection table and was not found on the equipment list.",
        )

    for strip in sorted(strip_refs):
        if strip not in tables_by_strip:
            pages = [row.page for row in equipment if strip in row.designators or strip in row.fun_ref]
            add(
                pages or [0],
                f"Check the equipment list: terminal strip {strip} has no connection table in this drawing set.",
            )

    seen_terms: dict[tuple[str, str], list[int]] = defaultdict(list)
    for row in connections:
        if row.continuation or not row.terminal:
            continue
        seen_terms[(row.strip, row.terminal)].append(row.page)
    for (strip, terminal), pages in seen_terms.items():
        if len(pages) > 1:
            add(
                sorted(set(pages)),
                f"Check page {pages[0]}: terminal number {terminal} on strip {strip} appears more than once.",
            )

    index = _terminal_destinations(connections)
    reported: set[tuple] = set()
    for row in connections:
        for dest in (row.termination_a, row.termination_b):
            remote = _as_strip_terminal(dest, panel_ref, set(tables_by_strip))
            if remote is None:
                continue
            remote_strip, remote_term = remote
            if remote_strip not in tables_by_strip:
                continue
            here = (row.strip, row.terminal)
            there_dests = index.get((remote_strip, remote_term), [])
            if not there_dests:
                key = ("onesided", here, remote)
                if key not in reported:
                    reported.add(key)
                    add(
                        [row.page],
                        f"Check page {row.page}: {row.strip} terminal {row.terminal} lists "
                        f"{remote_strip} terminal {remote_term}, and that table has no matching destination.",
                    )
                continue
            reverse_ok = any(
                _points_to(dest_item, row.strip, row.terminal, panel_ref, set(tables_by_strip))
                for dest_item in there_dests
            )
            if not reverse_ok:
                other_pages = sorted({item.page for item in tables_by_strip[remote_strip]})
                key = ("contra", tuple(sorted([here, remote])))
                if key not in reported:
                    reported.add(key)
                    add(
                        sorted({row.page, *other_pages}),
                        f"Check pages {row.page} and {', '.join(str(p) for p in other_pages)}: "
                        f"{row.strip} terminal {row.terminal} and {remote_strip} terminal {remote_term} "
                        "do not list each other as destinations.",
                    )
    return findings


def _nameplate_mounting(nameplates: list[NameplateRow]) -> dict[str, str]:
    found: dict[str, str] = {}
    for row in nameplates:
        expansion = expand_designators(row.fun_ref)
        refs = [item.ref for item in expansion.designators] or [row.fun_ref]
        for ref in refs:
            if ref and not is_blank_marker(row.mounting):
                found[ref] = collapse(row.mounting)
    return found


def _nameplate_page(nameplates: list[NameplateRow], ref: str) -> int:
    for row in nameplates:
        if ref in row.fun_ref or ref == row.fun_ref:
            return row.page
    return nameplates[0].page if nameplates else 0


def _terminal_counts(connections: list[ConnectionRow]) -> dict[str, int]:
    counts: dict[str, set[str]] = defaultdict(set)
    for row in connections:
        if row.terminal and not row.continuation:
            counts[row.strip].add(row.terminal)
    return {strip: len(terms) for strip, terms in counts.items()}


def _base_item(item: str) -> str:
    text = collapse(item)
    if not text:
        return ""
    token = text.split()[0]
    parsed = expand_designators(token)
    if parsed.designators and not parsed.flag:
        return parsed.designators[0].ref
    match = re.match(r"^([A-Za-z]{1,4}\d+[A-Za-z]?)", token)
    return match.group(1) if match else token


def _match_designator(item: str, known_refs: set[str]) -> str:
    text = collapse(item)
    if not text:
        return ""
    if text in known_refs:
        return text
    token = text.split()[0]
    if token in known_refs:
        return token
    return _base_item(text)


def _probe_from_dest(dest: Destination, fallback_panel: str) -> ProbePoint:
    panel = dest.panel or fallback_panel
    item = dest.item
    pin = dest.pin
    label = " ".join(part for part in (panel, item, pin) if part)
    return ProbePoint(panel=panel, item=item, pin=pin, label=label)


def _strip_probe(row: ConnectionRow) -> ProbePoint:
    label = f"{row.strip_panel} {row.strip} terminal {row.terminal}".strip()
    return ProbePoint(panel=row.strip_panel, item=row.strip, pin=row.terminal or "", label=label)


def _endpoint_key(probe: ProbePoint) -> tuple[str, str, str]:
    return (probe.panel, _base_item(probe.item) or probe.item, probe.pin)


def _collect_wires(connections: list[ConnectionRow], panel_ref: str) -> list[dict]:
    merged: dict[tuple, dict] = {}
    order: list[tuple] = []
    for row in connections:
        local = _strip_probe(row)
        for dest in (row.termination_a, row.termination_b):
            if dest.is_empty():
                continue
            remote = _probe_from_dest(dest, row.strip_panel or panel_ref)
            other_panel = bool(panel_ref and remote.panel and remote.panel != panel_ref)
            key_ends = tuple(sorted([_endpoint_key(local), _endpoint_key(remote)]))
            key = (key_ends, other_panel)
            instruction = (
                f"All power off. Probe {local.label} and {remote.label}. "
                "Check continuity. A parallel path can make this check pass."
            )
            if key not in merged:
                merged[key] = {
                    "kind": "wire",
                    "probe_a": local,
                    "probe_b": remote,
                    "pages": [row.page],
                    "cross_refs": [row.cross_ref] if row.cross_ref else [],
                    "instruction": instruction,
                    "other_panel": other_panel,
                }
                order.append(key)
            else:
                if row.page not in merged[key]["pages"]:
                    merged[key]["pages"].append(row.page)
                if row.cross_ref and row.cross_ref not in merged[key]["cross_refs"]:
                    merged[key]["cross_refs"].append(row.cross_ref)
    return [merged[key] for key in order]


def _collect_links(connections: list[ConnectionRow], panel_ref: str) -> list[dict]:
    by_term: dict[tuple[str, str], ConnectionRow] = {}
    for row in connections:
        if row.terminal and not row.continuation:
            by_term[(row.strip, row.terminal)] = row
    seen: set[tuple[str, str, str]] = set()
    links: list[dict] = []
    for row in connections:
        if row.continuation or not row.terminal:
            continue
        for partner in row.link_partners:
            key = (row.strip, *sorted((row.terminal, partner), key=lambda item: (len(item), item)))
            if key in seen:
                continue
            other = by_term.get((row.strip, partner))
            if other is None:
                continue
            seen.add(key)
            probe_a = _strip_probe(row)
            probe_b = _strip_probe(other)
            links.append(
                {
                    "kind": "link",
                    "probe_a": probe_a,
                    "probe_b": probe_b,
                    "pages": [row.page],
                    "cross_refs": [],
                    "instruction": (
                        f"All power off. Probe {probe_a.label} and {probe_b.label}. "
                        "These terminals are linked on the drawing. Check continuity. "
                        "A parallel path can make this check pass."
                    ),
                    "other_panel": False,
                }
            )
    return links


def _as_strip_terminal(
    dest: Destination, panel_ref: str, strips: set[str]
) -> tuple[str, str] | None:
    if dest.is_empty():
        return None
    dest_panel = dest.panel or panel_ref
    if panel_ref and dest_panel and dest_panel != panel_ref:
        return None
    item = collapse(dest.item)
    if not item or not dest.pin:
        return None
    if item in strips:
        return item, dest.pin
    base = _base_item(item)
    if base in strips:
        return base, dest.pin
    return None


def _terminal_destinations(connections: list[ConnectionRow]) -> dict[tuple[str, str], list[Destination]]:
    found: dict[tuple[str, str], list[Destination]] = defaultdict(list)
    for row in connections:
        if not row.terminal:
            continue
        for dest in (row.termination_a, row.termination_b):
            if not dest.is_empty():
                found[(row.strip, row.terminal)].append(dest)
    return found


def _points_to(dest: Destination, strip: str, terminal: str, panel_ref: str, strips: set[str]) -> bool:
    remote = _as_strip_terminal(dest, panel_ref, strips)
    return remote == (strip, terminal)
