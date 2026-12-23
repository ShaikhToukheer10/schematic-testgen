"""Fill the technician template from a solver IR file.

The wording is fixed template text. Phase 1 does not call an LLM.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from testgen.exporter.wording import (
    COLUMNS,
    SECTION_ORDER,
    fail_text,
    direct_feedback_caution,
    format_limit,
    ground_reference,
    instrument_setting,
    instruction,
    probe_target,
    section_notes,
    sheet_section,
    stimulus_text,
)
from testgen.ir.load import load_solver_ir
from testgen.ir.models import Node, SolverIR

YELLOW = PatternFill("solid", fgColor="FFF2CC")
ZEBRA = PatternFill("solid", fgColor="F7F9FB")
THIN = Border(
    left=Side(style="thin", color="D0D5DD"),
    right=Side(style="thin", color="D0D5DD"),
    top=Side(style="thin", color="D0D5DD"),
    bottom=Side(style="thin", color="D0D5DD"),
)
BODY = Font(name="Calibri", size=11)
WRAP = Alignment(wrap_text=True, vertical="center")


def _repo_root() -> Path:
    start = Path.cwd()
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "reference_board").is_dir():
            return candidate
    raise SystemExit("Run this from the repository, or pass --ir, --template, and --output.")


def nodes_by_section(ir: SolverIR) -> dict[str, list[Node]]:
    grouped = {name: [] for name in SECTION_ORDER}
    for node in sorted(ir.nodes, key=lambda item: item.sequence):
        grouped[sheet_section(node)].append(node)
    return grouped


def _section_header_rows(sheet) -> dict[str, int]:
    """Map a section title to the row that holds the column headings."""

    found: dict[str, int] = {}
    for row in range(1, sheet.max_row + 1):
        value = sheet.cell(row, 1).value
        if value in SECTION_ORDER:
            header = row + 2
            if sheet.cell(header, 1).value != COLUMNS[0]:
                raise ValueError(f"Column header missing under {value}")
            found[str(value)] = header
    missing = [name for name in SECTION_ORDER if name not in found]
    if missing:
        raise ValueError(f"Template is missing sections: {', '.join(missing)}")
    return found


def _write_node(
    sheet,
    row: int,
    step: int,
    node: Node,
    instructions: dict[str, str] | None = None,
    ir: SolverIR | None = None,
) -> None:
    step_text = (instructions or {}).get(node.id) or instruction(node, ir)
    caution = direct_feedback_caution(node)
    if caution and caution not in step_text:
        step_text = f"{step_text} {caution}"
    values = [
        step,
        probe_target(node),
        instrument_setting(node),
        stimulus_text(node, ir),
        step_text,
        "needs rule/datasheet" if node.expected is None else format_limit(node.expected.min, node.expected.unit),
        "needs rule/datasheet" if node.expected is None else format_limit(node.expected.max, node.expected.unit),
        None,
        None,
        fail_text(node),
    ]
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row, column, value)
        cell.font = BODY
        cell.alignment = WRAP
        cell.border = THIN
        cell.fill = YELLOW if column in {8, 9} else ZEBRA
    sheet.row_dimensions[row].height = 72 if caution else 48


def _unmerge_all(sheet) -> None:
    """insert_rows does not keep merged ranges aligned, so drop them first."""

    for merged in list(sheet.merged_cells.ranges):
        sheet.unmerge_cells(str(merged))


def _remerge_layout(sheet) -> None:
    sheet.merge_cells("A1:J1")
    sheet.merge_cells("B4:D4")
    sheet.merge_cells("E2:J4")
    for row in range(1, sheet.max_row + 1):
        value = sheet.cell(row, 1).value
        if value in SECTION_ORDER:
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=10)
            sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=10)


def _apply_section_notes(sheet, ir: SolverIR) -> None:
    notes = section_notes(ir)
    for row in range(1, sheet.max_row + 1):
        value = sheet.cell(row, 1).value
        if value in notes:
            sheet.cell(row + 1, 1).value = notes[value]


def fill_workbook(
    ir: SolverIR,
    template_path: Path,
    output_path: Path,
    instructions: dict[str, str] | None = None,
) -> None:
    book = load_workbook(template_path)
    sheet = book["Test Sheet"]
    _unmerge_all(sheet)
    _apply_section_notes(sheet, ir)
    headers = _section_header_rows(sheet)
    grouped = nodes_by_section(ir)

    numbered: list[tuple[str, list[tuple[int, Node]]]] = []
    step = 1
    for section in SECTION_ORDER:
        pairs: list[tuple[int, Node]] = []
        for node in grouped[section]:
            pairs.append((step, node))
            step += 1
        numbered.append((section, pairs))

    validation = DataValidation(type="list", formula1='"Pass,Fail"', allow_blank=True)
    validation.error = "Enter Pass or Fail"
    validation.errorTitle = "Pass/Fail"
    validation.prompt = "Pass or Fail"
    validation.promptTitle = "Result"
    sheet.add_data_validation(validation)

    for section, pairs in reversed(numbered):
        header_row = headers[section]
        count = len(pairs)
        if count == 0:
            continue
        sheet.insert_rows(header_row + 1, count)
        for offset, (step_no, node) in enumerate(pairs):
            row = header_row + 1 + offset
            _write_node(sheet, row, step_no, node, instructions, ir)
            validation.add(sheet.cell(row, 9))

    _remerge_layout(sheet)
    sheet["B2"] = ir.metadata.board_name
    sheet["D2"] = ir.metadata.revision
    sheet["B3"] = None
    sheet["D3"] = None
    sheet["B4"] = None
    sheet["E2"] = (
        "Yellow cells are for the measured value and the pass or fail mark. "
        "Do not change the expected numbers. Black meter lead stays on "
        f"{ground_reference(ir)} (ground) unless a step says otherwise."
    )
    sheet.auto_filter.ref = None
    # Keep a stable print area after the insert.
    sheet.print_area = f"A1:{get_column_letter(10)}{sheet.max_row}"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    book.save(output_path)


def main() -> None:
    root = None
    parser = argparse.ArgumentParser(description="Fill the technician sheet from a solver IR JSON file.")
    parser.add_argument("--ir", type=Path, default=None)
    parser.add_argument("--template", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    if args.ir is None or args.template is None or args.output is None:
        root = _repo_root()
    ir_path = args.ir or (root / "reference_board" / "expected_ir.json")
    template_path = args.template or (root / "templates" / "technician_test_sheet.xlsx")
    output_path = args.output or (root / "templates" / "sample_filled_test_sheet.xlsx")
    fill_workbook(load_solver_ir(ir_path), template_path, output_path)
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
