"""Write the panel technician pack as JSON, Excel, and PDF."""

from __future__ import annotations

import json
from pathlib import Path

from fpdf import FPDF
from jsonschema import Draft202012Validator
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.page import PageMargins

from testgen.panel.models import PanelPack

NAVY = "1F4E79"
YELLOW = PatternFill("solid", fgColor="FFF2CC")
ZEBRA = PatternFill("solid", fgColor="F7F9FB")
HEADER = PatternFill("solid", fgColor="D6DCE4")
THIN = Border(
    left=Side(style="thin", color="D0D5DD"),
    right=Side(style="thin", color="D0D5DD"),
    top=Side(style="thin", color="D0D5DD"),
    bottom=Side(style="thin", color="D0D5DD"),
)
WRAP = Alignment(wrap_text=True, vertical="center")
BODY = Font(name="Calibri", size=11)


def schema_path() -> Path:
    here = Path(__file__).resolve()
    for candidate in here.parents:
        path = candidate / "schemas" / "panel_pack.schema.json"
        if path.is_file():
            return path
    raise FileNotFoundError("schemas/panel_pack.schema.json")


def validate_pack(payload: dict) -> None:
    schema = json.loads(schema_path().read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(payload)


def write_json(pack: PanelPack, path: Path) -> None:
    payload = pack.model_dump(mode="json")
    validate_pack(payload)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def write_workbook(pack: PanelPack, path: Path) -> None:
    book = Workbook()
    cover = book.active
    cover.title = "Cover"
    _write_cover(cover, pack)
    _write_parts(book.create_sheet("Parts check"), pack)
    _write_wiring(book.create_sheet("Wiring check"), pack, pack.wiring_checks, "Wiring check")
    _write_wiring(
        book.create_sheet("Other panel"),
        pack,
        pack.other_panel_checks,
        "Other panel — not testable inside this panel alone",
    )
    _write_findings(book.create_sheet("Findings"), pack)
    _write_coverage(book.create_sheet("Coverage"), pack)
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)


def write_pdf(pack: PanelPack, path: Path) -> None:
    document = FPDF(orientation="L", format="A4")
    document.set_auto_page_break(auto=True, margin=12)
    document.add_page()
    document.set_font("Helvetica", "B", 16)
    document.cell(text=f"{pack.metadata.panel_name}  rev {pack.metadata.revision}")
    document.ln(8)
    document.set_font("Helvetica", size=10)
    document.cell(text="Technician: ________    Date: ________    Sign-off: ________")
    document.ln(6)
    document.multi_cell(
        document.epw,
        5,
        text=f"Panel ref {pack.metadata.panel_ref or 'to be confirmed'}",
        align="L",
    )
    document.ln(2)
    for note in pack.notes:
        document.set_x(document.l_margin)
        document.multi_cell(document.epw, 4, text=note, align="L")
    document.ln(2)
    document.set_font("Helvetica", "B", 12)
    document.cell(text="Coverage")
    document.ln(6)
    document.set_font("Helvetica", size=9)
    for page in pack.coverage:
        document.set_x(document.l_margin)
        document.multi_cell(
            document.epw,
            4,
            text=f"Page {page.page}: {page.kind.replace('_', ' ')}. {page.note}",
            align="L",
        )
    _pdf_section(document, "Phase 1 - Parts check", pack)
    for check in pack.parts_checks:
        _keep_with_heading(document, 22)
        document.set_x(document.l_margin)
        document.set_font("Helvetica", "B", 9)
        document.multi_cell(
            document.epw,
            5,
            text=f"{check.sequence}. {check.designator}    page {check.page}    source {check.source_fun_ref}",
            align="L",
        )
        document.set_font("Helvetica", size=9)
        document.set_x(document.l_margin)
        document.multi_cell(
            document.epw,
            4,
            text=(
                f"Description: {check.description}. Specification: {check.specification}. "
                f"Maker: {check.maker}. Type: {check.type}. Mounting: {check.mounting}. "
                f"Quantity: {check.quantity}."
            ),
            align="L",
        )
        if check.quantity_note:
            document.set_x(document.l_margin)
            document.multi_cell(document.epw, 4, text=check.quantity_note, align="L")
        if check.flags:
            document.set_x(document.l_margin)
            document.multi_cell(document.epw, 4, text="Flags: " + "; ".join(check.flags), align="L")
        document.set_x(document.l_margin)
        document.multi_cell(
            document.epw,
            4,
            text="Result: Ok / Missing / Mismatch     As mounted: ________     Remarks: ________",
            align="L",
        )
        document.ln(1)
    _pdf_section(document, "Phase 2 - Wiring check (all power off)", pack)
    document.set_font("Helvetica", size=9)
    document.set_x(document.l_margin)
    document.multi_cell(document.epw, 4, text=pack.metadata.continuity_limit_text, align="L")
    for check in pack.wiring_checks:
        _pdf_wire(document, check)
    _pdf_section(document, "Other panel destinations - not testable inside this panel alone", pack)
    if not pack.other_panel_checks:
        document.set_font("Helvetica", size=9)
        document.multi_cell(document.epw, 4, text="None.", align="L")
    for check in pack.other_panel_checks:
        _pdf_wire(document, check)
    _pdf_section(document, "Findings for the reviewer", pack)
    document.set_font("Helvetica", size=9)
    if not pack.findings:
        document.multi_cell(document.epw, 4, text="None.", align="L")
    for finding in pack.findings:
        document.set_x(document.l_margin)
        document.multi_cell(document.epw, 4, text=finding.text, align="L")
    path.parent.mkdir(parents=True, exist_ok=True)
    document.output(Path(path))


