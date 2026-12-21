"""Build the blank technician workbook.

The filled sheet is produced by testgen-fill-sheet, which inserts rows under
the section headers this file creates.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.page import PageMargins

from testgen.exporter.wording import COLUMNS, SECTION_NOTES, SECTION_ORDER

NAVY = "1F4E79"
SECTION_FILLS = {
    "Power-Off Safety": "7A3E12",
    "Power-On Rails": "1B6B3A",
    "Signal & Functional": "1F4E79",
}
HEADER_FILL = "D6DCE4"
BLANK_FILL = "FFF8E8"
THIN = Border(
    left=Side(style="thin", color="B0B7C3"),
    right=Side(style="thin", color="B0B7C3"),
    top=Side(style="thin", color="B0B7C3"),
    bottom=Side(style="thin", color="B0B7C3"),
)
WRAP = Alignment(wrap_text=True, vertical="center")


def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def build_template() -> Workbook:
    book = Workbook()
    sheet = book.active
    sheet.title = "Test Sheet"

    sheet.merge_cells("A1:J1")
    title = sheet["A1"]
    title.value = "Technician Test Sheet"
    title.font = Font(name="Calibri", size=18, bold=True, color="FFFFFF")
    title.fill = _fill(NAVY)
    title.alignment = Alignment(vertical="center", horizontal="left")
    sheet.row_dimensions[1].height = 28

    labels = {
        "A2": "Board name",
        "C2": "Revision",
        "A3": "Technician",
        "C3": "Date",
        "A4": "Sign-off",
    }
    blanks = ("B2", "D2", "B3", "D3", "B4")
    for cell, text in labels.items():
        sheet[cell].value = text
        sheet[cell].font = Font(name="Calibri", bold=True, color=NAVY)
        sheet[cell].alignment = Alignment(vertical="center")
    for cell in blanks:
        sheet[cell].fill = _fill(BLANK_FILL)
        sheet[cell].border = THIN
        sheet[cell].font = Font(name="Calibri", size=12)
    sheet.merge_cells("B4:D4")
    sheet.merge_cells("E2:J4")
    note = sheet["E2"]
    note.value = (
        "Yellow cells are for the measured value and the pass or fail mark. "
        "Do not change the expected numbers. Black meter lead stays on the board ground reference "
        "unless a step says otherwise."
    )
    note.alignment = WRAP
    note.font = Font(name="Calibri", size=11, italic=True, color="333333")

    row = 6
    for section in SECTION_ORDER:
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=10)
        banner = sheet.cell(row, 1, section)
        banner.font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
        banner.fill = _fill(SECTION_FILLS[section])
        banner.alignment = Alignment(vertical="center")
        sheet.row_dimensions[row].height = 22
        row += 1
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=10)
        blurb = sheet.cell(row, 1, SECTION_NOTES[section])
        blurb.font = Font(name="Calibri", size=11, italic=True)
        blurb.alignment = WRAP
        sheet.row_dimensions[row].height = 32
        row += 1
        for column, heading in enumerate(COLUMNS, start=1):
            cell = sheet.cell(row, column, heading)
            cell.font = Font(name="Calibri", bold=True, color="1A1A1A")
            cell.fill = _fill(HEADER_FILL)
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
            cell.border = THIN
        sheet.row_dimensions[row].height = 30
        sheet.auto_filter.ref = None
        row += 1

    widths = {
        "A": 14,
        "B": 28,
        "C": 36,
        "D": 42,
        "E": 55,
        "F": 16,
        "G": 16,
        "H": 18,
        "I": 14,
        "J": 48,
    }
    for letter, width in widths.items():
        sheet.column_dimensions[letter].width = width

    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_margins = PageMargins(left=0.4, right=0.4, top=0.6, bottom=0.6, header=0.2, footer=0.2)
    sheet.oddFooter.center.text = "schematic-testgen  |  Page &P of &N"
    sheet.freeze_panes = "A6"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 110
    sheet.print_title_rows = "1:5"
    sheet.page_setup.horizontalCentered = True
    return book


def default_template_path(root: Path | None = None) -> Path:
    start = Path.cwd() if root is None else root
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "templates").is_dir():
            return candidate / "templates" / "technician_test_sheet.xlsx"
    return Path("templates") / "technician_test_sheet.xlsx"


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the blank technician test-sheet template.")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    destination = args.output if args.output is not None else default_template_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    build_template().save(destination)
    print(f"Wrote {destination}")


if __name__ == "__main__":
    main()
