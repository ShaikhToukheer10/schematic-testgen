"""Blank template and the sample sheet filled from the answer key."""

from __future__ import annotations

import re
from pathlib import Path

from openpyxl import load_workbook

from testgen.bomload import load_bom
from testgen.exporter.fill_sheet import fill_workbook
from testgen.exporter.wording import COLUMNS, SECTION_ORDER, format_limit, sheet_section
from testgen.ir.load import load_solver_ir

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "technician_test_sheet.xlsx"
SAMPLE = ROOT / "templates" / "sample_filled_test_sheet.xlsx"


def _rows(path: Path):
    sheet = load_workbook(path)["Test Sheet"]
    rows = []
    for row in range(1, sheet.max_row + 1):
        rows.append([sheet.cell(row, column).value for column in range(1, 11)])
    return sheet, rows


def test_template_has_headers_and_no_measurements():
    _sheet, rows = _rows(TEMPLATE)
    flat = [cell for row in rows for cell in row if isinstance(cell, str)]
    for section in SECTION_ORDER:
        assert section in flat
    assert COLUMNS[0] in flat
    assert "Expected Min" in flat
    assert "If Fail Check" in flat
    assert "Board name" in flat
    assert "Sign-off" in flat
    assert "23.20 V" not in flat
    assert not any(cell == 1 for row in rows for cell in row)


def test_sample_sheet_matches_the_answer_key():
    sheet, rows = _rows(SAMPLE)
    assert sheet["B2"].value == "24V Industrial Control Interface"
    assert sheet["D2"].value == "A"
    assert sheet["B3"].value is None
    assert sheet["B4"].value is None
    ir = load_solver_ir(ROOT / "reference_board" / "expected_ir.json")
    steps = [row for row in rows if isinstance(row[0], int)]
    assert [row[0] for row in steps] == list(range(1, 25))
    expected_rows = []
    for section in SECTION_ORDER:
        for node in sorted(ir.nodes, key=lambda item: item.sequence):
            if sheet_section(node) == section:
                expected_rows.append(node)
    assert len(steps) == len(expected_rows)
    bom_refs = set(load_bom(ROOT / "reference_board" / "reference_board_bom.csv")["Reference"])
    for row, node in zip(steps, expected_rows, strict=True):
        assert row[1] == f"{node.test_point} ({node.net_name})"
        assert row[5] == format_limit(node.expected.min, node.expected.unit)
        assert row[6] == format_limit(node.expected.max, node.expected.unit)
        assert row[7] is None
        assert row[8] is None
        assert node.test_point in row[4]
        for refdes in re.findall(r"\b(?:TP|U|R|C|D|Q|L|F|J)\d+\b", row[9] or ""):
            assert refdes in bom_refs
    assert any(row[5] == "1.53 V" and row[6] == "1.60 V" for row in steps)
    assert any(row[5] == "4.85 V" and row[6] == "5.15 V" for row in steps)
    assert any(row[6] == "50 mVpp" for row in steps)


def test_fill_is_deterministic(tmp_path: Path):
    first = tmp_path / "a.xlsx"
    second = tmp_path / "b.xlsx"
    ir_path = ROOT / "reference_board" / "expected_ir.json"
    ir = load_solver_ir(ir_path)
    fill_workbook(ir, TEMPLATE, first)
    fill_workbook(ir, TEMPLATE, second)
    assert _rows(first)[1] == _rows(second)[1]
    assert _rows(first)[1] == _rows(SAMPLE)[1]
