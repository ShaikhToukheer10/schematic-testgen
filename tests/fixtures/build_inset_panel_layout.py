"""Synthetic panel drawing with inset tables and drawn link symbols.

The tables sit inside the sheet frame instead of running out to it, a title
block sits one row pitch below the list tables, the stacked connection header
has rules only across the middle columns, and link symbols are drawn as
brackets with slanted ticks and as jumper bars with dots. Invented data only.
"""

from __future__ import annotations

from pathlib import Path

from tests.fixtures.build_example_panel_layout import (
    PANEL,
    LayoutDrawing,
    _blank_page,
    _circuit_page,
    _hline,
    _index_page,
    _layout_page,
    _sizes_page,
    _text,
    _vline,
    bridge_rows,
    equipment_rows,
    nameplate_rows,
    x10_rows,
    x20_rows,
)

LEFT = 24.0


def _title_block_rules(pdf: LayoutDrawing, y: float) -> None:
    """Title block rules wider than the table, one pitch below its bottom."""
    _hline(pdf, -16, 396, y)
    _hline(pdf, -16, 396, y + 8)
    # Title block cell dividers, at x positions unrelated to the table columns.
    for x in (-16, 30, 62, 96, 131, 170, 204, 262, 300, 333, 371, 396):
        _vline(pdf, x, y, y + 8)


def equipment_rows_inset() -> list[list[str]]:
    rows = [list(row) for row in equipment_rows()]
    for row in rows:
        if row[1] == "Terminal strips":
            row[1] = ""
    return rows


def _equipment_page(pdf: LayoutDrawing) -> None:
    pdf.start("EQUIPMENT LIST", "EL01")
    _text(pdf, LEFT, 6, "EQUIPMENT LIST", 12)
    headers = ["FUN. REF.", "DESCRIPTION", "SPECIFICATION", "MAKE, COUNTRY", "TYPE", "MOUNTING", "QTY./PANEL"]
    widths = [48, 52, 50, 48, 28, 26, 24]
    xs = [LEFT]
    for width in widths:
        xs.append(xs[-1] + width)
    rows = equipment_rows_inset()
    top, header_h, row_h = 14.0, 8.0, 10.0
    ys = [top, top + header_h] + [top + header_h + (i + 1) * row_h for i in range(len(rows))]
    for y in ys:
        _hline(pdf, xs[0], xs[-1], y)
    for x in xs:
        _vline(pdf, x, ys[0], ys[-1])
    for index, header in enumerate(headers):
        _text(pdf, xs[index] + 1, top + 5.5, header, 6)
    for row_index, row in enumerate(rows):
        y = top + header_h + row_index * row_h + 6.5
        for col, value in enumerate(row):
            if value:
                _text(pdf, xs[col] + 1, y, value, 6)
    _title_block_rules(pdf, ys[-1] + row_h)


def _nameplate_page(pdf: LayoutDrawing) -> None:
    pdf.start("NAME PLATE LIST", "NP01")
    _text(pdf, LEFT, 6, "NAME PLATE LIST", 12)
    widths = [50, 70, 36]
    xs = [LEFT]
    for width in widths:
        xs.append(xs[-1] + width)
    rows = nameplate_rows()
    top, header_h, row_h = 14.0, 10.0, 8.0
    ys = [top, top + header_h] + [top + header_h + (i + 1) * row_h for i in range(len(rows))]
    for y in ys:
        _hline(pdf, xs[0], xs[-1], y)
    for x in xs:
        _vline(pdf, x, ys[0], ys[-1])
    # Two-line header in the designation column.
    _text(pdf, xs[0] + 6, top + 4.2, "EQUIPMENT", 6)
    _text(pdf, xs[0] + 5, top + 8.4, "DESIGNATION", 6)
    _text(pdf, xs[1] + 1, top + 6.5, "DESCRIPTION", 6)
    _text(pdf, xs[2] + 1, top + 6.5, "MOUNTING", 6)
    for row_index, row in enumerate(rows):
        y = top + header_h + row_index * row_h + 5.5
        for col, value in enumerate(row):
            if value:
                _text(pdf, xs[col] + 1, y, value, 6)
    _title_block_rules(pdf, ys[-1] + row_h)


# Cable grid on the left, table from termination A to the right frame.
CONN_XS = [LEFT + v for v in (0, 12, 24, 36, 48, 60, 72, 84, 96, 150, 164, 172, 184, 200, 230)]
TABLE_LEFT = CONN_XS[9]
TABLE_RIGHT = 384.0


def x20_rows_inset() -> list[dict]:
    return [dict(row) for row in x20_rows()] + [
        {"terminal": "4", "dest": f"{PANEL}   K1   A2", "cross_ref": f"{PANEL}/WD03.5"},
        {"terminal": "5"},
    ]


