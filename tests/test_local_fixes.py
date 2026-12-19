"""Regressions found when the stand-in was run with KiCad 10 and ngspice."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from testgen.kicad.connectivity import canonical_net_name, schematic_pin_offset
from testgen.parse.board_config import load_board_config
from testgen.parse.bom import load_bom_parts
from testgen.parse.schematic import BoardGraph, Component, PinInfo, build_graph, parse_kicad_netlist
from testgen.parse.values import parse_value
from testgen.pipeline import run_pipeline
from testgen.solve.engine import derive_ir
from testgen.solve.spice_check import divider_midpoint, led_current
from testgen.tools.locate import find_kicad_cli, find_ngspice

ROOT = Path(__file__).resolve().parents[1]
STANDIN = ROOT / "tests" / "fixtures" / "standin_lte_breakout"
SCHEMA = json.loads((ROOT / "schemas" / "solver_ir.schema.json").read_text(encoding="utf-8"))


def _component(ref: str, value: str, pins: list[tuple[str, str, str]], tolerance: str | None = "1%") -> Component:
    return Component(
        ref=ref,
        value=value,
        parsed=parse_value(value),
        footprint="",
        description=value,
        tolerance=tolerance,
        pins=[PinInfo(number, name, net) for number, name, net in pins],
    )


def _graph(*components: Component) -> BoardGraph:
    pin_nets = {(component.ref, pin.number): pin.net for component in components for pin in component.pins}
    return BoardGraph(
        components={component.ref: component for component in components},
        pin_nets=pin_nets,
        source="unit",
    )


def _config(tmp_path: Path, connector: str = "J3", voltage: float = 3.3) -> Path:
    path = tmp_path / "board.yaml"
    path.write_text(
        "board_name: Unit\n"
        "revision: A\n"
        "project: unit\n"
        "inputs:\n"
        f"  - id: vin\n    connector: {connector}\n    nominal_voltage_v: {voltage}\n    tolerance_percent: 2\n"
        "led:\n  forward_voltage_v: 2.0\n  forward_tolerance_v: 0.2\n  vce_sat_v: 0.2\n",
        encoding="utf-8",
    )
    return path


def _pdf_text(path: Path) -> str:
    import re
    import zlib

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


def test_local_label_slash_is_stripped():
    assert canonical_net_name("/NET_3V3") == "NET_3V3"
    assert canonical_net_name("/GND_1") == "GND"
    assert schematic_pin_offset(5, 2, 0) == (5, -2)


def test_standin_schematic_matches_committed_netlist_and_kicad():
    committed = parse_kicad_netlist((STANDIN / "standin.net").read_text(encoding="utf-8"))
    from testgen.kicad.connectivity import extract_pin_nets

    drawn = extract_pin_nets((STANDIN / "standin.kicad_sch").read_text(encoding="utf-8"))
    assert drawn == committed
    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli is not installed")
    import subprocess

    version = subprocess.run([str(cli), "version"], capture_output=True, text=True, check=False)
    if not version.stdout.strip().startswith("10."):
        pytest.skip(f"kicad-cli {version.stdout.strip() or version.stderr.strip()} cannot export a KiCad 10 schematic")
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    assert graph.source == "kicad-cli"
    assert graph.pin_nets == committed
    assert all(not net.startswith("unconnected") for net in graph.pin_nets.values())
    assert graph.components["J1"].pin_net("1") == "NET_VIN"
    assert graph.components["J1"].pin_net("2") == "GND"
    assert graph.components["U1"].pin_net("FB") == "NET_FB"
    assert graph.components["U1"].pin_net("GND") == "GND"
    assert graph.components["U3"].pin_net("VCCB") == "NET_VDD_EXT"
    assert graph.components["U9"].pin_net("GND") == "GND"


def test_sheet_headers_follow_the_board_config(tmp_path: Path):
    config = tmp_path / "board.yaml"
    config.write_text(
        "board_name: Header check\n"
        "revision: A\n"
        "project: standin_lte_breakout\n"
        "inputs:\n"
        "  - id: v3v3\n    connector: J3\n    nominal_voltage_v: 5.0\n    tolerance_percent: 2\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    run_pipeline(STANDIN, STANDIN / "bom_kicad.csv", config, out)
    from openpyxl import load_workbook

    sheet = load_workbook(out / "technician_sheet.xlsx")["Test Sheet"]
    text = "\n".join(
        str(sheet.cell(row, column).value or "")
        for row in range(1, sheet.max_row + 1)
        for column in range(1, 11)
    )
    pdf = _pdf_text(out / "technician_sheet.pdf")
    for blob in (text, pdf):
        assert "24.0 V" not in blob
        assert "J1" not in blob
        assert "J3" in blob
        assert "5.0 V" in blob


def test_txb_subscript_pin_names_match_vcca_and_vccb(tmp_path: Path):
    shifter = _component(
        "U3",
        "TXB0108PW",
        [("1", "V_{CCA}", "NET_3V3"), ("2", "V_{CCB}", "NET_VDD_EXT"), ("3", "GND", "GND")],
    )
    assert shifter.pin_net("VCCA") == "NET_3V3"
    assert shifter.pin_net("VCCB") == "NET_VDD_EXT"
    header = _component("J3", "3V3", [("1", "1", "NET_3V3"), ("2", "2", "GND")])
    module = _component("U2", "EG800K", [("3", "VDD_EXT", "NET_VDD_EXT"), ("1", "VBAT", "NET_VBAT")])
    graph = _graph(header, shifter, module)
    # Give the solver a configured input on J3 so the 3.3 V rail is known.
    # VDD_EXT is a module rule and does not need the buck.
    config_path = tmp_path / "txb-board.yaml"
    config_path.write_text(
        "board_name: TXB\nrevision: A\nproject: txb\n"
        "inputs:\n  - id: v3v3\n    connector: J3\n    nominal_voltage_v: 3.3\n    tolerance_percent: 0\n",
        encoding="utf-8",
    )
    ir = derive_ir(graph, load_board_config(config_path))
    vcca = next(node for node in ir.nodes if node.id == "sig_vcca")
    vccb = next(node for node in ir.nodes if node.id == "sig_vccb")
    assert vcca.net_name == "NET_3V3"
    assert vcca.expected is not None and vcca.expected.typ == pytest.approx(3.3)
    assert vccb.net_name == "NET_VDD_EXT"
    assert vccb.expected is not None and vccb.expected.typ == pytest.approx(1.8)


def _led_graph(topology: str) -> BoardGraph:
    header = _component("J3", "3V3", [("1", "1", "NET_3V3"), ("2", "2", "GND")])
    if topology == "resistor-then-led":
        parts = [
            header,
            _component("R1", "1k", [("1", "1", "NET_3V3"), ("2", "2", "NET_A")]),
            _component("D1", "LED", [("1", "A", "NET_A"), ("2", "K", "NET_K")]),
            _component("Q1", "BC817", [("1", "B", "NET_B"), ("2", "C", "NET_K"), ("3", "E", "GND")]),
        ]
    elif topology == "led-then-resistor":
        parts = [
            header,
            _component("D1", "LED", [("1", "A", "NET_3V3"), ("2", "K", "NET_K")]),
            _component("R1", "1k", [("1", "1", "NET_K"), ("2", "2", "NET_C")]),
            _component("Q1", "BC817", [("1", "B", "NET_B"), ("2", "C", "NET_C"), ("3", "E", "GND")]),
        ]
    elif topology == "indicator-resistor-led":
        parts = [
            header,
            _component("R1", "1k", [("1", "1", "NET_3V3"), ("2", "2", "NET_A")]),
            _component("D1", "LED", [("1", "A", "NET_A"), ("2", "K", "GND")]),
        ]
    else:
        parts = [
            header,
            _component("D1", "LED", [("1", "A", "NET_3V3"), ("2", "K", "NET_K")]),
            _component("R1", "1k", [("1", "1", "NET_K"), ("2", "2", "GND")]),
        ]
    return _graph(*parts)


@pytest.mark.parametrize(
    ("topology", "net", "typ", "current_ma"),
    [
        ("resistor-then-led", "NET_A", 2.2, 1.10),
        ("led-then-resistor", "NET_K", 1.3, 1.10),
        ("indicator-resistor-led", "NET_A", 2.0, 1.30),
        ("indicator-led-resistor", "NET_K", 1.3, 1.30),
    ],
)
def test_led_topologies_and_rail_indicators(tmp_path: Path, topology, net, typ, current_ma):
    ir = derive_ir(_led_graph(topology), load_board_config(_config(tmp_path)))
    node = next(item for item in ir.nodes if item.id.startswith("sig_led_"))
    assert node.net_name == net
    assert node.expected is not None
    assert node.expected.typ == pytest.approx(typ)
    assert f"{current_ma:.2f} mA" in node.derivation_note


def test_led_spice_helper_returns_amperes():
    if find_ngspice().library is None:
        pytest.skip("ngspice library is not installed")
    switched = led_current(3.3, 1000.0, 2.0, 0.2)
    indicator = led_current(3.3, 1000.0, 2.0, 0.0)
    assert switched == pytest.approx(0.0011, rel=1e-3)
    assert indicator == pytest.approx(0.0013, rel=1e-3)
    assert divider_midpoint(22000.0, 10000.0, 5.0) == pytest.approx(1.5625, rel=1e-4)


def test_bom_accepts_refs_column(tmp_path: Path):
    path = tmp_path / "bom.csv"
    path.write_text("Refs,Value,Footprint\n\"R1, R2\",1k,R_0603\n", encoding="utf-8")
    parts = {part.ref: part for part in load_bom_parts(path)}
    assert parts["R1"].value == "1k"
    assert parts["R2"].value == "1k"


def test_unmatched_bom_designator_warns_and_is_not_a_component(tmp_path: Path):
    bom = tmp_path / "bom.csv"
    original = (STANDIN / "bom_kicad.csv").read_text(encoding="utf-8")
    bom.write_text(original + "5V,silkscreen,n/a,standin:ref,n/a,legend\n", encoding="utf-8")
    graph = build_graph(STANDIN / "standin.kicad_sch", bom)
    assert "5V" not in graph.components
    assert any("5V" in warning for warning in graph.warnings)
    out = tmp_path / "out"
    run_pipeline(STANDIN, bom, STANDIN / "board.yaml", out)
    payload = json.loads((out / "solver_ir.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(SCHEMA).validate(payload)
    assert any("5V" in warning for warning in payload["warnings"])
    assert all(part["refdes"] != "5V" for node in payload["nodes"] for part in node["contributing_parts"])


def test_pmos_high_side_switch_is_needs_rule():
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    ir = derive_ir(graph, load_board_config(STANDIN / "board.yaml"))
    node = next(item for item in ir.nodes if item.id == "needs_q2")
    assert node.status == "needs_rule"
    assert node.expected is None
    assert node.net_name == "NET_Q2_D"
    assert "Q2" in node.derivation_note
    assert "NET_Q2_D" in node.derivation_note
    assert node.contributing_parts[0].refdes == "Q2"


def test_ground_continuity_uses_a_physical_point(tmp_path: Path):
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    ir = derive_ir(graph, load_board_config(STANDIN / "board.yaml"))
    ground = next(node for node in ir.nodes if node.id == "po_gnd")
    assert ground.test_point != "GND"
    assert ground.test_point == "TP10"

    header = _component("J3", "5V", [("1", "1", "NET_VIN"), ("2", "2", "GND")])
    other = _component("J2", "GND", [("1", "1", "NET_AUX"), ("2", "2", "GND")])
    bare = derive_ir(_graph(header, other), load_board_config(_config(tmp_path, "J3", 5.0)))
    probe = next(node for node in bare.nodes if node.id == "po_gnd")
    assert probe.test_point == "J2.2"
    assert probe.test_point != "J3.2"


def test_ground_continuity_instruction_names_two_different_points():
    from testgen.exporter.wording import instruction

    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    ir = derive_ir(graph, load_board_config(STANDIN / "board.yaml"))
    ground = next(node for node in ir.nodes if node.id == "po_gnd")
    text = instruction(ground, ir)
    assert text.count("TP10") == 1
    assert "J1 ground pin" in text
    assert "TP10" in text
    assert "on TP10 and the other on TP10" not in text


def test_feedback_divider_ohms_survive_an_indicator_led_resistor(tmp_path: Path):
    graph = _graph(
        _component("J3", "5V", [("1", "1", "NET_VIN"), ("2", "2", "GND")]),
        _component("U1", "SY21195", [("1", "FB", "NET_FB"), ("4", "IN", "NET_VIN"), ("3", "GND", "GND")]),
        _component("R1", "160k", [("1", "1", "NET_VOUT"), ("2", "2", "NET_FB")]),
        _component("R2", "30k", [("1", "1", "NET_FB"), ("2", "2", "GND")]),
        _component("R9", "1k", [("1", "1", "NET_VOUT"), ("2", "2", "NET_LED")]),
        _component("D1", "LED", [("1", "A", "NET_LED"), ("2", "K", "GND")]),
    )
    ir = derive_ir(graph, load_board_config(_config(tmp_path, "J3", 5.0)))
    ohms = next(node for node in ir.nodes if node.id == "po_net_vout")
    assert ohms.expected is not None
    assert ohms.expected.typ == pytest.approx(190_000)
    assert {part.refdes for part in ohms.contributing_parts} == {"R1", "R2"}


def test_ao3401a_high_side_switch_is_needs_rule(tmp_path: Path):
    graph = _graph(
        _component("J3", "3V3", [("1", "1", "NET_3V3"), ("2", "2", "GND")]),
        _component(
            "Q1",
            "AO3401A",
            [("1", "G", "NET_GATE"), ("2", "S", "NET_3V3"), ("3", "D", "NET_LOAD")],
        ),
    )
    ir = derive_ir(graph, load_board_config(_config(tmp_path, "J3", 3.3)))
    node = next(item for item in ir.nodes if item.id == "needs_q1")
    assert node.status == "needs_rule"
    assert node.net_name == "NET_LOAD"
    assert "AO3401A" in node.contributing_parts[0].value


def test_sheet_without_tp10_does_not_mention_tp10(tmp_path: Path):
    from openpyxl import load_workbook

    from testgen.exporter.fill_sheet import fill_workbook
    from testgen.exporter.template import build_template

    graph = _graph(
        _component("J3", "5V", [("1", "1", "NET_VIN"), ("2", "2", "GND")]),
        _component("J2", "AUX", [("1", "1", "NET_AUX"), ("4", "4", "GND")]),
    )
    ir = derive_ir(graph, load_board_config(_config(tmp_path, "J3", 5.0)))
    template = tmp_path / "template.xlsx"
    output = tmp_path / "sheet.xlsx"
    build_template().save(template)
    fill_workbook(ir, template, output)
    sheet = load_workbook(output)["Test Sheet"]
    text = "\n".join(
        str(sheet.cell(row, column).value or "")
        for row in range(1, sheet.max_row + 1)
        for column in range(1, 11)
    )
    assert "TP10" not in text
    assert "J3 ground pin" in text
    ground = next(node for node in ir.nodes if node.id == "po_gnd")
    assert ground.test_point == "J2.4"


def test_secondary_input_and_led_wording(tmp_path: Path):
    from openpyxl import load_workbook

    out = tmp_path / "out"
    run_pipeline(STANDIN, STANDIN / "bom_kicad.csv", STANDIN / "board.yaml", out)
    sheet = load_workbook(out / "technician_sheet.xlsx")["Test Sheet"]
    rows = [
        [sheet.cell(row, column).value for column in range(1, 11)]
        for row in range(1, sheet.max_row + 1)
    ]
    stimulus = "\n".join(str(row[3] or "") for row in rows)
    instructions = "\n".join(str(row[4] or "") for row in rows)
    fails = "\n".join(str(row[9] or "") for row in rows)
    assert "J3 supply set to 3.3 V (primary J1 at 5.0 V)." in stimulus
    assert "driver transistor is switched on" in stimulus or "driver transistor is switched on" in instructions

    indicator = derive_ir(_led_graph("indicator-resistor-led"), load_board_config(_config(tmp_path)))
    led = next(node for node in indicator.nodes if node.id.startswith("sig_led_"))
    high = next(item for item in led.fault_signatures if item.condition == "high")
    assert "switch" not in high.note.lower()
    assert "LED reversed, open, or series resistor open." in high.note
