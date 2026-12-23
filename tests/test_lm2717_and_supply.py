"""LM2717 versus LM2717-ADJ limits, and supply-window input-range warnings."""

from __future__ import annotations

import json
import re
import zlib
from pathlib import Path

import jsonschema
import pytest
from openpyxl import load_workbook

from testgen.exporter.wording import direct_feedback_caution, instruction, section_notes
from testgen.ir.load import load_solver_ir
from testgen.parse.board_config import load_board_config
from testgen.parse.schematic import BoardGraph, Component, PinInfo
from testgen.parse.values import parse_value
from testgen.pipeline import run_pipeline
from testgen.power.rules import lm2717_variant, match_regulator_channels
from testgen.solve.engine import derive_ir

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT / "tests" / "fixtures" / "standin_dual_buck"
FIXED = ROOT / "tests" / "fixtures" / "standin_dual_buck_fixed"
SCHEMA = json.loads((ROOT / "schemas" / "solver_ir.schema.json").read_text(encoding="utf-8"))


def _component(
    ref: str,
    value: str,
    pins: list[tuple[str, str, str]],
    *,
    manufacturer_part: str = "",
    description: str | None = None,
    tolerance: str | None = "1%",
) -> Component:
    return Component(
        ref=ref,
        value=value,
        parsed=parse_value(value),
        footprint="",
        description=description if description is not None else value,
        tolerance=tolerance,
        pins=[PinInfo(number, name, net) for number, name, net in pins],
        manufacturer_part=manufacturer_part,
    )


def _graph(*components: Component) -> BoardGraph:
    pin_nets = {(component.ref, pin.number): pin.net for component in components for pin in component.pins}
    return BoardGraph(
        components={component.ref: component for component in components},
        pin_nets=pin_nets,
        source="unit",
        eda="easyeda",
        raw_nets=tuple(sorted({pin.net for component in components for pin in component.pins})),
    )


def _write_config(
    tmp_path: Path,
    *,
    voltage: float = 12.0,
    tolerance: float = 2.0,
    regulator_tolerance: float | None = None,
    name: str = "board.yaml",
) -> Path:
    path = tmp_path / name
    extra = ""
    if regulator_tolerance is not None:
        extra = f"regulator_tolerance_percent: {regulator_tolerance}\n"
    path.write_text(
        "board_name: Unit\n"
        "revision: A\n"
        "project: unit\n"
        "resistor_tolerance_percent: 1\n"
        f"{extra}"
        "inputs:\n"
        "  - id: vin\n"
        "    connector: J1\n"
        f"    nominal_voltage_v: {voltage}\n"
        f"    tolerance_percent: {tolerance}\n",
        encoding="utf-8",
    )
    return path