def x10_rows_inset() -> list[dict]:
    rows = [dict(row) for row in x10_rows()]
    # Continuation row directly under terminal 2, between the bracketed rows.
    cont = rows.pop()
    rows.insert(2, cont)
    return rows


def _connection_page(
    pdf: LayoutDrawing,
    strip: str,
    sheet: str,
    rows: list[dict],
    links: list[tuple[str, int, int]],
) -> None:
    pdf.start(f"TERMINAL STRIP {strip}", sheet)
    _text(pdf, LEFT, 4, f"{PANEL}  {strip}", 11)
    _text(pdf, LEFT, 10, "Terminal strip", 10)
    band_ys = [16.0, 22.0, 28.0, 34.0, 40.0]
    header_mid, header_bot = 46.0, 52.0
    row_h = 8.0
    ys = band_ys + [header_mid, header_bot] + [header_bot + (i + 1) * row_h for i in range(len(rows))]
    for index, y in enumerate(ys):
        dashed = bool(strip == "X10" and index > 0 and rows[index - len(band_ys) - 2].get("dash_above")) if index >= len(band_ys) + 2 else False
        if dashed:
            pdf.set_dash_pattern(dash=1.2, gap=1.0)
        # Row rules run from the cable grid on the left to the right frame.
        if y in (header_mid,):
            # The rule between the stacked header lines spans the middle columns only.
            _hline(pdf, CONN_XS[12], CONN_XS[14], y)
        else:
            _hline(pdf, LEFT - 12, TABLE_RIGHT, y)
        if dashed:
            pdf.set_dash_pattern()
    for x in CONN_XS:
        _vline(pdf, x, band_ys[0], ys[-1])
    _vline(pdf, TABLE_RIGHT, band_ys[0], ys[-1])
    base = LEFT
    _text(pdf, base + 2, 20, "CABLE", 6)
    _text(pdf, base + 100, 44, "Termination A", 6)
    _text(pdf, base + 151, 44, "Level", 6)
    _text(pdf, base + 173, 44, "Link", 6)
    _text(pdf, base + 186, 43.5, "Term-", 6)
    _text(pdf, base + 187, 50, "No", 6)
    _text(pdf, base + 204, 43.5, "Cross-", 6)
    _text(pdf, base + 206, 50, "Ref.", 6)
    _text(pdf, base + 236, 44, "Termination B", 6)
    for row_index, row in enumerate(rows):
        y = header_bot + row_index * row_h + 5.5
        if row.get("terminal"):
            _text(pdf, base + 188, y, row["terminal"], 6)
        if row.get("cross_ref"):
            _text(pdf, base + 202, y, row["cross_ref"], 5)
        if row.get("dest"):
            _text(pdf, base + 234, y, row["dest"], 6)
    spine_x = base + 168.0
    mids = [header_bot + i * row_h + row_h / 2 for i in range(len(rows))]
    for kind, start, end in links:
        first, last = min(start, end), max(start, end)
        if kind == "bracket":
            # Slanted ticks whose free ends sit on the row middles; the spine
            # joins the ticks a little below those middles.
            drop = 1.0
            pdf.line(pdf.sx(spine_x), pdf.sy(mids[first] + drop), pdf.sx(spine_x), pdf.sy(mids[last] + drop))
            for i in range(first, last + 1):
                pdf.line(pdf.sx(spine_x), pdf.sy(mids[i] + drop), pdf.sx(spine_x + 2.0), pdf.sy(mids[i]))
        else:
            bar_x = base + 178.0 + (3.0 if kind == "jumper2" else 0.0)
            y1, y2 = mids[first], mids[last]
            pdf.set_line_width(0.9 * pdf.scale)
            pdf.line(pdf.sx(bar_x), pdf.sy(y1), pdf.sx(bar_x), pdf.sy(y2))
            pdf.set_line_width(0.35)
            for y in (y1, y2):
                pdf.ellipse(pdf.sx(bar_x) - 1.0, pdf.sy(y) - 1.0, 2.0, 2.0, style="F")
    _title_block_rules(pdf, ys[-1] + row_h)


def build_inset_layout(path: Path, scale: float = 1.0, shift: tuple[float, float] = (0.0, 0.0)) -> Path:
    pdf = LayoutDrawing(scale=scale, shift=shift)
    _index_page(pdf)
    _layout_page(pdf)
    _sizes_page(pdf)
    _equipment_page(pdf)
    _nameplate_page(pdf)
    _connection_page(
        pdf,
        "X10",
        "CT10",
        x10_rows_inset(),
        [("bracket", 1, 3), ("bracket", 3, 4), ("jumper", 4, 5)],
    )
    _connection_page(pdf, "X20", "CT20", x20_rows_inset(), [("jumper", 0, 2), ("jumper2", 1, 3)])
    _connection_page(pdf, "BRIDGE", "CTBR", bridge_rows(), [])
    _blank_page(pdf)
    _circuit_page(pdf)
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(path)
    return path
