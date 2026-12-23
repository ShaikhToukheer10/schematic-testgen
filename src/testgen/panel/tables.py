"""Locate table columns from header words and rows from horizontal rules."""

from __future__ import annotations

from dataclasses import dataclass

from testgen.panel.errors import PanelParseError
from testgen.panel.geometry import Edge, collect_edges
from testgen.panel.pdfread import PageGeometry
from testgen.panel.textutil import collapse, header_key

# Header words that identify the header row of each table kind.
_ANCHORS = {
    "equipment_list": {"DESCRIPTION"},
    "name_plate_list": {"DESCRIPTION", "DESIGNATION", "MOUNTING"},
    "connection_table": {"TERM"},
}


@dataclass
class RuledTable:
    grid: list[list[str]]
    bands: list[tuple[float, float]]
    spans: list[tuple[float, float]]
    header_end: int


def rebuilt_words(page: PageGeometry) -> list[dict]:
    """Upright words grouped by line position.

    Some drawing exports place glyphs so that the default word grouping splits
    words into single glyphs. Grouping by the vertical centre of each glyph,
    relative to its size, keeps such words whole without changing normal text.
    """
    chars = [c for c in page.chars if c.get("upright", True) and c.get("text", "") != ""]
    chars.sort(key=lambda c: ((c["top"] + c["bottom"]) / 2, c["x0"]))
    lines: list[dict] = []
    for char in chars:
        centre = (char["top"] + char["bottom"]) / 2
        size = char.get("size") or (char["bottom"] - char["top"])
        for line in lines:
            if abs(line["centre"] - centre) <= 0.5 * min(line["size"], size):
                line["chars"].append(char)
                break
        else:
            lines.append({"centre": centre, "size": size, "chars": [char]})
    words: list[dict] = []
    for line in lines:
        current: dict | None = None
        for char in sorted(line["chars"], key=lambda c: c["x0"]):
            if char["text"].isspace():
                if current is not None:
                    words.append(current)
                    current = None
                continue
            size = char.get("size") or (char["bottom"] - char["top"])
            if (
                current is not None
                and char["x0"] >= current["x0"] - 0.5
                and char["x0"] - current["x1"] <= 0.25 * max(size, 0.1)
            ):
                current["text"] += char["text"]
                current["x1"] = max(current["x1"], char["x1"])
                current["top"] = min(current["top"], char["top"])
                current["bottom"] = max(current["bottom"], char["bottom"])
                continue
            if current is not None:
                words.append(current)
            current = {
                "text": char["text"],
                "x0": char["x0"],
                "x1": char["x1"],
                "top": char["top"],
                "bottom": char["bottom"],
                "upright": True,
            }
        if current is not None:
            words.append(current)
    return words


def _union(segments: list[tuple[float, float]], gap: float) -> list[list[float]]:
    merged: list[list[float]] = []
    for start, end in sorted(segments):
        if merged and start <= merged[-1][1] + gap:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _rules(edges: list[Edge], horizontal: bool, tol: float) -> list[tuple[float, list[list[float]]]]:
    items = [edge for edge in edges if (edge.horizontal if horizontal else edge.vertical)]
    items.sort(key=lambda edge: edge.cy if horizontal else edge.cx)
    groups: list[list] = []
    for edge in items:
        position = edge.cy if horizontal else edge.cx
        if groups and position - groups[-1][0] <= tol:
            groups[-1][1].append(edge)
        else:
            groups.append([position, [edge]])
    rules = []
    for _, members in groups:
        position = sum((m.cy if horizontal else m.cx) for m in members) / len(members)
        segments = [(m.x0, m.x1) if horizontal else (m.top, m.bottom) for m in members]
        rules.append((position, _union(segments, tol * 2)))
    return rules


def _coverage(intervals: list[list[float]], start: float, end: float) -> float:
    if end <= start:
        return 0.0
    covered = sum(max(0.0, min(end, b) - max(start, a)) for a, b in intervals)
    return covered / (end - start)


def merged_preview(
    verticals: list[tuple[float, list[list[float]]]],
    left: float,
    right: float,
    band_top: float,
    band_bottom: float,
    tol: float,
) -> list[float]:
    """Vertical rules inside the table sides that cross the header band."""
    return [
        x
        for x, segments in verticals
        if left - tol <= x <= right + tol and _coverage(segments, band_top, band_bottom) >= 0.5
    ]


