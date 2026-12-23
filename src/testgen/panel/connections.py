"""Parse terminal-strip connection tables, including graphic links."""

from __future__ import annotations

import re

from testgen.panel.errors import PanelParseError
from testgen.panel.geometry import collect_edges
from testgen.panel.models import ConnectionRow, Destination
from testgen.panel.pdfread import PageGeometry
from testgen.panel.tables import extract_table
from testgen.panel.textutil import collapse, header_key

_PANEL_WORD = re.compile(r"^=[A-Za-z0-9+=\-]+$")


def parse_connection_page(page: PageGeometry) -> list[ConnectionRow]:
    strip_panel, strip = _strip_identity(page)
    table = extract_table(page, "connection_table")
    mapping = _map_columns(table.grid, table.header_end)
    if mapping.get("terminal") is None:
        raise PanelParseError(page.number, "Connection table has no terminal-number column.")
    pairs = _detect_links(page, table, mapping)
    partners: dict[str, list[str]] = {}
    for left, right in pairs:
        partners.setdefault(left, []).append(right)
        partners.setdefault(right, []).append(left)

    rows: list[ConnectionRow] = []
    last_terminal: str | None = None
    data_index = 0
    for offset, raw in enumerate(table.grid):
        if offset <= table.header_end:
            continue
        terminal = _cell(raw, mapping.get("terminal"))
        dest_a = _destination(raw, mapping, "a")
        dest_b = _destination(raw, mapping, "b")
        cable = _cell(raw, mapping.get("cable"))
        level = _cell(raw, mapping.get("level"))
        cross_ref = _cell(raw, mapping.get("cross_ref"))
        empty_dest = dest_a.is_empty() and dest_b.is_empty()
        if _grid_letter_only(terminal):
            terminal = ""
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
        linked = partners.get(terminal, []) if not continuation else []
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
                link_group=linked[0] if linked else None,
                link_partners=linked,
                cross_ref=cross_ref,
                termination_a=dest_a,
                termination_b=dest_b,
            )
        )
    if not rows:
        raise PanelParseError(page.number, "Connection table contained no terminal rows.")
    return rows


def split_destination_text(text: str) -> Destination:
    parts = collapse(text).split()
    if not parts:
        return Destination(panel="", item="", pin="")
    if len(parts) == 1:
        return Destination(panel="", item=parts[0], pin="")
    if parts[0].startswith("=") or parts[0].startswith("+"):
        return Destination(panel=parts[0], item=" ".join(parts[1:-1]), pin=parts[-1])
    if len(parts) == 2:
        return Destination(panel="", item=parts[0], pin=parts[1])
    return Destination(panel=parts[0], item=" ".join(parts[1:-1]), pin=parts[-1])


def _destination(raw: list[str], mapping: dict[str, int | None], side: str) -> Destination:
    panel = _cell(raw, mapping.get(f"{side}_panel"))
    item = _cell(raw, mapping.get(f"{side}_item"))
    pin = _cell(raw, mapping.get(f"{side}_pin"))
    combined = _cell(raw, mapping.get(f"{side}_dest"))
    if combined and not (panel or item or pin):
        return split_destination_text(combined)
    if panel and not item and not pin and " " in panel:
        return split_destination_text(panel)
    if item and not panel and not pin and " " in item:
        return split_destination_text(item)
    return Destination(panel=panel, item=item, pin=pin)


def _strip_identity(page: PageGeometry) -> tuple[str, str]:
    words = [word for word in page.words if word.get("upright", True)]
    title_top = None
    for index, word in enumerate(words):
        key = header_key(word.get("text", ""))
        nxt = header_key(words[index + 1]["text"]) if index + 1 < len(words) else ""
        if key == "TERMINAL" and nxt == "STRIP":
            title_top = word["top"]
            break
        if key == "TERMINAL STRIP":
            title_top = word["top"]
            break
    if title_top is None:
        raise PanelParseError(page.number, "Connection table does not name the terminal strip.")
    above = [
        word
        for word in words
        if word["bottom"] <= title_top + 1 and title_top - word["bottom"] <= 18
    ]
    above.sort(key=lambda item: item["x0"])
    panel = ""
    name = ""
    for word in above:
        text = word["text"].strip()
        if _PANEL_WORD.match(text):
            panel = text
            continue
        if panel and text and header_key(text) not in {"TERMINAL", "STRIP"}:
            name = text
            break
    if not name:
        # Title may sit on the same line as the panel ref, slightly above "Terminal strip".
        line = [word for word in words if abs(word["top"] - (title_top - 12)) < 10]
        line.sort(key=lambda item: item["x0"])
        for index, word in enumerate(line):
            if _PANEL_WORD.match(word["text"]) and index + 1 < len(line):
                panel = word["text"]
                name = line[index + 1]["text"]
                break
    if not name:
        raise PanelParseError(page.number, "Connection table does not name the terminal strip.")
    return panel, name


