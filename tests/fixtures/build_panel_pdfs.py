"""Synthetic vector panel drawing sets. Invented names only; not a customer PDF."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fpdf import FPDF

PANEL = "=NF+CP01"
OTHER = "=NF+CP02"
PROJECT = "Example Panel A"


class Drawing(FPDF):
    def __init__(self, scale: float = 1.0, origin: tuple[float, float] = (18.0, 18.0)) -> None:
        super().__init__(orientation="L", format="A3")
        self.scale = scale
        self.origin = origin
        self.set_auto_page_break(False)

    def start(self, title: str, sheet: str) -> None:
        self.add_page()
        self.set_draw_color(0)
        self.set_line_width(0.3)
        self.rect(8, 8, 404, 281)
        self.set_font("Helvetica", size=8)
        for index, letter in enumerate("ABCDEFGH"):
            self.text(12, 20 + index * 32, letter)
            self.text(408, 20 + index * 32, letter)
        for index in range(1, 9):
            self.text(20 + index * 45, 12, str(index))
        with self.rotation(90, x=10, y=160):
            self.set_font("Helvetica", size=8)
            self.text(10, 160, f"{PROJECT}  {sheet}")
        self.rect(250, 262, 158, 24)
        self.set_font("Helvetica", size=8)
        self.set_xy(252, 264)
        self.cell(text=f"{title}")
        self.set_xy(252, 270)
        self.cell(text=f"{PANEL}   sheet {sheet}")
        self.set_xy(252, 276)
        self.cell(text="Invented stand-in drawing")

    def sx(self, x: float) -> float:
        return self.origin[0] + x * self.scale

    def sy(self, y: float) -> float:
        return self.origin[1] + y * self.scale

    def sw(self, value: float) -> float:
        return value * self.scale


def _draw_grid(pdf: Drawing, xs: list[float], ys: list[float]) -> None:
    for y in ys:
        pdf.line(pdf.sx(xs[0]), pdf.sy(y), pdf.sx(xs[-1]), pdf.sy(y))
    for x in xs:
        pdf.line(pdf.sx(x), pdf.sy(ys[0]), pdf.sx(x), pdf.sy(ys[-1]))


def _cell_text(pdf: Drawing, x: float, y: float, w: float, text: str, size: float = 8) -> None:
    pdf.set_font("Helvetica", size=size * pdf.scale)
    pdf.set_xy(pdf.sx(x) + 0.8, pdf.sy(y) + 0.8)
    pdf.multi_cell(pdf.sw(w) - 1.4, 3.4 * pdf.scale, text)


def _equipment_page(pdf: Drawing, sheet: str, rows: list[list[str]], heading: str) -> None:
    pdf.start(heading, sheet)
    pdf.set_font("Helvetica", "B", 12 * pdf.scale)
    pdf.set_xy(pdf.sx(0), pdf.sy(0))
    pdf.cell(text="EQUIPMENT LIST")
    headers = ["FUN. REF.", "DESCRIPTION", "SPECIFICATION", "MAKE, COUNTRY", "TYPE", "MOUNTING", "QTY./PANEL"]
    widths = [32, 62, 58, 48, 28, 28, 26]
    xs = [0.0]
    for width in widths:
        xs.append(xs[-1] + width)
    header_h = 10
    row_h = 16
    ys = [8.0, 8.0 + header_h]
    for _ in rows:
        ys.append(ys[-1] + row_h)
    _draw_grid(pdf, xs, ys)
    for index, header in enumerate(headers):
        _cell_text(pdf, xs[index], 8.0, widths[index], header, size=7)
    for row_index, row in enumerate(rows):
        y = 8.0 + header_h + row_index * row_h
        for col, value in enumerate(row):
            _cell_text(pdf, xs[col], y, widths[col], value, size=7)


def _nameplate_page(pdf: Drawing, rows: list[list[str]]) -> None:
    pdf.start("NAME PLATE LIST", "NP01")
    pdf.set_font("Helvetica", "B", 12 * pdf.scale)
    pdf.set_xy(pdf.sx(0), pdf.sy(0))
    pdf.cell(text="NAME PLATE LIST")
    headers = ["FUN. REF.", "NAME PLATE", "MOUNTING"]
    widths = [40, 80, 40]
    xs = [0.0]
    for width in widths:
        xs.append(xs[-1] + width)
    header_h = 10
    row_h = 10
    ys = [8.0, 8.0 + header_h]
    for _ in rows:
        ys.append(ys[-1] + row_h)
    _draw_grid(pdf, xs, ys)
    for index, header in enumerate(headers):
        _cell_text(pdf, xs[index], 8.0, widths[index], header, size=7)
    for row_index, row in enumerate(rows):
        y = 8.0 + header_h + row_index * row_h
        for col, value in enumerate(row):
            _cell_text(pdf, xs[col], y, widths[col], value, size=7)


CONN_WIDTHS = [22, 28, 28, 22, 16, 16, 18, 42, 28, 28, 22]
CONN_HEADERS_TOP = [
    "CABLE",
    "TERMINATION A",
    "",
    "",
    "LEVEL",
    "LINK",
    "TERM. NO.",
    "CROSS-REF.",
    "TERMINATION B",
    "",
    "",
]
CONN_HEADERS_SUB = ["", "PANEL", "ITEM", "PIN", "", "", "", "", "PANEL", "ITEM", "PIN"]


def _connection_page(
    pdf: Drawing,
    strip: str,
    sheet: str,
    rows: list[dict],
    links: list[tuple[str, int, int]],
) -> None:
    pdf.start(f"TERMINAL STRIP {strip}", sheet)
    pdf.set_font("Helvetica", "B", 12 * pdf.scale)
    pdf.set_xy(pdf.sx(0), pdf.sy(0))
    pdf.cell(text=f"{PANEL}  {strip}")
    pdf.set_xy(pdf.sx(0), pdf.sy(6))
    pdf.cell(text="Terminal strip")
    xs = [0.0]
    for width in CONN_WIDTHS:
        xs.append(xs[-1] + width)
    top = 14.0
    header_h = 8.0
    row_h = 9.0
    ys = [top, top + header_h, top + 2 * header_h]
    for _ in rows:
        ys.append(ys[-1] + row_h)
    _draw_grid(pdf, xs, ys)
    for index, header in enumerate(CONN_HEADERS_TOP):
        if header:
            _cell_text(pdf, xs[index], top, CONN_WIDTHS[index], header, size=6)
    for index, header in enumerate(CONN_HEADERS_SUB):
        if header:
            _cell_text(pdf, xs[index], top + header_h, CONN_WIDTHS[index], header, size=6)
    data_top = top + 2 * header_h
    for row_index, row in enumerate(rows):
        y = data_top + row_index * row_h
        values = [
            row.get("cable", ""),
            row.get("a_panel", ""),
            row.get("a_item", ""),
            row.get("a_pin", ""),
            row.get("level", ""),
            "",
            row.get("terminal", ""),
            row.get("cross_ref", ""),
            row.get("b_panel", ""),
            row.get("b_item", ""),
            row.get("b_pin", ""),
        ]
        for col, value in enumerate(values):
            if value:
                _cell_text(pdf, xs[col], y, CONN_WIDTHS[col], value, size=6)
    link_x = xs[5] + CONN_WIDTHS[5] / 2
    for kind, start, end in links:
        y1 = data_top + start * row_h + row_h / 2
        y2 = data_top + end * row_h + row_h / 2
        if kind == "bracket":
            pdf.line(pdf.sx(link_x - 2.2), pdf.sy(y1), pdf.sx(link_x + 1.4), pdf.sy(y1))
            pdf.line(pdf.sx(link_x), pdf.sy(y1), pdf.sx(link_x), pdf.sy(y2))
            pdf.line(pdf.sx(link_x - 2.2), pdf.sy(y2), pdf.sx(link_x + 1.4), pdf.sy(y2))
        else:
            pdf.line(pdf.sx(link_x), pdf.sy(y1), pdf.sx(link_x), pdf.sy(y2))
            pdf.ellipse(pdf.sx(link_x) - 1.1, pdf.sy(y1) - 1.1, 2.2, 2.2, style="F")
            pdf.ellipse(pdf.sx(link_x) - 1.1, pdf.sy(y2) - 1.1, 2.2, 2.2, style="F")


def equipment_sheet_1() -> list[list[str]]:
    return [
        [
            "K1, K2, K3",
            "Auxiliary relay\nwith test socket",
            "24 VDC coil\n4 changeover",
            "Ardent Relay,\nNorthland",
            "AR-24",
            "DIN rail",
            "3",
        ],
        ["F1(87B)", "Feeder protection relay", "Busbar differential 87B", "Veldt Instruments, Northland", "FP-87", "Flush", "1"],
        ["Q1", "Miniature circuit breaker", "6 A C-curve", "Pellameter, Northland", "MC-6C", "DIN rail", "1"],
        ["X10", "Terminal strip, 24 ways", "2.5 mm2", "Pellameter, Northland", "TS-24", "DIN rail", ""],
        ["X1 & S1", "Door switch and indicator", "24 VDC", "Ardent Relay, Northland", ".", "Door", "2"],
        ["X20 to X21", "Terminal strips", "2.5 mm2", "Pellameter, Northland", "TS-24", "DIN rail", "2"],
    ]


def equipment_sheet_2() -> list[list[str]]:
    return [
        ["X30", "Terminal strip", "2.5 mm2", "Pellameter, Northland", "TS-24", "DIN rail", ""],
        ["K4", "Auxiliary relay", "24 VDC coil", "Ardent Relay, Northland", "AR-24", "DIN rail", "2"],
        ["H1, H2", "Indicator lamps", "24 VDC", "Veldt Instruments, Northland", "IL-24", "Door", ", ,"],
    ]


def nameplate_rows() -> list[list[str]]:
    return [
        ["K1", "K1 AUX RELAY", "DIN rail"],
        ["K2", "K2 AUX RELAY", "DIN rail"],
        ["K3", "K3 AUX RELAY", "DIN rail"],
        ["F1", "F1 FEEDER RELAY", "Flush"],
        ["Q1", "Q1 MCB", "Panel door"],
        ["X1", "X1 DOOR SWITCH", "Door"],
        ["S1", "S1 INDICATOR", "Door"],
        ["H1", "H1 LAMP", "Door"],
        ["H2", "H2 LAMP", "Door"],
        ["K4", "K4 AUX RELAY", "DIN rail"],
    ]


def x10_rows() -> list[dict]:
    return [
        {"terminal": "1", "b_panel": PANEL, "b_item": "K1", "b_pin": "11", "cross_ref": f"{PANEL}/WD01.3"},
        {"terminal": "", "b_panel": PANEL, "b_item": "Q1", "b_pin": "1", "cross_ref": f"{PANEL}/WD01.3"},
        {"terminal": "2", "b_panel": PANEL, "b_item": "F1 PS", "b_pin": "2B1", "cross_ref": f"{PANEL}/WD01.4"},
        {"terminal": "3"},
        {"terminal": "4", "b_panel": PANEL, "b_item": "K2", "b_pin": "11", "cross_ref": f"{PANEL}/WD01.5"},
        {"terminal": "5", "b_panel": PANEL, "b_item": "K2", "b_pin": "14", "cross_ref": f"{PANEL}/WD01.5"},
        {"terminal": "6", "b_panel": OTHER, "b_item": "X5", "b_pin": "1", "cross_ref": f"{OTHER}/WD02.1"},
        {"terminal": "7", "b_panel": PANEL, "b_item": "X20", "b_pin": "1", "cross_ref": f"{PANEL}/WD03.2"},
        {"terminal": "8", "b_panel": PANEL, "b_item": "X20", "b_pin": "2", "cross_ref": f"{PANEL}/WD03.3"},
        {"terminal": "9", "b_panel": PANEL, "b_item": "K9", "b_pin": "11", "cross_ref": f"{PANEL}/WD01.8"},
    ]


def x20_rows() -> list[dict]:
    return [
        {"terminal": "1", "b_panel": PANEL, "b_item": "X10", "b_pin": "7", "cross_ref": f"{PANEL}/WD03.2"},
        {"terminal": "2", "b_panel": PANEL, "b_item": "X10", "b_pin": "9", "cross_ref": f"{PANEL}/WD03.3"},
        {"terminal": "3"},
        {"terminal": "3", "b_panel": PANEL, "b_item": "K4", "b_pin": "11", "cross_ref": f"{PANEL}/WD03.4"},
        {"terminal": "4", "b_panel": PANEL, "b_item": "K3", "b_pin": "11", "cross_ref": f"{PANEL}/WD03.5"},
        {"terminal": "5", "b_panel": PANEL, "b_item": "K3", "b_pin": "14", "cross_ref": f"{PANEL}/WD03.5"},
        {"terminal": "6", "b_panel": PANEL, "b_item": "X21", "b_pin": "1", "cross_ref": f"{PANEL}/WD04.1"},
        {"terminal": "7", "b_panel": PANEL, "b_item": "X10", "b_pin": "4", "cross_ref": f"{PANEL}/WD03.6"},
    ]


def x21_rows() -> list[dict]:
    return [
        {"terminal": "1", "b_panel": PANEL, "b_item": "X20", "b_pin": "6", "cross_ref": f"{PANEL}/WD04.1"},
        {"terminal": "2"},
    ]


def ground_truth_main() -> dict:
    equipment = []
    for page, rows in ((2, equipment_sheet_1()), (3, equipment_sheet_2())):
        for index, row in enumerate(rows, start=1):
            equipment.append(
                {
                    "page": page,
                    "row_index": index,
                    "fun_ref": row[0],
                    "description": " ".join(row[1].split()),
                    "specification": " ".join(row[2].split()),
                    "maker": " ".join(row[3].split()),
                    "type": row[4],
                    "mounting": row[5],
                    "quantity": row[6],
                }
            )
    connections = []
    for page, strip, rows in ((5, "X10", x10_rows()), (6, "X20", x20_rows()), (7, "X21", x21_rows())):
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
            dest_b = {
                "panel": raw.get("b_panel", ""),
                "item": raw.get("b_item", ""),
                "pin": raw.get("b_pin", ""),
            }
            spare = (not continuation) and not any(dest_b.values())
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
                    "termination_b": dest_b,
                }
            )
    wires = [
        {"strip": "X10", "terminal": "1", "item": "K1", "pin": "11", "pages": [5]},
        {"strip": "X10", "terminal": "1", "item": "Q1", "pin": "1", "pages": [5]},
        {"strip": "X10", "terminal": "2", "item": "F1 PS", "pin": "2B1", "pages": [5]},
        {"strip": "X10", "terminal": "4", "item": "K2", "pin": "11", "pages": [5]},
        {"strip": "X10", "terminal": "5", "item": "K2", "pin": "14", "pages": [5]},
        {"strip": "X10", "terminal": "6", "item": "X5", "pin": "1", "pages": [5], "other_panel": True},
        {"strip": "X10", "terminal": "7", "item": "X20", "pin": "1", "pages": [5, 6]},
        {"strip": "X10", "terminal": "8", "item": "X20", "pin": "2", "pages": [5]},
        {"strip": "X10", "terminal": "9", "item": "K9", "pin": "11", "pages": [5]},
        {"strip": "X20", "terminal": "2", "item": "X10", "pin": "9", "pages": [6]},
        {"strip": "X20", "terminal": "3", "item": "K4", "pin": "11", "pages": [6]},
        {"strip": "X20", "terminal": "4", "item": "K3", "pin": "11", "pages": [6]},
        {"strip": "X20", "terminal": "5", "item": "K3", "pin": "14", "pages": [6]},
        {"strip": "X20", "terminal": "6", "item": "X21", "pin": "1", "pages": [6, 7]},
        {"strip": "X20", "terminal": "7", "item": "X10", "pin": "4", "pages": [6]},
    ]
    return {
        "coverage": [
            {"page": 1, "kind": "other"},
            {"page": 2, "kind": "equipment_list"},
            {"page": 3, "kind": "equipment_list"},
            {"page": 4, "kind": "name_plate_list"},
            {"page": 5, "kind": "connection_table"},
            {"page": 6, "kind": "connection_table"},
            {"page": 7, "kind": "connection_table"},
            {"page": 8, "kind": "no_readable_text"},
            {"page": 9, "kind": "other"},
        ],
        "equipment_rows": equipment,
        "nameplate_rows": [
            {"page": 4, "fun_ref": row[0], "name_plate": row[1], "mounting": row[2]} for row in nameplate_rows()
        ],
        "connection_rows": connections,
        "wires": wires,
        "links": [
            {"strip": "X10", "a": "4", "b": "5", "page": 5},
            {"strip": "X20", "a": "4", "b": "5", "page": 6},
        ],
        "findings": [
            "Check page 8: the sheet has no readable text layer and needs OCR or manual reading.",
            "Check page 2: quantity for X10 is blank or malformed ('').",
            "Check page 2: type for X1 & S1 is blank or malformed ('.').",
            "Check page 3: quantity for X30 is blank or malformed ('').",
            "Check page 3: quantity 2 for K4 does not match 1 designator(s).",
            "Check page 3: quantity for H1, H2 is blank or malformed (', ,').",
            "Check pages 2, 4: mounting for Q1 differs between the equipment list (DIN rail) and the name plate list (Panel door).",
            "Check pages 5: designator K9 appears in a connection table and was not found on the equipment list.",
            "Check the equipment list: terminal strip X30 has no connection table in this drawing set.",
            "Check page 6: terminal number 3 on strip X20 appears more than once.",
            "Check pages 5 and 6: X10 terminal 8 and X20 terminal 2 do not list each other as destinations.",
            "Check pages 6 and 5: X20 terminal 2 and X10 terminal 9 do not list each other as destinations.",
            "Check pages 6 and 5: X20 terminal 7 and X10 terminal 4 do not list each other as destinations.",
        ],
        "designators": [
            "K1",
            "K2",
            "K3",
            "F1",
            "Q1",
            "X10",
            "X1",
            "S1",
            "X20",
            "X21",
            "X30",
            "K4",
            "H1",
            "H2",
        ],
    }


def build_main(path: Path, scale: float = 1.0, origin: tuple[float, float] = (18.0, 18.0)) -> Path:
    pdf = Drawing(scale=scale, origin=origin)
    pdf.start("COVER", "CV01")
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_xy(30, 40)
    pdf.cell(text=PROJECT)
    pdf.set_xy(30, 50)
    pdf.set_font("Helvetica", size=12)
    pdf.cell(text=f"Drawing set for panel {PANEL}")
    pdf.set_xy(30, 58)
    pdf.cell(text="Stand-in sheets for offline table extraction")
    _equipment_page(pdf, "EL01", equipment_sheet_1(), "EQUIPMENT LIST")
    _equipment_page(pdf, "EL02", equipment_sheet_2(), "EQUIPMENT LIST")
    _nameplate_page(pdf, nameplate_rows())
    _connection_page(pdf, "X10", "CT10", x10_rows(), [("bracket", 4, 5)])
    _connection_page(pdf, "X20", "CT20", x20_rows(), [("bar", 4, 5)])
    _connection_page(pdf, "X21", "CT21", x21_rows(), [])
    pdf.add_page()
    pdf.rect(8, 8, 404, 281)
    pdf.line(20, 20, 400, 20)
    pdf.line(20, 20, 20, 270)
    pdf.start("CIRCUIT DIAGRAM", "WD01")
    pdf.set_font("Helvetica", size=11)
    pdf.set_xy(30, 40)
    pdf.cell(text="Circuit diagram WD01. Direct device wiring is drawn here and is not tabulated.")
    pdf.set_xy(30, 50)
    pdf.cell(text="K1 coil between control rails. Tracing this sheet is out of scope.")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(path)
    return path


def build_shifted(path: Path) -> Path:
    return build_main(path, scale=0.82, origin=(36.0, 28.0))


def build_two_unparseable(path: Path) -> Path:
    pdf = Drawing()
    for sheet in ("EL98", "EL99"):
        pdf.start("EQUIPMENT LIST", sheet)
        pdf.set_font("Helvetica", size=11)
        pdf.set_xy(30, 40)
        pdf.cell(text="FUN. REF.  DESCRIPTION  SPECIFICATION  MAKE, COUNTRY  TYPE  MOUNTING  QTY./PANEL")
        pdf.set_xy(30, 50)
        pdf.cell(text="K1  Auxiliary relay  24 VDC  Ardent Relay  AR-24  DIN rail  1")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(path)
    return path


def build_unparseable(path: Path) -> Path:
    pdf = Drawing()
    pdf.start("EQUIPMENT LIST", "EL99")
    pdf.set_font("Helvetica", size=11)
    pdf.set_xy(30, 40)
    pdf.cell(text="FUN. REF.  DESCRIPTION  SPECIFICATION  MAKE, COUNTRY  TYPE  MOUNTING  QTY./PANEL")
    pdf.set_xy(30, 50)
    pdf.cell(text="K1  Auxiliary relay  24 VDC  Ardent Relay  AR-24  DIN rail  1")
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(path)
    return path


def shifted_ground_truth() -> dict:
    truth = ground_truth_main()
    truth["layout"] = "shifted"
    return truth


def write_bundle(out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "main": build_main(out_dir / "example_panel.pdf"),
        "shifted": build_shifted(out_dir / "example_panel_shifted.pdf"),
        "unparseable": build_unparseable(out_dir / "example_panel_unparseable.pdf"),
    }
    (out_dir / "ground_truth_main.json").write_text(
        json.dumps(ground_truth_main(), indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "panel.yaml").write_text(
        "\n".join(
            [
                f"panel_name: {PROJECT}",
                "revision: A",
                f"project: {PROJECT}",
                f'panel_ref: "{PANEL}"',
                "continuity_limit_ohm: 1.0",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Write synthetic panel drawing PDFs.")
    parser.add_argument("--out", type=Path, default=Path("tests/fixtures/standin_panel"))
    args = parser.parse_args()
    paths = write_bundle(args.out)
    for name, path in paths.items():
        print(f"Wrote {name}: {path}")


if __name__ == "__main__":
    main()