def _locate(page: PageGeometry, kind: str) -> dict | None:
    edges = collect_edges(page)
    words = rebuilt_words(page)
    sizes = sorted(word["bottom"] - word["top"] for word in words)
    text_height = sizes[len(sizes) // 2] if sizes else page.height * 0.01
    tol = max(0.5, 0.2 * text_height)
    horizontals = _rules(edges, True, tol)
    verticals = _rules(edges, False, tol)
    anchors = [word for word in words if header_key(word["text"]) in _ANCHORS.get(kind, set())]
    best = None
    for word in anchors:
        centre_x = (word["x0"] + word["x1"]) / 2
        above = [
            y
            for y, segments in horizontals
            for a, b in segments
            if y < word["top"] + tol and a - tol <= centre_x <= b + tol
        ]
        below = [
            y
            for y, segments in horizontals
            for a, b in segments
            if y > word["bottom"] - tol and a - tol <= centre_x <= b + tol
        ]
        if not above or not below:
            continue
        band_top, band_bottom = max(above), min(below)
        crossing = [
            x for x, segments in verticals if _coverage(segments, band_top, band_bottom) > 0.9
        ]
        # Table sides are the outer vertical rules crossing the header band that
        # meet a horizontal rule bounding that band.
        sides: list[float] = []
        for x in crossing:
            for y, segments in horizontals:
                if abs(y - band_top) > tol and abs(y - band_bottom) > tol:
                    continue
                if any(abs(a - x) <= 2 * tol or abs(b - x) <= 2 * tol for a, b in segments):
                    sides.append(x)
                    break
        if len(sides) >= 2:
            # A partial rule inside the header, such as the divider between two
            # stacked header lines, ends on inner column rules. When the other
            # bounding rule reaches further out on both sides, the inner ends
            # are not the table sides.
            spans = {True: [], False: []}
            for y, segments in horizontals:
                if abs(y - band_top) > tol and abs(y - band_bottom) > tol:
                    continue
                spans[abs(y - band_top) <= tol].extend(
                    (a, b) for a, b in segments if a - tol <= centre_x <= b + tol
                )
            reach = max(2 * tol, 0.5 * (band_bottom - band_top))
            for mine, other in ((True, False), (False, True)):
                if not spans[mine] or not spans[other]:
                    continue
                if (
                    min(a for a, _ in spans[other]) < min(a for a, _ in spans[mine]) - reach
                    and max(b for _, b in spans[other]) > max(b for _, b in spans[mine]) + reach
                ):
                    sides = []
                    break
        if len(sides) < 2:
            # Rules drawn past the table sides do not end at them. The rules
            # bounding the header band still span the table, so keep the
            # vertical rules that cross the band inside that span.
            bounds = [
                (a, b)
                for y, segments in horizontals
                for a, b in segments
                if abs(y - band_top) <= tol or abs(y - band_bottom) <= tol
            ]
            if bounds:
                span_left = min(a for a, _ in bounds)
                span_right = max(b for _, b in bounds)
                sides = [x for x in crossing if span_left - 2 * tol <= x <= span_right + 2 * tol]
        if len(sides) < 2:
            continue
        left, right = min(sides), max(sides)
        if not (left <= word["x0"] + tol and word["x1"] - tol <= right):
            continue
        score = (len(crossing), -word["top"])
        if best is None or score > best[0]:
            best = (score, band_top, band_bottom, left, right)
    if best is None:
        return None
    _, band_top, band_bottom, left, right = best
    rows = [
        y
        for y, segments in horizontals
        if _coverage(segments, left, right) >= 0.9
    ]
    rows.sort()
    start = max((i for i, y in enumerate(rows) if y <= band_top + tol), default=0)
    pitches = sorted(
        b - a for a, b in zip(rows[start:], rows[start + 1 :]) if b - a > 2 * tol
    )
    pitch = pitches[len(pitches) // 2] if pitches else (band_bottom - band_top)
    kept = rows[start : start + 1]
    limit = max(4.0 * pitch, 3.0 * (band_bottom - band_top))
    for y in rows[start + 1 :]:
        if y - kept[-1] > limit:
            break
        kept.append(y)
    rows = kept
    if len(rows) < 2:
        return None
    # The table ends where its own column rules end. Rules of the title block
    # below can sit one row pitch further down, so a gap test alone keeps them.
    ends = []
    for x, segments in verticals:
        if not any(abs(x - column) <= tol for column in merged_preview(verticals, left, right, band_top, band_bottom, tol)):
            continue
        for a, b in segments:
            if a <= rows[0] + tol and b >= band_bottom - tol:
                ends.append(b)
    if ends:
        ends.sort()
        column_bottom = ends[len(ends) // 2]
        trimmed = [y for y in rows if y <= column_bottom + tol]
        if len(trimmed) >= 2:
            rows = trimmed
    table_bottom = rows[-1]
    data_top = min((y for y in rows if y >= band_bottom - tol), default=band_bottom)
    columns: list[float] = []
    for x, segments in verticals:
        if not (left - tol <= x <= right + tol):
            continue
        in_header = _coverage(segments, band_top, band_bottom) >= 0.5
        in_data = any(
            min(table_bottom, b) - max(data_top, a) > 0.5 * (table_bottom - data_top)
            for a, b in segments
        ) if table_bottom > data_top else False
        if in_header or in_data:
            columns.append(x)
    columns.sort()
    merged: list[float] = []
    for x in columns:
        if merged and x - merged[-1] <= tol:
            continue
        merged.append(x)
    if len(merged) < 2:
        return None
    return {
        "rows": rows,
        "columns": merged,
        "words": words,
        "band": (band_top, band_bottom),
    }


def _cell_text(words: list[dict], x0: float, x1: float, top: float, bottom: float) -> str:
    found = [
        word
        for word in words
        if x0 - 0.6 <= (word["x0"] + word["x1"]) / 2 <= x1 + 0.6
        and top - 0.4 <= (word["top"] + word["bottom"]) / 2 <= bottom + 0.4
    ]
    found.sort(key=lambda word: ((word["top"] + word["bottom"]) / 2, word["x0"]))
    lines: list[list] = []
    for word in found:
        centre = (word["top"] + word["bottom"]) / 2
        if lines and abs(lines[-1][0] - centre) <= 0.5 * (word["bottom"] - word["top"]):
            lines[-1][1].append(word)
        else:
            lines.append([centre, [word]])
    return collapse(
        " ".join(
            " ".join(word["text"] for word in sorted(line, key=lambda word: word["x0"]))
            for _, line in lines
        )
    )


def extract_table(page: PageGeometry, kind: str) -> RuledTable:
    located = _locate(page, kind)
    if located is None:
        raise PanelParseError(page.number, f"{kind.replace('_', ' ')} table could not be located.")
    rows = located["rows"]
    columns = located["columns"]
    bands = list(zip(rows, rows[1:]))
    spans = list(zip(columns, columns[1:]))
    grid = [
        [_cell_text(located["words"], left, right, top, bottom) for left, right in spans]
        for top, bottom in bands
    ]
    band_top, band_bottom = located["band"]
    header_end = 0
    for index, (top, bottom) in enumerate(bands):
        if top <= band_bottom - 0.5 and bottom >= band_top + 0.5:
            header_end = index
    # Stacked header rows directly under the anchor band belong to the header.
    for index in range(header_end + 1, len(grid)):
        blob = header_key(" ".join(grid[index]))
        if _header_fragment(blob):
            header_end = index
        else:
            break
    return RuledTable(grid=grid, bands=bands, spans=spans, header_end=header_end)


def _header_fragment(blob: str) -> bool:
    tokens = [token for token in blob.split() if token and not (len(token) == 1 and token.isalpha())]
    allowed = {"NO", "REF", "PANEL", "ITEM", "PIN", "TERM", "CROSS"}
    return bool(tokens) and all(token in allowed for token in tokens)


def table_grid(table) -> list[list[str]]:
    if isinstance(table, RuledTable):
        return table.grid
    raw = table.extract() or []
    return [[collapse(cell) for cell in row] for row in raw]


def row_bands(table) -> list[tuple[float, float]]:
    if isinstance(table, RuledTable):
        return table.bands
    bands: list[tuple[float, float]] = []
    for row in table.rows:
        tops = [cell[1] for cell in row.cells if cell]
        bottoms = [cell[3] for cell in row.cells if cell]
        if tops and bottoms:
            bands.append((min(tops), max(bottoms)))
    return bands


def column_spans(table) -> list[tuple[float, float]]:
    if isinstance(table, RuledTable):
        return table.spans
    if not table.rows:
        return []
    spans: list[tuple[float, float]] = []
    for cell in table.rows[0].cells:
        spans.append((cell[0], cell[2]) if cell else (0.0, 0.0))
    return spans