def _map_columns(grid: list[list[str]], header_end: int) -> dict[str, int | None]:
    width = max(len(row) for row in grid)
    combined = [""] * width
    for row in grid[: header_end + 1]:
        for col in range(width):
            piece = header_key(row[col]) if col < len(row) else ""
            combined[col] = collapse(f"{combined[col]} {piece}")
    mapping: dict[str, int | None] = {
        "cable": None,
        "a_panel": None,
        "a_item": None,
        "a_pin": None,
        "a_dest": None,
        "level": None,
        "link": None,
        "bracket": None,
        "terminal": None,
        "cross_ref": None,
        "b_panel": None,
        "b_item": None,
        "b_pin": None,
        "b_dest": None,
    }
    term_col = None
    for col, key in enumerate(combined):
        if mapping["terminal"] is None and ("TERM NO" in key or "TERMINAL NO" in key or key in {"TERM", "NO"}):
            mapping["terminal"] = col
            term_col = col
        elif mapping["cross_ref"] is None and ("CROSS REF" in key or key in {"CROSS", "REF"}):
            mapping["cross_ref"] = col
        elif mapping["link"] is None and "LINK" in key:
            mapping["link"] = col
        elif mapping["level"] is None and "LEVEL" in key:
            mapping["level"] = col
        elif mapping["cable"] is None and "CABLE" in key:
            mapping["cable"] = col
    if mapping["link"] is not None and mapping["link"] > 0 and not combined[mapping["link"] - 1]:
        mapping["bracket"] = mapping["link"] - 1
    if term_col is None:
        return mapping
    left = list(range(0, term_col))
    right = list(range((mapping["cross_ref"] or term_col) + 1, width))
    _assign_destination(mapping, combined, left, "a")
    _assign_destination(mapping, combined, right, "b")
    return mapping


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
    pin_cols = [col for col in useful if "PIN" in combined[col]]
    dest_cols = [col for col in useful if "TERMINATION" in combined[col]]
    if panel_cols:
        mapping[f"{side}_panel"] = panel_cols[0] if side == "a" else panel_cols[-1]
    if item_cols:
        mapping[f"{side}_item"] = item_cols[0] if side == "a" else item_cols[-1]
    if pin_cols:
        mapping[f"{side}_pin"] = pin_cols[0] if side == "a" else pin_cols[-1]
    if dest_cols and mapping[f"{side}_panel"] is None:
        mapping[f"{side}_dest"] = dest_cols[0] if side == "a" else dest_cols[-1]
    if (
        mapping[f"{side}_dest"] is None
        and mapping[f"{side}_panel"] is None
        and mapping[f"{side}_item"] is None
        and useful
    ):
        mapping[f"{side}_dest"] = useful[0] if side == "a" else useful[-1]


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


def _grid_letter_only(text: str) -> bool:
    return len(text) == 1 and text.isalpha()


def _detect_links(page: PageGeometry, table, mapping: dict[str, int | None]) -> list[tuple[str, str]]:
    link_word = None
    for word in page.words:
        if header_key(word.get("text", "")) == "LINK":
            link_word = word
            break
    if link_word is None:
        return []
    search_x0 = link_word["x0"] - 28
    search_x1 = link_word["x1"] + 10
    data_bands = table.bands[table.header_end + 1 :]
    if not data_bands:
        return []
    row_h = sum(bottom - top for top, bottom in data_bands) / len(data_bands)
    terminals: list[str | None] = []
    last = None
    for offset, raw in enumerate(table.grid):
        if offset <= table.header_end:
            continue
        terminal = _cell(raw, mapping.get("terminal")) or None
        if terminal and _grid_letter_only(terminal):
            terminal = None
        if terminal:
            last = terminal
            terminals.append(terminal)
        else:
            terminals.append(last)
    edges = collect_edges(page)
    long_xs = [
        edge.cx
        for edge in edges
        if edge.vertical and edge.height > row_h * 2.6 and search_x0 - 4 <= edge.cx <= search_x1 + 4
    ]
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for edge in edges:
        if not edge.vertical:
            continue
        if not (search_x0 <= edge.cx <= search_x1):
            continue
        if edge.height < row_h * 0.55 or edge.height > row_h * 2.4:
            continue
        if any(abs(edge.cx - long_x) <= 1.1 for long_x in long_xs):
            continue
        ends = []
        for index, (top, bottom) in enumerate(data_bands):
            mid = (top + bottom) / 2
            if abs(edge.top - mid) <= row_h * 0.35 or abs(edge.bottom - mid) <= row_h * 0.35:
                ends.append(index)
        if len(ends) != 2:
            ends = [
                index
                for index, (top, bottom) in enumerate(data_bands)
                if edge.top - 1.5 <= (top + bottom) / 2 <= edge.bottom + 1.5
            ]
        if len(ends) != 2:
            continue
        left = terminals[ends[0]] if ends[0] < len(terminals) else None
        right = terminals[ends[1]] if ends[1] < len(terminals) else None
        if not left or not right or left == right:
            continue
        key = tuple(sorted((left, right), key=lambda item: (len(item), item)))
        if key not in seen:
            seen.add(key)
            pairs.append((left, right))
    return pairs