def _pdf_text(path: Path) -> str:
    data = path.read_bytes()
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        raw = match.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        chunks.append(raw.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


def _xlsx_text(path: Path) -> str:
    sheet = load_workbook(path)["Test Sheet"]
    return "\n".join(
        str(sheet.cell(row, column).value or "")
        for row in range(1, sheet.max_row + 1)
        for column in range(1, 11)
    )


def _lm2717_pins() -> list[tuple[str, str, str]]:
    return [
        ("1", "VIN", "NET_VIN"),
        ("2", "GND", "GND"),
        ("3", "FB1", "NET_FB1"),
        ("4", "SW1", "NET_SW1"),
        ("5", "FB2", "NET_FB2"),
        ("6", "SW2", "NET_SW2"),
    ]


@pytest.mark.parametrize(
    ("value", "mpn", "expected"),
    [
        ("LM2717-ADJ", "", "adj"),
        ("LM2717MT-ADJ/NOPB", "", "adj"),
        ("LM2717MTX-ADJ/NOPB", "", "adj"),
        ("TI LM2717MT-ADJ", "", "adj"),
        ("LM2717", "LM2717MT-ADJ/NOPB", "ambiguous"),
        ("LM2717MT/NOPB", "", "fixed"),
        ("LM2717MTX/NOPB", "", "fixed"),
        ("LM2717", "", "fixed"),
        ("Dual buck", "LM2717MT/NOPB", "fixed"),
        ("LM2717-ADJ", "LM2717MT/NOPB", "ambiguous"),
        ("LM2717MT/NOPB", "LM2717MT-ADJ/NOPB", "ambiguous"),
    ],
)
def test_lm2717_marking_recognition(value: str, mpn: str, expected: str):
    component = _component("U1", value, _lm2717_pins(), manufacturer_part=mpn)
    assert lm2717_variant(component) == expected
    channels = match_regulator_channels(component)
    if expected == "adj":
        assert [rule.name for rule in channels] == ["LM2717-ADJ", "LM2717-ADJ"]
        assert channels[0].vref == pytest.approx(1.258)
        assert channels[0].vref_min == pytest.approx(1.236)
    elif expected == "fixed":
        assert [rule.name for rule in channels] == ["LM2717", "LM2717"]
        assert channels[0].fixed_voltage == pytest.approx(3.3)
        assert channels[1].vref == pytest.approx(1.267)
        assert channels[0].vref_min is None
        assert channels[1].vref_max is None
    else:
        assert channels == ()


def test_fixed_lm2717_solves_with_fb1_tied_to_output(tmp_path: Path):
    out = tmp_path / "out"
    run_pipeline(
        FIXED / "dual_buck_fixed.epru",
        FIXED / "bom_dual_buck_fixed.xlsx",
        FIXED / "board.yaml",
        out,
        eda="auto",
    )
    ir = load_solver_ir(out / "solver_ir.json")
    jsonschema.Draft202012Validator(SCHEMA).validate(json.loads((out / "solver_ir.json").read_text(encoding="utf-8")))
    vout1 = next(node for node in ir.nodes if node.net_name == "NET_VOUT1" and node.measurement_type == "dc_voltage")
    vout2 = next(node for node in ir.nodes if node.net_name == "NET_VOUT2" and node.measurement_type == "dc_voltage")
    fb2 = next(node for node in ir.nodes if node.net_name == "NET_FB2" and node.measurement_type == "dc_voltage")
    assert vout1.expected is not None
    assert vout1.expected.typ == pytest.approx(3.3)
    assert vout1.expected.min == pytest.approx(3.3 * 0.98)
    assert vout1.expected.max == pytest.approx(3.3 * 1.02)
    assert "regulator_tolerance_percent" in vout1.derivation_note
    assert "not from the datasheet" in vout1.derivation_note
    assert "correct wiring" in vout1.derivation_note
    assert direct_feedback_caution(vout1) == ""
    assert "Caution:" not in instruction(vout1, ir)
    assert vout2.expected is not None
    assert vout2.expected.typ == pytest.approx(1.267 * (1 + 20_000 / 10_000))
    assert "regulator_tolerance_percent" in vout2.derivation_note
    assert fb2.expected is not None
    assert fb2.expected.typ == pytest.approx(1.267)
    assert fb2.expected.min == pytest.approx(1.267 * 0.98)
    assert fb2.expected.max == pytest.approx(1.267 * 1.02)
    assert not any("directly tied" in warning for warning in ir.warnings)
    sheet = _xlsx_text(out / "technician_sheet.xlsx")
    pdf = _pdf_text(out / "technician_sheet.pdf")
    assert "3.30 V" in sheet or "3.23 V" in sheet
    assert "$1N" not in sheet
    assert "$1N" not in pdf
    assert "Caution: this output is wired to regulate at the reference voltage" not in pdf


def test_fixed_lm2717_without_tolerance_stays_unsolved(tmp_path: Path):
    graph = _graph(
        _component("J1", "12V", [("1", "1", "GND"), ("2", "2", "NET_VIN")]),
        _component("U1", "LM2717MT/NOPB", [
            ("1", "VIN", "NET_VIN"),
            ("2", "GND", "GND"),
            ("3", "FB1", "NET_VOUT1"),
            ("4", "SW1", "NET_SW1"),
            ("5", "FB2", "NET_FB2"),
            ("6", "SW2", "NET_SW2"),
        ], manufacturer_part="LM2717MT/NOPB"),
        _component("R1", "20k", [("1", "1", "NET_VOUT2"), ("2", "2", "NET_FB2")]),
        _component("R2", "10k", [("1", "1", "NET_FB2"), ("2", "2", "GND")]),
    )
    ir = derive_ir(graph, load_board_config(_write_config(tmp_path)))
    rails = [node for node in ir.nodes if node.net_name in {"NET_VOUT1", "NET_VOUT2"} and node.measurement_type == "dc_voltage"]
    assert rails
    assert all(node.status == "needs_rule" and node.expected is None for node in rails)
    assert all("regulator_tolerance_percent" in node.derivation_note for node in rails)
    assert all("board.yaml" in node.derivation_note for node in rails)
    text = instruction(rails[0], ir)
    assert "regulator_tolerance_percent" in text
    assert "Do not guess" in text


def test_adj_dual_buck_regression_keeps_datasheet_limits(tmp_path: Path):
    out = tmp_path / "out"
    run_pipeline(DUAL / "dual_buck.epru", DUAL / "bom_dual_buck.xlsx", DUAL / "board.yaml", out, eda="auto")
    ir = load_solver_ir(out / "solver_ir.json")
    vout1 = next(node for node in ir.nodes if node.net_name == "NET_VOUT1" and node.measurement_type == "dc_voltage")
    vout2 = next(node for node in ir.nodes if node.net_name == "NET_VOUT2" and node.measurement_type == "dc_voltage")
    assert vout1.expected is not None
    assert vout1.expected.typ == pytest.approx(1.258 * (1 + 20_000 / 2000))
    assert vout2.expected is not None
    assert vout2.expected.typ == pytest.approx(1.258)
    assert vout2.expected.min == pytest.approx(1.236)
    assert vout2.expected.max == pytest.approx(1.286)
    caution = direct_feedback_caution(vout2)
    assert "1.24 V" in caution and "1.29 V" in caution
    assert "fixed 3.3 V LM2717" not in caution


def test_adj_channel1_direct_feedback_mentions_fixed_part(tmp_path: Path):
    graph = _graph(
        _component("J1", "12V", [("1", "1", "GND"), ("2", "2", "NET_VIN")]),
        _component("U1", "LM2717MT-ADJ/NOPB", [
            ("1", "VIN", "NET_VIN"),
            ("2", "GND", "GND"),
            ("3", "FB1", "NET_VOUT1"),
            ("4", "SW1", "NET_SW1"),
            ("5", "FB2", "NET_FB2"),
            ("6", "SW2", "NET_SW2"),
        ]),
        _component("R1", "20k", [("1", "1", "NET_VOUT2"), ("2", "2", "NET_FB2")]),
        _component("R2", "2k", [("1", "1", "NET_FB2"), ("2", "2", "GND")]),
    )
    ir = derive_ir(graph, load_board_config(_write_config(tmp_path)))
    vout1 = next(node for node in ir.nodes if node.net_name == "NET_VOUT1" and node.measurement_type == "dc_voltage")
    assert vout1.expected is not None
    assert vout1.expected.typ == pytest.approx(1.258)
    caution = direct_feedback_caution(vout1)
    assert "fixed 3.3 V LM2717" in caution
    assert "same pinout" in caution


def _supply_graph(regulator: str = "LM2717MT-ADJ/NOPB") -> BoardGraph:
    return _graph(
        _component("J1", "VIN", [("1", "1", "GND"), ("2", "2", "NET_VIN")]),
        _component("U1", regulator, [
            ("1", "VIN", "NET_VIN"),
            ("2", "GND", "GND"),
            ("3", "FB1", "NET_FB1"),
            ("4", "SW1", "NET_SW1"),
            ("5", "FB2", "NET_VOUT2"),
            ("6", "SW2", "NET_SW2"),
        ]),
        _component("R1", "20k", [("1", "1", "NET_VOUT1"), ("2", "2", "NET_FB1")]),
        _component("R2", "2k", [("1", "1", "NET_FB1"), ("2", "2", "GND")]),
    )


@pytest.mark.parametrize(
    ("voltage", "tolerance", "expect_warning"),
    [
        (20.0, 5.0, True),
        (3.5, 5.0, True),
        (12.0, 2.0, False),
        (20.0, 0.0, False),
        (4.0, 0.0, False),
        (16.0, 25.0, False),
    ],
)
def test_supply_window_against_regulator_input_range(
    tmp_path: Path, voltage: float, tolerance: float, expect_warning: bool
):
    ir = derive_ir(
        _supply_graph(),
        load_board_config(_write_config(tmp_path, voltage=voltage, tolerance=tolerance)),
    )
    warned = any("operating range" in warning and "U1" in warning for warning in ir.warnings)
    assert warned is expect_warning
    if expect_warning:
        warning = next(item for item in ir.warnings if "operating range" in item)
        assert "LM2717-ADJ" in warning
        assert "20" in warning
        rail = next(node for node in ir.nodes if node.id == "rail_vin")
        assert rail.expected is not None
        low, high = rail.expected.min, rail.expected.max
        assert f"{low:.2f} V" in warning and f"{high:.2f} V" in warning
        notes = section_notes(ir)["Power-On Rails"]
        assert "operating range" in notes
        assert "left unchanged" in notes


def test_downstream_regulator_uses_its_own_upstream_rail(tmp_path: Path):
    graph = _graph(
        _component("J1", "24V", [("1", "1", "NET_VIN"), ("2", "2", "GND")]),
        _component(
            "U1",
            "LM2596S-5.0",
            [("1", "VIN", "NET_VIN"), ("2", "OUTPUT", "NET_5V"), ("3", "GND", "GND")],
        ),
        _component(
            "U2",
            "AMS1117-3.3",
            [("1", "VIN", "NET_5V"), ("2", "VOUT", "NET_3V3"), ("3", "GND", "GND")],
        ),
    )
    ir = derive_ir(graph, load_board_config(_write_config(tmp_path, voltage=24.0, tolerance=5.0)))
    assert not any("U2" in warning and "operating range" in warning for warning in ir.warnings)
    assert not any("AMS1117" in warning and "24" in warning for warning in ir.warnings)
    five = next(node for node in ir.nodes if node.net_name == "NET_5V" and node.measurement_type == "dc_voltage")
    assert five.expected is not None
    assert five.expected.typ == pytest.approx(5.0)


def test_supply_warning_appears_in_cli_pdf_and_xlsx(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    # Dual-buck EasyEDA fixture, driven at 20 V ±5 percent so the window exceeds 20 V.
    config = _write_config(tmp_path, voltage=20.0, tolerance=5.0)
    out = tmp_path / "out"
    run_pipeline(DUAL / "dual_buck.epru", DUAL / "bom_dual_buck.xlsx", config, out, eda="auto")
    captured = capsys.readouterr()
    ir = load_solver_ir(out / "solver_ir.json")
    warning = next(item for item in ir.warnings if "operating range" in item)
    assert "U1" in warning
    assert "19.00 V" in warning and "21.00 V" in warning
    assert warning in captured.err
    pdf = _pdf_text(out / "technician_sheet.pdf")
    sheet = _xlsx_text(out / "technician_sheet.xlsx")
    assert "operating range" in pdf
    assert "19.00 V" in pdf and "21.00 V" in pdf
    assert "operating range" in sheet
    assert "19.00 V" in sheet and "21.00 V" in sheet
    rail = next(node for node in ir.nodes if node.id == "rail_vin")
    assert rail.expected is not None
    assert rail.expected.max == pytest.approx(21.0)


