"""Parse terminal-strip connection tables, including graphic links."""

from __future__ import annotations

import re

from testgen.panel.errors import PanelParseError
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
    pairs, link_problems = _detect_links(page, table, mapping)
    page.link_problems = link_problems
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


Point = tuple[float, float]


def _segments(page: PageGeometry) -> list[tuple[Point, Point, str]]:
    """Straight line segments as endpoint pairs, plus small dot markers."""
    found: list[tuple[Point, Point, str]] = []
    for line in page.lines:
        pts = line.get("pts") or []
        if len(pts) != 2:
            continue
        (ax, ay), (bx, by) = pts
        found.append(((ax, ay), (bx, by), "line"))
    for curve in page.curves:
        width = curve["x1"] - curve["x0"]
        tall = curve["bottom"] - curve["top"]
        if width > 0 and tall > 0:
            found.append((((curve["x0"] + curve["x1"]) / 2, (curve["top"] + curve["bottom"]) / 2), (width, tall), "dot"))
    return found


def _detect_links(
    page: PageGeometry, table, mapping: dict[str, int | None]
) -> tuple[list[tuple[str, str]], list[str]]:
    """Links drawn in the link column and the unlabelled bracket column beside it.

    A bracket is a vertical spine with a tick at each linked row; the tick meets
    the row at one of its ends. A jumper is a vertical bar with a dot at each end.
    Symbols that cannot be matched to rows are reported, not turned into links.
    """
    data_bands = table.bands[table.header_end + 1 :]
    link_col = mapping.get("link")
    if not data_bands or link_col is None or link_col >= len(table.spans):
        return [], []
    first_col = mapping.get("bracket")
    if first_col is None:
        first_col = link_col
    area_x0 = table.spans[first_col][0]
    area_x1 = table.spans[link_col][1]
    pitches = sorted(bottom - top for top, bottom in data_bands)
    row_h = pitches[len(pitches) // 2]
    tol = row_h * 0.12
    data_top, data_bottom = data_bands[0][0], data_bands[-1][1]
    mids = [(top + bottom) / 2 for top, bottom in data_bands]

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
        terminals.append(last)

    def in_area(x: float) -> bool:
        return area_x0 - tol <= x <= area_x1 + tol

    verticals: list[tuple[float, float, float]] = []
    ticks: list[tuple[Point, Point]] = []
    dots: list[Point] = []
    for a, b, kind in _segments(page):
        if kind == "dot":
            if in_area(a[0]) and data_top <= a[1] <= data_bottom and max(b) <= row_h * 0.6:
                dots.append(a)
            continue
        if not (in_area(a[0]) and in_area(b[0])):
            continue
        if min(a[1], b[1]) < data_top - row_h or max(a[1], b[1]) > data_bottom + row_h:
            continue
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        if dx <= tol and dy > tol:
            verticals.append(((a[0] + b[0]) / 2, min(a[1], b[1]), max(a[1], b[1])))
        elif dx > tol and max(dx, dy) <= row_h * 1.2:
            ticks.append((a, b))

    def row_at(points: list[Point]) -> int | None:
        """Row whose middle is closest to one of the given points."""
        best, best_dist = None, row_h * 0.3
        for point in points:
            for index, mid in enumerate(mids):
                dist = abs(point[1] - mid)
                if dist < best_dist:
                    best, best_dist = index, dist
        return best

    problems: list[str] = []
    groups: list[list[int]] = []

    # Brackets: ticks attached to a spine.
    spines = [v for v in verticals if v[2] - v[1] < (data_bottom - data_top) - tol]
    attached: dict[int, list[tuple[Point, Point]]] = {i: [] for i in range(len(spines))}
    loose_ticks = 0
    for a, b in ticks:
        hit = None
        for i, (sx, top, bottom) in enumerate(spines):
            for end in (a, b):
                meets = abs(end[0] - sx) <= tol
                # A horizontal tick may cross the spine instead of ending on it.
                crosses = (
                    abs(a[1] - b[1]) <= tol
                    and min(a[0], b[0]) - tol <= sx <= max(a[0], b[0]) + tol
                    and top - tol <= end[1] <= bottom + tol
                )
                if crosses or (meets and top - tol <= end[1] <= bottom + tol):
                    hit = i
                    break
            if hit is not None:
                break
        if hit is None:
            loose_ticks += 1
        else:
            attached[hit].append((a, b))
    # Join spines that continue one another at the same x (multi-row brackets).
    parent = list(range(len(spines)))

    def root(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    for i in range(len(spines)):
        for j in range(i + 1, len(spines)):
            if abs(spines[i][0] - spines[j][0]) <= tol and (
                spines[i][1] <= spines[j][2] + tol and spines[j][1] <= spines[i][2] + tol
            ):
                parent[root(i)] = root(j)
    merged: dict[int, list[tuple[Point, Point]]] = {}
    for i in range(len(spines)):
        merged.setdefault(root(i), []).extend(attached[i])
    for group_ticks in merged.values():
        if not group_ticks:
            continue
        rows = []
        unclear = False
        for a, b in group_ticks:
            row = row_at([a, b])
            if row is None:
                unclear = True
            else:
                rows.append(row)
        rows = sorted(set(rows))
        if unclear or len(rows) < 2:
            problems.append("bracket")
        else:
            groups.append(rows)
    if loose_ticks:
        problems.append("tick")

    # Jumpers: vertical bars with a dot at both ends.
    for sx, top, bottom in verticals:
        if bottom - top >= (data_bottom - data_top) - tol:
            continue
        has_top = any(abs(d[0] - sx) <= row_h * 0.3 and abs(d[1] - top) <= row_h * 0.3 for d in dots)
        has_bottom = any(abs(d[0] - sx) <= row_h * 0.3 and abs(d[1] - bottom) <= row_h * 0.3 for d in dots)
        if not (has_top and has_bottom):
            continue
        ends = []
        for y in (top, bottom):
            ends.append(row_at([(sx, y)]))
        if None in ends or ends[0] == ends[1]:
            problems.append("jumper")
        else:
            groups.append(sorted(row for row in ends if row is not None))

    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for rows in groups:
        names = [terminals[r] if r < len(terminals) else None for r in rows]
        ordered: list[str] = []
        for name in names:
            if name and name not in ordered:
                ordered.append(name)
        if len(ordered) < 2:
            problems.append("bracket")
            continue
        for left, right in zip(ordered, ordered[1:]):
            key = tuple(sorted((left, right), key=lambda item: (len(item), item)))
            if key not in seen:
                seen.add(key)
                pairs.append((left, right))
    return pairs, problems