def _keep_with_heading(document: FPDF, needed: float) -> None:
    if document.get_y() + needed > document.page_break_trigger:
        document.add_page()


def _pdf_section(document: FPDF, title: str, pack: PanelPack) -> None:
    _keep_with_heading(document, 28)
    document.ln(3)
    document.set_font("Helvetica", "B", 12)
    document.set_x(document.l_margin)
    document.cell(text=title)
    document.ln(6)


def _pdf_wire(document: FPDF, check) -> None:
    pages = ", ".join(str(page) for page in check.pages)
    refs = ", ".join(check.cross_refs) if check.cross_refs else "none"
    _keep_with_heading(document, 18)
    document.set_x(document.l_margin)
    document.set_font("Helvetica", "B", 9)
    document.multi_cell(
        document.epw,
        5,
        text=f"{check.sequence}. {check.kind}: {check.probe_a.label}  <->  {check.probe_b.label}",
        align="L",
    )
    document.set_font("Helvetica", size=9)
    document.set_x(document.l_margin)
    document.multi_cell(
        document.epw,
        4,
        text=f"{check.instruction} Pages {pages}. Cross-ref {refs}. {check.limit_text}.",
        align="L",
    )
    document.set_x(document.l_margin)
    document.multi_cell(
        document.epw,
        4,
        text="Reading: ________    Result: Pass / Fail    Remarks: ________",
        align="L",
    )
    document.ln(1)


def _write_cover(sheet, pack: PanelPack) -> None:
    sheet["A1"] = "Panel Technician Pack"
    sheet["A1"].font = Font(name="Calibri", size=18, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor=NAVY)
    sheet.merge_cells("A1:F1")
    labels = [
        ("A2", "Panel name", "B2", pack.metadata.panel_name),
        ("A3", "Revision", "B3", pack.metadata.revision),
        ("A4", "Panel ref", "B4", pack.metadata.panel_ref or "to be confirmed"),
        ("A5", "Technician", "B5", None),
        ("A6", "Date", "B6", None),
        ("A7", "Sign-off", "B7", None),
        ("A8", "Continuity limit", "B8", pack.metadata.continuity_limit_text),
        ("A9", "Complete pack", "B9", "yes" if pack.metadata.complete else "no"),
    ]
    for label_cell, label, value_cell, value in labels:
        sheet[label_cell] = label
        sheet[label_cell].font = Font(name="Calibri", bold=True, color=NAVY)
        sheet[value_cell] = value
        if value_cell in {"B5", "B6", "B7"}:
            sheet[value_cell].fill = YELLOW
            sheet[value_cell].border = THIN
    sheet["A11"] = "Notes"
    sheet["A11"].font = Font(name="Calibri", bold=True)
    for index, note in enumerate(pack.notes, start=12):
        sheet.cell(index, 1, note)
        sheet.merge_cells(start_row=index, start_column=1, end_row=index, end_column=6)
    sheet.column_dimensions["A"].width = 22
    sheet.column_dimensions["B"].width = 70
    _page_setup(sheet)


