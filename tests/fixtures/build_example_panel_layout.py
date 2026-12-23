"""Full-size synthetic panel drawing with real-sheet structures. Invented data only."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

PANEL = "=EP+CP01"
OTHER = "=ZZ-9"
PROJECT = "Example Panel A"


class LayoutDrawing(FPDF):
    def __init__(self, scale: float = 1.0, shift: tuple[float, float] = (0.0, 0.0)) -> None:
        super().__init__(orientation="L", format="A3")
        self.scale = scale
        self.shift = shift
        self.set_auto_page_break(False)

    def start(self, title: str, sheet: str) -> None:
        self.add_page()
        self.set_draw_color(0)
        self.set_fill_color(0)
        self.set_line_width(0.35)
        # Draw the frame as lines so a table finder can join it to full-width rules.
        self.line(8, 8, 412, 8)
        self.line(412, 8, 412, 289)
        self.line(412, 289, 8, 289)
        self.line(8, 289, 8, 8)
        self.set_font("Helvetica", size=8)
        for index, letter in enumerate("ABCDEFGH"):
            self.text(11, 22 + index * 30, letter)
            self.text(409, 22 + index * 30, letter)
        for index in range(1, 9):
            self.text(18 + index * 46, 12, str(index))
        with self.rotation(90, x=10, y=170):
            self.text(10, 170, f"{PROJECT}  {sheet}")
        self.rect(248, 260, 160, 26)
        self.set_xy(250, 262)
        self.cell(text=title)
        self.set_xy(250, 268)
        self.cell(text=f"{PANEL}   sheet {sheet}")
        self.set_xy(250, 274)
        self.cell(text="Invented stand-in drawing")

    def sx(self, x: float) -> float:
        return 16.0 + self.shift[0] + x * self.scale

    def sy(self, y: float) -> float:
        return 18.0 + self.shift[1] + y * self.scale

    def sw(self, value: float) -> float:
        return value * self.scale


def _hline(pdf: LayoutDrawing, x0: float, x1: float, y: float, *, rtl: bool = False, filled: bool = False) -> None:
    left, right = pdf.sx(min(x0, x1)), pdf.sx(max(x0, x1))
    yy = pdf.sy(y)
    if filled:
        pdf.rect(left, yy, right - left, 0.28 * pdf.scale, style="F")
        return
    if rtl:
        pdf.line(right, yy, left, yy)
    else:
        pdf.line(left, yy, right, yy)


def _vline(pdf: LayoutDrawing, x: float, y0: float, y1: float) -> None:
    pdf.line(pdf.sx(x), pdf.sy(y0), pdf.sx(x), pdf.sy(y1))


def _text(pdf: LayoutDrawing, x: float, y: float, text: str, size: float = 7) -> None:
    pdf.set_font("Helvetica", size=max(5.0, size * pdf.scale))
    pdf.text(pdf.sx(x), pdf.sy(y), text)


def _index_page(pdf: LayoutDrawing) -> None:
    pdf.start("DOCUMENT INDEX", "IX01")
    _text(pdf, 0, 8, "DOCUMENT INDEX", 12)
    rows = [
        "IX01  Document index",
        "LY01  Layout  PANEL NAME PLATE",
        "NS01  Name plate sizes",
        "EL01  Equipment list",
        "NP01  Name plate list",
        "CT10  Connection table  X10",
        "CT20  Connection table  X20",
        "CTBR  Connection table  BRIDGE",
        "WD01  Circuit diagram",
    ]
    for index, row in enumerate(rows):
        _text(pdf, 0, 20 + index * 8, row, 10)


def _layout_page(pdf: LayoutDrawing) -> None:
    pdf.start("LAYOUT", "LY01")
    _text(pdf, 0, 8, "PANEL NAME PLATE", 12)
    _text(pdf, 0, 20, "Front door layout. This sheet is not a name plate list.", 10)
    pdf.rect(pdf.sx(0), pdf.sy(30), pdf.sw(80), pdf.sw(40))


def _sizes_page(pdf: LayoutDrawing) -> None:
    pdf.start("NAME PLATE SIZES", "NS01")
    _text(pdf, 0, 8, "NAME PLATE SIZES", 12)
    _text(pdf, 0, 20, "Plate size 60 x 15 mm for door devices.", 10)
    _text(pdf, 0, 28, "Plate size 80 x 20 mm for the panel title.", 10)


def equipment_rows() -> list[list[str]]:
    return [
        ["K1", "Auxiliary relay", "24 VDC coil", "Ardent Relay, Northland", "AR-24", "DIN rail", "1"],
        ["AB, C-M1, C-M2", "Contactors", "25 A", "Pellameter, Northland", "CT-25", "DIN rail", "3"],
        ["PB", "Pushbutton", "24 VDC", "Ardent Relay, Northland", "PB-24", "Door", "1"],
        ["F1(87B)", "Feeder protection relay", "Busbar differential 87B", "Veldt Instruments, Northland", "FP-87", "Flush", "1"],
        ["Q1", "Miniature circuit breaker", "6 A C-curve", "Pellameter, Northland", "MC-6C", "DIN rail", "1"],
        ["X1 & S1", "Door switch and indicator", "24 VDC", "Ardent Relay, Northland", "DS-24", "Door", "1"],
        ["BRIDGE, X10, X20 to X23", "Terminal strips", "2.5 mm2", "Pellameter, Northland", "TS-24", "DIN rail", ""],
        ["H1, H2", "Indicator lamps", "24 VDC", "Veldt Instruments, Northland", "IL-24", "Door", ", ,"],
        ["K9", "Spare relay position", "24 VDC coil", "Ardent Relay, Northland", "AR-24", "DIN rail", "1"],
    ]


def _equipment_page(pdf: LayoutDrawing) -> None:
    pdf.start("EQUIPMENT LIST", "EL01")
    _text(pdf, 0, 6, "EQUIPMENT LIST", 12)
    headers = ["FUN. REF.", "DESCRIPTION", "SPECIFICATION", "MAKE, COUNTRY", "TYPE", "MOUNTING", "QTY./PANEL"]
    widths = [48, 52, 50, 48, 28, 26, 24]
    xs = [0.0]
    for width in widths:
        xs.append(xs[-1] + width)
    rows = equipment_rows()
    top = 12.0
    header_h = 8.0
    row_h = 10.0
    ys = [top, top + header_h]
    for _ in rows:
        ys.append(ys[-1] + row_h)
    # Full-width rules so the frame and the table become one page-sized grid.
    for index, y in enumerate(ys):
        _hline(pdf, -8, 390, y, rtl=index % 2 == 1, filled=index % 3 == 0)
    for x in xs:
        _vline(pdf, x, ys[0], ys[-1])
    for index, header in enumerate(headers):
        _text(pdf, xs[index] + 1, top + 5.5, header, 6)
    for row_index, row in enumerate(rows):
        y = top + header_h + row_index * row_h + 6.5
        for col, value in enumerate(row):
            if value:
                _text(pdf, xs[col] + 1, y, value, 6)


def nameplate_rows() -> list[list[str]]:
    return [
        ["", "EXAMPLE PANEL A", "Door"],
        ["K1", "K1 AUX RELAY", "DIN rail"],
        ["AB", "AB CONTACTOR", "DIN rail"],
        ["C-M1", "C-M1 CONTACTOR", "DIN rail"],
        ["C-M2", "C-M2 CONTACTOR", "DIN rail"],
        ["PB", "PB PUSHBUTTON", "Door"],
        ["F1", "F1 FEEDER RELAY", "Flush"],
        ["Q1", "Q1 MCB", "Panel door"],
        ["X1", "X1 DOOR SWITCH", "Door"],
        ["S1", "S1 INDICATOR", "Door"],
        ["H1", "H1 LAMP", "Door"],
        ["H2", "H2 LAMP", "Door"],
        ["K9", "K9 SPARE", "DIN rail"],
    ]


def _nameplate_page(pdf: LayoutDrawing) -> None:
    pdf.start("NAME PLATE LIST", "NP01")
    _text(pdf, 0, 6, "NAME PLATE LIST", 12)
    headers = ["EQUIPMENT DESIGNATION", "NAME PLATE", "MOUNTING"]
    widths = [50, 70, 36]
    xs = [0.0]
    for width in widths:
        xs.append(xs[-1] + width)
    rows = nameplate_rows()
    top = 12.0
    header_h = 8.0
    row_h = 8.0
    ys = [top, top + header_h]
    for _ in rows:
        ys.append(ys[-1] + row_h)
    for y in ys:
        _hline(pdf, 0, xs[-1], y)
    for x in xs:
        _vline(pdf, x, ys[0], ys[-1])
    for index, header in enumerate(headers):
        _text(pdf, xs[index] + 1, top + 5.5, header, 6)
    for row_index, row in enumerate(rows):
        y = top + header_h + row_index * row_h + 5.5
        for col, value in enumerate(row):
            if value:
                _text(pdf, xs[col] + 1, y, value, 6)


# Connection table geometry. Destinations have no internal vertical rules.
# Cable grid occupies the left half. Bracket column is unlabelled, left of Link.
CONN_XS = [
    0, 12, 24, 36, 48, 60, 72, 84, 96,  # cable grid
    150,  # end of termination A
    164,  # level
    172,  # unlabelled bracket column
    184,  # link
    200,  # term no
    230,  # cross-ref
    310,  # termination B
]


def x10_rows() -> list[dict]:
    return [
        {"terminal": "1", "dest": f"{PANEL}   K1   A1", "cross_ref": f"{PANEL}/WD01.3"},
        {"terminal": "2", "dest": f"{OTHER}   XX-1   (+Ve)", "cross_ref": f"{OTHER}/WD02.1"},
        {"terminal": "3"},
        {"terminal": "4", "dest": f"{PANEL}   X20   1", "cross_ref": f"{PANEL}/WD03.2"},
        {"terminal": "5", "dest": f"{PANEL}   BRIDGE   1", "cross_ref": f"{PANEL}/WD04.1"},
        {"terminal": "6", "dest": f"{PANEL}   Q1   1", "cross_ref": f"{PANEL}/WD01.6"},
        {"terminal": "", "dest": f"{PANEL}   F1 PS   2B1", "cross_ref": f"{PANEL}/WD01.6", "dash_above": True},
    ]


def x20_rows() -> list[dict]:
    return [
        {"terminal": "1", "dest": f"{PANEL}   X10   4", "cross_ref": f"{PANEL}/WD03.2"},
        {"terminal": "2"},
        {"terminal": "3", "dest": f"{PANEL}   PB   13", "cross_ref": f"{PANEL}/WD03.4"},
    ]


def bridge_rows() -> list[dict]:
    return [
        {"terminal": "1", "dest": f"{PANEL}   X10   5", "cross_ref": f"{PANEL}/WD04.1"},
        {"terminal": "2"},
        {"terminal": "3", "dest": f"{PANEL}   AB   1", "cross_ref": f"{PANEL}/WD04.3"},
    ]


def _connection_page(
    pdf: LayoutDrawing,
    strip: str,
    sheet: str,
    rows: list[dict],
    links: list[tuple[str, int, int]],
) -> None:
    pdf.start(f"TERMINAL STRIP {strip}", sheet)
    _text(pdf, 0, 4, f"{PANEL}  {strip}", 11)
    _text(pdf, 0, 10, "Terminal strip", 10)
    xs = CONN_XS
    # Several header bands above the stacked column headers.
    band_ys = [16.0, 22.0, 28.0, 34.0, 40.0]
    header_top = 40.0
    header_mid = 46.0
    header_bot = 52.0
    row_h = 8.0
    data_top = header_bot
    ys = band_ys + [header_mid, header_bot]
    for _ in rows:
        ys.append(ys[-1] + row_h)
    for index, y in enumerate(ys):
        dashed = False
        # Continuation row is the second data row on X10; dash the rule above it.
        if strip == "X10" and abs(y - (data_top + 6 * row_h)) < 0.01:
            dashed = True
        if dashed:
            pdf.set_dash_pattern(dash=1.2, gap=1.0)
            _hline(pdf, -8, 390, y, rtl=True)
            pdf.set_dash_pattern()
        else:
            _hline(pdf, -8, 390, y, rtl=index % 2 == 0, filled=index % 4 == 0)
    # Vertical rules: cable grid, then column edges. No rules inside destinations.
    v_xs = [0, 12, 24, 36, 48, 60, 72, 84, 96, 150, 164, 172, 184, 200, 230, 310]
    for x in v_xs:
        _vline(pdf, x, band_ys[0], ys[-1])
    _text(pdf, 2, 20, "CABLE", 6)
    _text(pdf, 100, 44, "Termination A", 6)
    _text(pdf, 151, 44, "Level", 6)
    _text(pdf, 173, 44, "Link", 6)
    _text(pdf, 186, 43.5, "Term-", 6)
    _text(pdf, 187, 50, "No", 6)
    _text(pdf, 204, 43.5, "Cross-", 6)
    _text(pdf, 206, 50, "Ref.", 6)
    _text(pdf, 236, 44, "Termination B", 6)
    for row_index, row in enumerate(rows):
        y = data_top + row_index * row_h + 5.5
        if row.get("terminal"):
            _text(pdf, 188, y, row["terminal"], 6)
        if row.get("cross_ref"):
            _text(pdf, 202, y, row["cross_ref"], 5)
        if row.get("dest"):
            _text(pdf, 234, y, row["dest"], 6)
    bracket_x = 168.0
    link_x = 178.0
    # Keep graphics off the column rules: unlabelled column is 164-172, Link is 172-184.
    for kind, start, end in links:
        y1 = data_top + start * row_h + row_h / 2
        y2 = data_top + end * row_h + row_h / 2
        if kind == "bracket":
            pdf.line(pdf.sx(bracket_x), pdf.sy(y1), pdf.sx(bracket_x), pdf.sy(y2))
            pdf.line(pdf.sx(bracket_x), pdf.sy(y1), pdf.sx(bracket_x + 2.4), pdf.sy(y1 - 1.2))
            pdf.line(pdf.sx(bracket_x), pdf.sy(y2), pdf.sx(bracket_x + 2.4), pdf.sy(y2 + 1.2))
        else:
            pdf.line(pdf.sx(link_x), pdf.sy(y1), pdf.sx(link_x), pdf.sy(y2))
            pdf.ellipse(pdf.sx(link_x) - 1.0, pdf.sy(y1) - 1.0, 2.0, 2.0, style="F")
            pdf.ellipse(pdf.sx(link_x) - 1.0, pdf.sy(y2) - 1.0, 2.0, 2.0, style="F")


def _blank_page(pdf: LayoutDrawing) -> None:
    pdf.add_page()
    pdf.rect(8, 8, 404, 281)
    pdf.line(20, 20, 400, 20)


def _circuit_page(pdf: LayoutDrawing) -> None:
    pdf.start("CIRCUIT DIAGRAM", "WD01")
    _text(pdf, 0, 10, "Circuit diagram WD01. Direct device wiring is not tabulated.", 10)


def build_layout(path: Path, scale: float = 1.0, shift: tuple[float, float] = (0.0, 0.0)) -> Path:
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
        x10_rows(),
        [("bracket", 0, 1), ("jumper", 1, 2), ("bracket", 2, 3)],
    )
    _connection_page(pdf, "X20", "CT20", x20_rows(), [])
    _connection_page(pdf, "BRIDGE", "CTBR", bridge_rows(), [])
    _blank_page(pdf)
    _circuit_page(pdf)
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(path)
    return path


def layout_ground_truth() -> dict:
    equipment = []
    for index, row in enumerate(equipment_rows(), start=1):
        equipment.append(
            {
                "page": 4,
                "row_index": index,
                "fun_ref": row[0],
                "description": row[1],
                "specification": row[2],
                "maker": row[3],
                "type": row[4],
                "mounting": row[5],
                "quantity": row[6],
            }
        )
    nameplates = []
    for index, row in enumerate(nameplate_rows(), start=1):
        nameplates.append(
            {
                "page": 5,
                "row_index": index,
                "fun_ref": row[0],
                "name_plate": row[1],
                "mounting": row[2],
            }
        )
    connections = []
    for page, strip, rows in (
        (6, "X10", x10_rows()),
        (7, "X20", x20_rows()),
        (8, "BRIDGE", bridge_rows()),
    ):
        last = None
        data_index = 0
        for raw in rows:
            terminal = raw.get("terminal") or None
            continuation = False
            if not terminal:
                terminal = last
                continuation = True
            else:
                last = terminal
            dest = raw.get("dest", "")
            parts = dest.split()
            destination = {"panel": "", "item": "", "pin": ""}
            if parts:
                destination = {
                    "panel": parts[0],
                    "item": " ".join(parts[1:-1]),
                    "pin": parts[-1],
                }
            spare = (not continuation) and not dest
            data_index += 1
            connections.append(
                {
                    "page": page,
                    "row_index": data_index,
                    "strip": strip,
                    "terminal": terminal,
                    "continuation": continuation,
                    "spare": spare,
                    "cross_ref": raw.get("cross_ref", ""),
                    "termination_b": destination,
                }
            )
    return {
        "coverage": [
            {"page": 1, "kind": "other"},
            {"page": 2, "kind": "other"},
            {"page": 3, "kind": "other"},
            {"page": 4, "kind": "equipment_list"},
            {"page": 5, "kind": "name_plate_list"},
            {"page": 6, "kind": "connection_table"},
            {"page": 7, "kind": "connection_table"},
            {"page": 8, "kind": "connection_table"},
            {"page": 9, "kind": "no_readable_text"},
            {"page": 10, "kind": "other"},
        ],
        "equipment_rows": equipment,
        "nameplate_rows": nameplates,
        "connection_rows": connections,
        "wires": [
            {"strip": "X10", "terminal": "1", "item": "K1", "pin": "A1", "pages": [6]},
            {"strip": "X10", "terminal": "6", "item": "F1 PS", "pin": "2B1", "pages": [6]},
            {"strip": "X10", "terminal": "2", "item": "XX-1", "pin": "(+Ve)", "pages": [6], "other_panel": True},
            {"strip": "X10", "terminal": "4", "item": "X20", "pin": "1", "pages": [6, 7]},
            {"strip": "X10", "terminal": "5", "item": "BRIDGE", "pin": "1", "pages": [6, 8]},
            {"strip": "X10", "terminal": "6", "item": "Q1", "pin": "1", "pages": [6]},
            {"strip": "X20", "terminal": "3", "item": "PB", "pin": "13", "pages": [7]},
            {"strip": "BRIDGE", "terminal": "3", "item": "AB", "pin": "1", "pages": [8]},
        ],
        "links": [
            {"strip": "X10", "a": "1", "b": "2", "page": 6},
            {"strip": "X10", "a": "2", "b": "3", "page": 6},
            {"strip": "X10", "a": "3", "b": "4", "page": 6},
        ],
        "designators": [
            "K1",
            "AB",
            "C-M1",
            "C-M2",
            "PB",
            "F1",
            "Q1",
            "X1",
            "S1",
            "BRIDGE",
            "X10",
            "X20",
            "X21",
            "X22",
            "X23",
            "H1",
            "H2",
            "K9",
        ],
        "no_links_on": ["X20", "BRIDGE"],
        "not_missing": ["K1", "F1", "Q1", "PB", "AB", "X10", "X20", "BRIDGE"],
        "findings": [
            "Check page 9: the sheet has no readable text layer and needs OCR or manual reading.",
            "Check page 4: X1 & S1 has quantity 1. This may be one assembly.",
            "Check page 4: quantity for BRIDGE, X10, X20 to X23 is blank or malformed ('').",
            "Check page 4: quantity for H1, H2 is blank or malformed (', ,').",
            "Check pages 4, 5: mounting for Q1 differs between the equipment list (DIN rail) and the name plate list (Panel door).",
            "Check the equipment list: terminal strip X21 has no connection table in this drawing set.",
            "Check the equipment list: terminal strip X22 has no connection table in this drawing set.",
            "Check the equipment list: terminal strip X23 has no connection table in this drawing set.",
        ],
    }
