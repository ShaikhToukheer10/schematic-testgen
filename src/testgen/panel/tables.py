"""Pick ruled tables from header text rather than fixed page coordinates."""

from __future__ import annotations

from testgen.panel.errors import PanelParseError
from testgen.panel.pdfread import PageGeometry
from testgen.panel.textutil import collapse, header_key


def table_grid(table) -> list[list[str]]:
    raw = table.extract() or []
    grid: list[list[str]] = []
    for row in raw:
        grid.append([collapse(cell) for cell in row])
    return grid


def row_bands(table) -> list[tuple[float, float]]:
    bands: list[tuple[float, float]] = []
    for row in table.rows:
        tops = [cell[1] for cell in row.cells if cell]
        bottoms = [cell[3] for cell in row.cells if cell]
        if not tops or not bottoms:
            continue
        bands.append((min(tops), max(bottoms)))
    return bands


def column_spans(table) -> list[tuple[float, float]]:
    if not table.rows:
        return []
    first = table.rows[0]
    spans: list[tuple[float, float]] = []
    for cell in first.cells:
        if cell:
            spans.append((cell[0], cell[2]))
        else:
            spans.append((0.0, 0.0))
    return spans


def header_blob(grid: list[list[str]], rows: int = 3) -> str:
    bits: list[str] = []
    for row in grid[:rows]:
        bits.extend(row)
    return header_key(" ".join(bits))


def find_table_with(page: PageGeometry, predicate) -> object | None:
    scored: list[tuple[int, object]] = []
    for table in page.tables:
        grid = table_grid(table)
        if not grid:
            continue
        blob = header_blob(grid)
        if predicate(blob, grid):
            scored.append((len(grid) * max(len(row) for row in grid), table))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def require_table(page: PageGeometry, predicate, what: str):
    table = find_table_with(page, predicate)
    if table is None:
        raise PanelParseError(
            page.number,
            f"{what} was classified from the header text, but no ruled table could be read.",
        )
    grid = table_grid(table)
    if len(grid) < 2:
        raise PanelParseError(page.number, f"{what} table has no data rows.")
    return table, grid
