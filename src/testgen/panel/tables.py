"""Locate table columns from header words and rows from horizontal rules."""

from __future__ import annotations

from dataclasses import dataclass

from testgen.panel.errors import PanelParseError
from testgen.panel.geometry import (
    cluster_values,
    collect_edges,
    merge_horizontals,
    merge_verticals,
    words_in_box,
)
from testgen.panel.pdfread import PageGeometry
from testgen.panel.textutil import collapse, header_key


@dataclass
class RuledTable:
    grid: list[list[str]]
    bands: list[tuple[float, float]]
    spans: list[tuple[float, float]]
    header_end: int


def extract_table(page: PageGeometry, kind: str) -> RuledTable:
    edges = collect_edges(page)
    horizontals = [edge for edge in merge_horizontals(edges) if edge.width >= page.width * 0.25]
    verticals = merge_verticals(edges)
    header_top, header_bottom = _header_band(page, kind)
    if header_top is None:
        raise PanelParseError(page.number, f"{kind.replace('_', ' ')} headers were not found.")
    rule_ys = cluster_values([edge.cy for edge in horizontals], 1.6)
    above = [y for y in rule_ys if y <= header_top + 2]
    below = [y for y in rule_ys if y >= header_bottom - 2]
    if not below:
        raise PanelParseError(page.number, f"{kind.replace('_', ' ')} has no horizontal rules under the header.")
    top = max(above) if above else header_top - 4
    body = [y for y in rule_ys if y >= top - 0.5]
    # Keep consecutive rules; a large gap ends the table.
    kept = [body[0]]
    for y in body[1:]:
        if y - kept[-1] > max(60.0, page.height * 0.08):
            break
        kept.append(y)
    if len(kept) < 3:
        raise PanelParseError(page.number, f"{kind.replace('_', ' ')} table has no data rows.")
    table_verticals = [
        edge
        for edge in verticals
        if edge.bottom >= kept[0] - 2 and edge.top <= kept[-1] + 2 and edge.height >= 8
    ]
    xs = cluster_values([edge.cx for edge in table_verticals], 2.0)
    if len(xs) < 3:
        xs = _columns_from_headers(page, header_top, header_bottom)
    if len(xs) < 3:
        raise PanelParseError(page.number, f"{kind.replace('_', ' ')} columns could not be located.")
    spans = list(zip(xs, xs[1:]))
    bands = list(zip(kept, kept[1:]))
    grid: list[list[str]] = []
    for top_y, bottom_y in bands:
        row = [words_in_box(page, left, right, top_y, bottom_y) for left, right in spans]
        grid.append(row)
    header_end = 0
    for index, ((top_y, bottom_y), row) in enumerate(zip(bands, grid)):
        blob = header_key(" ".join(row))
        if index <= header_end + 1 and (
            _looks_like_header(blob, kind) or (index > 0 and _header_fragment(blob))
        ):
            header_end = index
    return RuledTable(grid=grid, bands=bands, spans=spans, header_end=header_end)


def _header_band(page: PageGeometry, kind: str) -> tuple[float | None, float | None]:
    words = page.words
    hits = []
    for word in words:
        key = header_key(word["text"])
        if kind == "equipment_list" and key in {"FUN", "REF", "DESCRIPTION", "SPECIFICATION", "TYPE", "MOUNTING", "QTY", "PANEL"}:
            hits.append(word)
        elif kind == "name_plate_list" and (
            key in {"EQUIPMENT", "DESIGNATION", "FUN", "REF", "NAME", "PLATE", "MOUNTING", "DESIGNATOR"}
        ):
            hits.append(word)
        elif kind == "connection_table" and key in {
            "TERM",
            "NO",
            "CROSS",
            "REF",
            "LINK",
            "LEVEL",
            "TERMINATION",
            "CABLE",
        }:
            hits.append(word)
    if not hits:
        return None, None
    # Prefer the lowest cluster of header words so title text is ignored.
    hits.sort(key=lambda item: item["top"])
    cluster = [hits[0]]
    for word in hits[1:]:
        if word["top"] - cluster[-1]["top"] <= 16:
            cluster.append(word)
        elif len(cluster) >= 3:
            break
        else:
            cluster = [word]
    return min(word["top"] for word in cluster), max(word["bottom"] for word in cluster)


def _columns_from_headers(page: PageGeometry, header_top: float, header_bottom: float) -> list[float]:
    xs = []
    for word in page.words:
        if header_top - 2 <= word["top"] <= header_bottom + 2:
            xs.append(word["x0"])
            xs.append(word["x1"])
    return cluster_values(xs, 6.0)


def _looks_like_header(blob: str, kind: str) -> bool:
    if kind == "equipment_list":
        return "DESCRIPTION" in blob or "FUN REF" in blob or "QTY" in blob
    if kind == "name_plate_list":
        return "MOUNTING" in blob or "DESIGNATION" in blob or "NAME PLATE" in blob
    return any(token in blob for token in ("TERM", "CROSS", "LINK", "TERMINATION", "CABLE", "LEVEL"))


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
