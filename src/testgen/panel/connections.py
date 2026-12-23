"""Parse terminal-strip connection tables, including graphic links."""

from __future__ import annotations

import re

from testgen.panel.errors import PanelParseError
from testgen.panel.models import ConnectionRow, Destination
from testgen.panel.pdfread import PageGeometry
from testgen.panel.tables import column_spans, require_table, row_bands
from testgen.panel.textutil import collapse, header_key


def parse_connection_page(page: PageGeometry) -> list[ConnectionRow]:
    strip_panel, strip = _strip_identity(page)
    def predicate(blob: str, _grid: list[list[str]]) -> bool:
        return "TERM" in blob or "CROSS REF" in blob or "TERMINATION" in blob

    table, grid = require_table(page, predicate, "Connection table")
    mapping, header_end = _map_columns(grid)
    if mapping.get("terminal") is None:
        raise PanelParseError(page.number, "Connection table has no terminal-number column.")
    bands = row_bands(table)
    spans = column_spans(table)
    link_col = mapping.get("link")
    link_groups = _detect_links(page, bands, spans, link_col, header_end, grid, mapping)

    rows: list[ConnectionRow] = []
    last_terminal: str | None = None
    data_index = 0
    for offset, raw in enumerate(grid):
        if offset <= header_end:
            continue
        terminal = _cell(raw, mapping.get("terminal"))
        dest_a = Destination(
            panel=_cell(raw, mapping.get("a_panel")),
            item=_cell(raw, mapping.get("a_item")),
            pin=_cell(raw, mapping.get("a_pin")),
        )
        dest_b = Destination(
            panel=_cell(raw, mapping.get("b_panel")),
            item=_cell(raw, mapping.get("b_item")),
            pin=_cell(raw, mapping.get("b_pin")),
        )
        cable = _cell(raw, mapping.get("cable"))
        level = _cell(raw, mapping.get("level"))
        cross_ref = _cell(raw, mapping.get("cross_ref"))
        empty_dest = dest_a.is_empty() and dest_b.is_empty()
        if not terminal and empty_dest and not cable and not cross_ref:
            continue
        continuation = False
        if not terminal:
            if last_terminal is None:
                raise PanelParseError(
                    page.number,
                    f"Connection table row {offset + 1} has a destination but no terminal number above it.",
                )
            if empty_dest:
                continue
            terminal = last_terminal
            continuation = True
        else:
            last_terminal = terminal
        spare = (not continuation) and empty_dest
        data_index += 1
        rows.append(
            ConnectionRow(
                page=page.number,
                row_index=data_index,
                strip_panel=strip_panel,
                strip=strip,
                terminal=terminal,
                continuation=continuation,
                spare=spare,
                cable=cable,
                level=level,
                link_group=link_groups.get(terminal) if not continuation else None,
                cross_ref=cross_ref,
                termination_a=dest_a,
                termination_b=dest_b,
            )
        )
    if not rows:
        raise PanelParseError(page.number, "Connection table contained no terminal rows.")
    return rows


_PANEL_WORD = re.compile(r"^=[A-Za-z0-9+]+$")
_STRIP_WORD = re.compile(r"^X\d+[A-Za-z]?$")


def _strip_identity(page: PageGeometry) -> tuple[str, str]:
    words = page.words or []
    strip_title_top = None
    for word in words:
        if header_key(word.get("text", "")) == "TERMINAL STRIP" or word.get("text", "").lower() == "terminal":
            strip_title_top = word.get("top")
            break
    candidates: list[tuple[float, str, str]] = []
    for index, word in enumerate(words):
        text = word.get("text", "")
        if not _PANEL_WORD.match(text):
            continue
        for other in words[index + 1 : index + 6]:
            if abs(other.get("top", 0) - word.get("top", 0)) > 4:
                continue
            if _STRIP_WORD.match(other.get("text", "")):
                distance = 0.0 if strip_title_top is None else abs(word.get("top", 0) - strip_title_top)
                candidates.append((distance, text, other["text"]))
                break
    if candidates:
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1], candidates[0][2]
    text = page.upright_text()
    match = re.search(r"(=[A-Za-z0-9+]+)\s+(X\d+)\b", text)
    if match:
        return match.group(1), match.group(2)
    raise PanelParseError(page.number, "Connection table does not name the terminal strip.")


def _map_columns(grid: list[list[str]]) -> tuple[dict[str, int | None], int]:
    width = max(len(row) for row in grid)
    combined = [""] * width
    header_end = 0
    for index, row in enumerate(grid[:4]):
        keys = [header_key(cell) for cell in row]
        blob = " ".join(keys)
        if any(token in blob for token in ("TERM", "CROSS", "TERMINATION", "PANEL", "LINK", "LEVEL", "CABLE")):
            header_end = index
            for col in range(width):
                piece = keys[col] if col < len(keys) else ""
                combined[col] = collapse(f"{combined[col]} {piece}")
        elif index > 0:
            break
    mapping: dict[str, int | None] = {
        "cable": None,
        "a_panel": None,
        "a_item": None,
        "a_pin": None,
        "level": None,
        "link": None,
        "terminal": None,
        "cross_ref": None,
        "b_panel": None,
        "b_item": None,
        "b_pin": None,
    }
    term_col = None
    for col, key in enumerate(combined):
        if mapping["terminal"] is None and (
            key in {"TERM NO", "TERMINAL NO", "TERM", "NO"} or "TERM NO" in key or "TERMINAL NO" in key
        ):
            mapping["terminal"] = col
            term_col = col
        elif mapping["cross_ref"] is None and ("CROSS REF" in key or "CROSSREF" in key or key == "CROSS"):
            mapping["cross_ref"] = col
        elif mapping["link"] is None and "LINK" in key:
            mapping["link"] = col
        elif mapping["level"] is None and "LEVEL" in key:
            mapping["level"] = col
        elif mapping["cable"] is None and "CABLE" in key:
            mapping["cable"] = col
    if term_col is None:
        return mapping, header_end
    left = list(range(0, term_col))
    right = list(range(term_col + 1, width))
    _assign_destination(mapping, combined, left, "a")
    _assign_destination(mapping, combined, right, "b")
    return mapping, header_end