def _write_parts(sheet, pack: PanelPack) -> None:
    headers = [
        "Step",
        "Designator",
        "Page",
        "Source row",
        "Description",
        "Specification",
        "Maker",
        "Type",
        "Mounting",
        "Quantity",
        "Quantity note",
        "Flags",
        "Result",
        "As mounted",
        "Remarks",
    ]
    _header_row(sheet, headers)
    validation = DataValidation(type="list", formula1='"Ok,Missing,Mismatch"', allow_blank=True)
    sheet.add_data_validation(validation)
    for check in pack.parts_checks:
        row = check.sequence + 1
        values = [
            check.sequence,
            check.designator,
            check.page,
            check.source_fun_ref,
            check.description,
            check.specification,
            check.maker,
            check.type,
            check.mounting,
            check.quantity,
            check.quantity_note or "",
            "; ".join(check.flags),
            None,
            None,
            None,
        ]
        _body_row(sheet, row, values, yellow={13, 14, 15})
        validation.add(sheet.cell(row, 13))
    _widths(sheet, [8, 16, 8, 16, 28, 24, 22, 14, 14, 12, 36, 36, 12, 16, 20])
    _page_setup(sheet)


def _write_wiring(sheet, pack: PanelPack, checks, title: str) -> None:
    sheet["A1"] = title
    sheet["A1"].font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor=NAVY)
    sheet.merge_cells("A1:L1")
    headers = [
        "Step",
        "Kind",
        "Probe A",
        "Probe B",
        "Pages",
        "Cross-ref",
        "Instruction",
        "Limit",
        "Reading",
        "Result",
        "Remarks",
        "Other panel",
    ]
    for column, heading in enumerate(headers, start=1):
        cell = sheet.cell(2, column, heading)
        cell.font = Font(name="Calibri", bold=True)
        cell.fill = HEADER
        cell.alignment = WRAP
        cell.border = THIN
    validation = DataValidation(type="list", formula1='"Pass,Fail"', allow_blank=True)
    sheet.add_data_validation(validation)
    for offset, check in enumerate(checks):
        row = 3 + offset
        values = [
            check.sequence,
            check.kind,
            check.probe_a.label,
            check.probe_b.label,
            ", ".join(str(page) for page in check.pages),
            ", ".join(check.cross_refs),
            check.instruction,
            check.limit_text,
            None,
            None,
            None,
            "yes" if check.other_panel else "no",
        ]
        _body_row(sheet, row, values, yellow={9, 10, 11})
        validation.add(sheet.cell(row, 10))
    _widths(sheet, [8, 10, 32, 32, 12, 24, 55, 36, 12, 12, 20, 12])
    _page_setup(sheet)


def _write_findings(sheet, pack: PanelPack) -> None:
    _header_row(sheet, ["Id", "Pages", "Finding"])
    for index, finding in enumerate(pack.findings, start=2):
        _body_row(
            sheet,
            index,
            [finding.id, ", ".join(str(page) for page in finding.pages), finding.text],
            yellow=set(),
        )
    _widths(sheet, [14, 16, 110])
    _page_setup(sheet)


def _write_coverage(sheet, pack: PanelPack) -> None:
    _header_row(sheet, ["Page", "Kind", "Readable text", "Note"])
    for index, page in enumerate(pack.coverage, start=2):
        _body_row(
            sheet,
            index,
            [page.page, page.kind, "yes" if page.readable_text else "no", page.note],
            yellow=set(),
        )
    _widths(sheet, [10, 22, 16, 90])
    _page_setup(sheet)


def _header_row(sheet, headers: list[str]) -> None:
    for column, heading in enumerate(headers, start=1):
        cell = sheet.cell(1, column, heading)
        cell.font = Font(name="Calibri", bold=True)
        cell.fill = HEADER
        cell.alignment = WRAP
        cell.border = THIN


def _body_row(sheet, row: int, values: list, yellow: set[int]) -> None:
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row, column, value)
        cell.font = BODY
        cell.alignment = WRAP
        cell.border = THIN
        cell.fill = YELLOW if column in yellow else ZEBRA
    sheet.row_dimensions[row].height = 36


def _widths(sheet, widths: list[int]) -> None:
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def _page_setup(sheet) -> None:
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_margins = PageMargins(left=0.4, right=0.4, top=0.6, bottom=0.6)
    sheet.oddFooter.center.text = "schematic-testgen panel  |  Page &P of &N"
    sheet.freeze_panes = "A2"
    sheet.sheet_view.showGridLines = False