def _assign_destination(mapping: dict[str, int | None], combined: list[str], columns: list[int], side: str) -> None:
    useful = [
        col
        for col in columns
        if combined[col]
        and "CABLE" not in combined[col]
        and "LEVEL" not in combined[col]
        and "LINK" not in combined[col]
        and "CROSS" not in combined[col]
        and "TERM NO" not in combined[col]
    ]
    panel_cols = [col for col in useful if "PANEL" in combined[col]]
    item_cols = [col for col in useful if "ITEM" in combined[col] or "DEVICE" in combined[col]]
    pin_cols = [col for col in useful if "PIN" in combined[col] or combined[col] in {"TERM", "TERMINAL"}]
    if panel_cols:
        mapping[f"{side}_panel"] = panel_cols[0] if side == "a" else panel_cols[-1]
    if item_cols:
        mapping[f"{side}_item"] = item_cols[0] if side == "a" else item_cols[-1]
    if pin_cols:
        mapping[f"{side}_pin"] = pin_cols[0] if side == "a" else pin_cols[-1]
    leftover = [col for col in useful if col not in {mapping[f"{side}_panel"], mapping[f"{side}_item"], mapping[f"{side}_pin"]}]
    # Two-row headers often leave PANEL / ITEM / PIN as the only tokens.
    if mapping[f"{side}_panel"] is None or mapping[f"{side}_item"] is None or mapping[f"{side}_pin"] is None:
        ordered = [col for col in useful]
        if side == "b":
            ordered = list(reversed(ordered))
            # keep left-to-right for B after skipping cross-ref
            ordered = [col for col in useful]
        if len(ordered) >= 3:
            mapping[f"{side}_panel"] = mapping[f"{side}_panel"] or ordered[0]
            mapping[f"{side}_item"] = mapping[f"{side}_item"] or ordered[1]
            mapping[f"{side}_pin"] = mapping[f"{side}_pin"] or ordered[2]
        elif leftover and mapping[f"{side}_item"] is None:
            mapping[f"{side}_item"] = leftover[0]


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


def _detect_links(
    page: PageGeometry,
    bands: list[tuple[float, float]],
    spans: list[tuple[float, float]],
    link_col: int | None,
    header_end: int,
    grid: list[list[str]],
    mapping: dict[str, int | None],
) -> dict[str, str]:
    if link_col is None or link_col >= len(spans) or not bands:
        return {}
    x0, x1 = spans[link_col]
    if x1 <= x0:
        return {}
    strokes = []
    for line in page.lines:
        lx0, lx1 = min(line["x0"], line["x1"]), max(line["x0"], line["x1"])
        top, bottom = min(line["top"], line["bottom"]), max(line["top"], line["bottom"])
        cx = (lx0 + lx1) / 2
        # Ignore the ruled cell borders; links sit inside the Link column.
        if cx <= x0 + 1.2 or cx >= x1 - 1.2:
            continue
        strokes.append((lx0, lx1, top, bottom, abs(line["x1"] - line["x0"]) < 1.5))
    data_bands = bands[header_end + 1 :]
    terminals: list[str | None] = []
    for offset, raw in enumerate(grid):
        if offset <= header_end:
            continue
        terminals.append(_cell(raw, mapping.get("terminal")) or None)
    linked_rows: set[int] = set()
    for _lx0, _lx1, top, bottom, vertical in strokes:
        if not vertical:
            continue
        if bottom - top < 6:
            continue
        covered = []
        for index, (band_top, band_bottom) in enumerate(data_bands):
            mid = (band_top + band_bottom) / 2
            if top - 2 <= mid <= bottom + 2:
                covered.append(index)
        if len(covered) >= 2:
            linked_rows.update(covered)
    # Bracket ticks: short horizontal strokes inside the link column.
    horiz = [stroke for stroke in strokes if not stroke[4] and (stroke[1] - stroke[0]) >= 3]
    if len(horiz) >= 2:
        ys = sorted((stroke[2] + stroke[3]) / 2 for stroke in horiz)
        top, bottom = ys[0], ys[-1]
        for index, (band_top, band_bottom) in enumerate(data_bands):
            mid = (band_top + band_bottom) / 2
            if top - 2 <= mid <= bottom + 2:
                linked_rows.add(index)
    groups: dict[str, str] = {}
    current: list[tuple[int, str]] = []
    group_no = 1
    def flush() -> None:
        nonlocal group_no, current
        numbered = [item for item in current if item[1]]
        if len(numbered) >= 2:
            label = f"L{group_no}"
            group_no += 1
            for _index, terminal in numbered:
                groups[terminal] = label
        current = []
    for index, terminal in enumerate(terminals):
        if index in linked_rows and terminal:
            current.append((index, terminal))
        else:
            flush()
    flush()
    return groups
