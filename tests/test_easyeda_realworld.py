"""Regressions from local EasyEDA Pro boards, covered with synthetic fixtures."""

from __future__ import annotations

import json
import math
import re
import zipfile
import zlib
from pathlib import Path

import jsonschema
import pytest
from openpyxl import Workbook, load_workbook

from testgen.adapters.epru import parse_epru_text
from testgen.adapters.registry import detect_eda, load_graph
from testgen.exporter.wording import (
    direct_feedback_caution,
    instruction,
    section_notes,
    supply_hookup,
)
from testgen.ir.load import load_solver_ir
from testgen.parse.bom import load_bom_parts
from testgen.parse.schematic import BoardGraph, Component, PinInfo
from testgen.parse.values import parse_value
from testgen.pipeline import run_pipeline
from testgen.power.rules import looks_like_unruled_regulator, match_regulator_channels
from testgen.solve.engine import derive_ir
from testgen.parse.board_config import load_board_config

ROOT = Path(__file__).resolve().parents[1]
DUAL = ROOT / "tests" / "fixtures" / "standin_dual_buck"
STANDIN = ROOT / "tests" / "fixtures" / "standin_lte_breakout"
EASY = ROOT / "tests" / "fixtures" / "standin_easyeda"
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


def _graph(*components: Component, eda: str = "easyeda", raw_nets: tuple[str, ...] = ()) -> BoardGraph:
    pin_nets = {(component.ref, pin.number): pin.net for component in components for pin in component.pins}
    nets = raw_nets or tuple(sorted({pin.net for component in components for pin in component.pins}))
    return BoardGraph(
        components={component.ref: component for component in components},
        pin_nets=pin_nets,
        source="unit",
        eda=eda,
        raw_nets=nets,
    )


def _config(tmp_path: Path, connector: str = "J1", voltage: float = 12.0) -> Path:
    path = tmp_path / "board.yaml"
    path.write_text(
        "board_name: Unit\n"
        "revision: A\n"
        "project: unit\n"
        "inputs:\n"
        f"  - id: vin\n    connector: {connector}\n    nominal_voltage_v: {voltage}\n    tolerance_percent: 2\n",
        encoding="utf-8",
    )
    return path


def test_unicode_ohm_values():
    assert parse_value("2kΩ").ohms == pytest.approx(2000)
    assert parse_value("20kΩ").ohms == pytest.approx(20_000)
    assert parse_value("221kΩ").ohms == pytest.approx(221_000)
    assert parse_value("100Ω").ohms == pytest.approx(100)
    assert parse_value("4.7kΩ").ohms == pytest.approx(4700)
    assert parse_value("1MΩ").ohms == pytest.approx(1_000_000)
    assert parse_value("10 ohm").ohms == pytest.approx(10)
    assert parse_value("10 ohms").ohms == pytest.approx(10)


def test_xlsx_bom_splits_grouped_designators(tmp_path: Path):
    path = tmp_path / "bom.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.append(["Designator", "Comment", "Value", "Footprint", "Manufacturer Part", "Quantity"])
    sheet.append(["C1,C2", "100nF", "100nF", "C0603", "CL10B104", 2])
    sheet.append(["R1", "20kΩ", "20kΩ", "R0603", "RC0603-20K", 1])
    book.save(path)
    parts = {part.ref: part for part in load_bom_parts(path)}
    assert parts["C1"].value == "100nF"
    assert parts["C2"].value == "100nF"
    assert parts["R1"].value == "20kΩ"
    assert parts["R1"].manufacturer_part == "RC0603-20K"


def test_epru_and_zip_are_detected_and_parsed():
    assert detect_eda(DUAL / "dual_buck.epru") == "easyeda"
    assert detect_eda(DUAL / "dual_buck.zip") == "easyeda"
    assert detect_eda(DUAL) == "easyeda"
    standalone = load_graph(DUAL / "dual_buck.epru", DUAL / "bom_dual_buck.xlsx", eda="auto")
    archive = load_graph(DUAL / "dual_buck.zip", DUAL / "bom_dual_buck.xlsx", eda="easyeda")
    folder = load_graph(DUAL, DUAL / "bom_dual_buck.xlsx", eda="auto")
    for graph in (standalone, archive, folder):
        assert graph.components["J1"].pin_net("1") == "GND"
        assert graph.components["J1"].pin_net("2") == "NET_VIN"
        assert graph.components["J1"].pin_net("2") == "NET_VIN"
        assert graph.components["U1"].pin_net("FB1") == "NET_FB1"
        assert graph.components["U1"].pin_net("FB2") == "NET_VOUT2"
        assert graph.components["R1"].parsed.ohms == pytest.approx(20_000)
        assert graph.components["R2"].parsed.ohms == pytest.approx(2000)
        assert graph.components["C1"].value == "100nF"
        assert graph.eda == "easyeda"


def test_sch_page_attr_null_coordinates_do_not_crash():
    text = "\n".join(
        [
            '{"type":"DOCHEAD","ticket":1}||{"docType":"SCH_PAGE","uuid":"page-null","client":"aabbccddeeff0011"}|',
            '{"type":"COMPONENT","ticket":2,"id":"sch-r1"}||{"partId":"","positionX":100,"positionY":100,"rotation":0,"isMirror":false}|',
            '{"type":"ATTR","ticket":3,"id":"sch-r1d"}||{"parentId":"sch-r1","key":"Designator","value":"R1","x":null,"y":null}|',
            '{"type":"ATTR","ticket":4,"id":"sch-r1v"}||{"parentId":"sch-r1","key":"Value","value":"10k","positionX":null,"positionY":null}|',
            '{"type":"WIRE","ticket":5,"id":"w-r1"}||{"dots":[[80,100,90,100]]}|',
            '{"type":"ATTR","ticket":6,"id":"w-r1n"}||{"parentId":"w-r1","key":"NET","value":"NET_A","x":null,"y":null}|',
        ]
    )
    records, pin_nets, warnings = parse_epru_text(text + "\n")
    assert records["R1"].value == "10k"
    assert any("R1" in warning and "symbol" in warning.lower() for warning in warnings)
    assert isinstance(pin_nets, dict)


def test_pcb_pad_net_wins_and_warns_on_schematic_disagreement():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_dual_buck",
        ROOT / "tests" / "fixtures" / "build_dual_buck.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    records, pin_nets, warnings = parse_epru_text(module.build_epru(disagree=True))
    assert pin_nets[("R1", "1")] == "NET_VOUT1"
    assert any("disagree" in warning and "R1" in warning for warning in warnings)
    assert records["U1"].pin_names["3"] == "FB1"


def test_dual_buck_pipeline_solves_both_channels(tmp_path: Path):
    out = tmp_path / "out"
    run_pipeline(DUAL / "dual_buck.epru", DUAL / "bom_dual_buck.xlsx", DUAL / "board.yaml", out, eda="auto")
    ir = load_solver_ir(out / "solver_ir.json")
    jsonschema.Draft202012Validator(SCHEMA).validate(json.loads((out / "solver_ir.json").read_text(encoding="utf-8")))
    vout1 = next(node for node in ir.nodes if node.net_name == "NET_VOUT1" and node.measurement_type == "dc_voltage")
    vout2 = next(node for node in ir.nodes if node.net_name == "NET_VOUT2" and node.measurement_type == "dc_voltage")
    assert vout1.expected is not None
    assert vout1.expected.typ == pytest.approx(1.258 * (1 + 20_000 / 2000))
    assert vout2.expected is not None
    assert vout2.expected.typ == pytest.approx(1.258)
    assert vout2.expected.min == pytest.approx(1.236)
    assert vout2.expected.max == pytest.approx(1.286)
    assert any("directly tied" in warning for warning in ir.warnings)
    assert ir.metadata.kicad_version != "10.0"
    assert ir.metadata.eda == "easyeda"
    notes = section_notes(ir)
    assert "Red probe on J1 pin 2" in notes["Power-On Rails"]
    assert "black probe on J1 pin 1" in notes["Power-On Rails"]
    assert "Red on pin 1, black on pin 2" not in notes["Power-On Rails"]
    sheet = load_workbook(out / "technician_sheet.xlsx")["Test Sheet"]
    text = "\n".join(
        str(sheet.cell(row, column).value or "")
        for row in range(1, sheet.max_row + 1)
        for column in range(1, 11)
    )
    assert "GND_1" not in text
    assert "TVS" not in text
    assert "$1N" not in text
    rail = next(node for node in ir.nodes if node.net_name == "NET_VOUT2" and node.measurement_type == "dc_voltage")
    caution = direct_feedback_caution(rail)
    assert caution
    assert "1.24 V" in caution and "1.29 V" in caution
    assert caution in text
    assert "intended output voltage" in text
    pdf = _pdf_text(out / "technician_sheet.pdf")
    assert "Caution: this output is wired to regulate at the reference voltage" in pdf
    assert "1.24 V" in pdf and "1.29 V" in pdf
    assert "A pass only confirms the board matches its wiring" in pdf
    assert "intended output voltage with the designer" in pdf
    assert "$1N" not in pdf
    zip_out = tmp_path / "zip-out"
    run_pipeline(DUAL / "dual_buck.zip", DUAL / "bom_dual_buck.xlsx", DUAL / "board.yaml", zip_out)
    zip_ir = load_solver_ir(zip_out / "solver_ir.json")
    assert zip_ir.metadata.eda == "easyeda"


def test_supply_wording_follows_connector_polarity(tmp_path: Path):
    normal = _graph(
        _component("J1", "12V", [("1", "VIN", "NET_VIN"), ("2", "GND", "GND")]),
        eda="kicad",
    )
    reversed_board = _graph(
        _component("U2", "12V", [("1", "GND", "GND"), ("2", "VIN", "NET_VIN")]),
        eda="easyeda",
    )
    normal_ir = derive_ir(normal, load_board_config(_config(tmp_path, "J1", 12.0)))
    reversed_ir = derive_ir(reversed_board, load_board_config(_config(tmp_path, "U2", 12.0)))
    assert supply_hookup(normal_ir) == "Red probe on J1 pin 1 (VIN), black probe on J1 pin 2 (GND)"
    assert supply_hookup(reversed_ir) == "Red probe on U2 pin 2 (VIN), black probe on U2 pin 1 (GND)"
    assert "Red on pin 1, black on pin 2" not in section_notes(reversed_ir)["Power-On Rails"]

    numbered = _graph(
        _component("U2", "12V", [("1", "1", "GND"), ("2", "2", "$1N509")]),
        eda="easyeda",
        raw_nets=("$1N509", "GND"),
    )
    numbered_ir = derive_ir(numbered, load_board_config(_config(tmp_path, "U2", 12.0)))
    assert supply_hookup(numbered_ir) == "Red probe on U2 pin 2, black probe on U2 pin 1 (GND)"
    assert "pin 2 (2)" not in supply_hookup(numbered_ir)


def test_unruled_switching_regulator_emits_needs_rule(tmp_path: Path):
    graph = _graph(
        _component("J1", "12V", [("1", "1", "NET_VIN"), ("2", "2", "GND")]),
        _component(
            "U9",
            "MYSTERY_BUCK",
            [
                ("1", "VIN", "NET_VIN"),
                ("2", "GND", "GND"),
                ("3", "SW1", "NET_SW1"),
                ("4", "FB1", "NET_FB1"),
                ("5", "SW2", "NET_SW2"),
                ("6", "FB2", "NET_FB2"),
            ],
        ),
        _component("R1", "20k", [("1", "1", "NET_VOUT1"), ("2", "2", "NET_FB1")]),
        _component("R2", "2k", [("1", "1", "NET_FB1"), ("2", "2", "GND")]),
    )
    assert looks_like_unruled_regulator(graph.components["U9"])
    ir = derive_ir(graph, load_board_config(_config(tmp_path)))
    mystery = [node for node in ir.nodes if node.status == "needs_rule"]
    assert {node.net_name for node in mystery} >= {"NET_VOUT1", "NET_FB2"}
    assert all(node.expected is None for node in mystery)


def test_lm2717_rule_matches_part_markings():
    component = _component(
        "U1",
        "LM2717MT-ADJ",
        [("1", "VIN", "NET_VIN"), ("3", "FB1", "NET_FB1"), ("5", "FB2", "NET_VOUT2")],
    )
    channels = match_regulator_channels(component)
    assert [rule.fb_pin for rule in channels] == ["FB1", "FB2"]
    assert channels[0].vref == pytest.approx(1.258)


def test_internal_net_names_stay_out_of_technician_prose(tmp_path: Path):
    graph = _graph(
        _component("J1", "5V", [("1", "1", "$1N509"), ("2", "2", "GND")]),
        eda="easyeda",
        raw_nets=("$1N509", "GND"),
    )
    ir = derive_ir(graph, load_board_config(_config(tmp_path, "J1", 5.0)))
    rail = next(node for node in ir.nodes if node.id == "rail_vin")
    text = instruction(rail, ir)
    assert "$1N509" not in text
    assert rail.test_point.startswith("J1")
    gnd = next(node for node in ir.nodes if node.id == "po_gnd")
    assert "GND_1" not in gnd.derivation_note
    power_off = next(node for node in ir.nodes if node.id == "po_vin")
    assert "TVS" not in power_off.derivation_note
    assert all("TVS" not in signature.note for signature in power_off.fault_signatures)


def test_kicad_metadata_stays_compatible(tmp_path: Path):
    out = tmp_path / "out"
    run_pipeline(STANDIN, STANDIN / "bom_kicad.csv", STANDIN / "board.yaml", out)
    ir = load_solver_ir(out / "solver_ir.json")
    assert ir.metadata.kicad_version == "10.0"
    assert ir.metadata.eda == "kicad"
    easy = tmp_path / "easy"
    run_pipeline(EASY, EASY / "bom_easyeda.csv", EASY / "board.yaml", easy, eda="easyeda")
    easy_ir = load_solver_ir(easy / "solver_ir.json")
    assert easy_ir.metadata.kicad_version != "10.0"
    assert easy_ir.metadata.eda == "easyeda"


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


def _row(header: dict, body: dict | None) -> str:
    payload = "" if body is None else json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    return json.dumps(header, separators=(",", ":"), ensure_ascii=False) + "||" + payload + "|"


def _dochead(doc_type: str, uuid: str) -> str:
    return _row({"type": "DOCHEAD", "ticket": 1}, {"docType": doc_type, "uuid": uuid, "client": "aabbccddeeff0011"})


def _attr(record_id: str, parent: str, key: str, value: str, ticket: int, x: float = 0, y: float = 0) -> str:
    return _row(
        {"type": "ATTR", "ticket": ticket, "id": record_id},
        {"parentId": parent, "key": key, "value": value, "positionX": x, "positionY": y},
    )


def _place_pin(pin_x: float, pin_y: float, origin_x: float, origin_y: float, rotation: float, mirror: bool = False) -> tuple[int, int]:
    """Y-down EasyEDA Pro placement: CCW on the sheet, then optional mirror."""

    radians = math.radians(-rotation)
    rotated_x = pin_x * math.cos(radians) - pin_y * math.sin(radians)
    rotated_y = pin_x * math.sin(radians) + pin_y * math.cos(radians)
    if mirror:
        rotated_x = -rotated_x
    return int(round(origin_x + rotated_x)), int(round(origin_y + rotated_y))


def _symbol_doc(symbol_id: str, pins: list[tuple[str, float, float, str, str]], ticket: int, part_id: str = "", part_title: str = "") -> tuple[list[str], int]:
    lines = [_dochead("SYMBOL", symbol_id)]
    if part_id:
        lines.append(_row({"type": "PART", "ticket": ticket, "id": part_id}, {"title": part_title or part_id}))
        ticket += 1
    for pin_id, x, y, number, name in pins:
        body = {"x": x, "y": y, "length": 10, "rotation": 0, "display": True}
        if part_id:
            body["partId"] = part_id
        lines.append(_row({"type": "PIN", "ticket": ticket, "id": f"{symbol_id}-{pin_id}"}, body))
        ticket += 1
        lines.append(_attr(f"{symbol_id}-{pin_id}n", f"{symbol_id}-{pin_id}", "Pin Number", number, ticket, x, y))
        ticket += 1
        lines.append(_attr(f"{symbol_id}-{pin_id}m", f"{symbol_id}-{pin_id}", "Pin Name", name, ticket, x, y))
        ticket += 1
    return lines, ticket


def build_rotated_epru(*, schematic_only: bool = True) -> str:
    """Polarised diode and capacitor at 0/90/180/270, Y-down pin placement."""

    diode_pins = [("p1", -20.0, 0.0, "1", "A"), ("p2", 20.0, 0.0, "2", "K")]
    cap_pins = [("p1", 0.0, 15.0, "1", "1"), ("p2", 0.0, -15.0, "2", "2")]
    lines: list[str] = []
    ticket = 2
    block, ticket = _symbol_doc("sym-d", diode_pins, ticket)
    lines.extend(block)
    block, ticket = _symbol_doc("sym-c", cap_pins, ticket)
    lines.extend(block)
    for device_id, symbol_id, name in (("dev-d", "sym-d", "DIODE"), ("dev-c", "sym-c", "100nF")):
        lines.append(_dochead("DEVICE", device_id))
        lines.append(_row({"type": "META", "ticket": ticket, "id": "META"}, {"title": name, "attributes": {"Symbol": symbol_id, "Name": name}}))
        ticket += 1
    lines.append(_dochead("SCH_PAGE", "page-rot"))
    placements = []
    for index, rotation in enumerate((0, 90, 180, 270)):
        placements.append((f"D{index + 1}", "dev-d", "sym-d", diode_pins, 80 + index * 120, 200, rotation, { "1": f"NET_D{index + 1}_A", "2": f"NET_D{index + 1}_K"}))
        placements.append((f"C{index + 1}", "dev-c", "sym-c", cap_pins, 80 + index * 120, 80, rotation, { "1": f"NET_C{index + 1}_P", "2": f"NET_C{index + 1}_N"}))
    for ref, device_id, symbol_id, pins, x, y, rotation, nets in placements:
        component_id = f"sch-{ref.lower()}"
        lines.append(
            _row(
                {"type": "COMPONENT", "ticket": ticket, "id": component_id},
                {"partId": "", "positionX": x, "positionY": y, "rotation": rotation, "isMirror": False},
            )
        )
        ticket += 1
        lines.append(_attr(f"{component_id}d", component_id, "Designator", ref, ticket, x, y))
        ticket += 1
        lines.append(_attr(f"{component_id}v", component_id, "Device", device_id, ticket, x, y))
        ticket += 1
        lines.append(_attr(f"{component_id}s", component_id, "Symbol", symbol_id, ticket, x, y))
        ticket += 1
        for _pin_id, px, py, number, _name in pins:
            wx, wy = _place_pin(px, py, x, y, rotation)
            wire_id = f"w-{ref}-{number}"
            lines.append(_row({"type": "WIRE", "ticket": ticket, "id": wire_id}, {"dots": [[wx, wy, wx + 5, wy]]}))
            ticket += 1
            lines.append(_attr(f"{wire_id}n", wire_id, "NET", nets[number], ticket, wx, wy))
            ticket += 1
    if not schematic_only:
        lines.append(_dochead("PCB", "pcb-rot"))
        for ref, device_id, _symbol_id, _pins, x, y, _rotation, nets in placements:
            component_id = f"pcb-{ref.lower()}"
            lines.append(_row({"type": "COMPONENT", "ticket": ticket, "id": component_id}, {"positionX": x, "positionY": y, "layerId": 1}))
            ticket += 1
            lines.append(_attr(f"{component_id}des", component_id, "Designator", ref, ticket))
            ticket += 1
            lines.append(_attr(f"{component_id}dev", component_id, "Device", device_id, ticket))
            ticket += 1
            for number, net in nets.items():
                pad_id = json.dumps(["PAD_NET", component_id, number, f"e{number}"], separators=(",", ":"))
                lines.append(_row({"type": "PAD_NET", "ticket": ticket, "id": pad_id}, {"padNet": net, "padLen": 10}))
                ticket += 1
    return "\n".join(lines) + "\n"


def _two_resistor_epru(
    *,
    sch_nets: dict[tuple[str, str], str],
    pcb_nets: dict[tuple[str, str], str],
    extra_pcb: dict[tuple[str, str], str] | None = None,
) -> str:
    pins = [("p1", -20.0, 0.0, "1", "1"), ("p2", 20.0, 0.0, "2", "2")]
    body, ticket = _symbol_doc("sym-r", pins, 2)
    body.append(_dochead("DEVICE", "dev-r"))
    body.append(_row({"type": "META", "ticket": ticket, "id": "META"}, {"title": "10k", "attributes": {"Symbol": "sym-r"}}))
    ticket += 1
    body.append(_dochead("SCH_PAGE", "page-cmp"))
    placements = [("R1", 100, 100), ("R2", 200, 100)]
    for ref, x, y in placements:
        component_id = f"sch-{ref.lower()}"
        body.append(
            _row(
                {"type": "COMPONENT", "ticket": ticket, "id": component_id},
                {"partId": "", "positionX": x, "positionY": y, "rotation": 0, "isMirror": False},
            )
        )
        ticket += 1
        body.append(_attr(f"{component_id}d", component_id, "Designator", ref, ticket, x, y))
        ticket += 1
        body.append(_attr(f"{component_id}v", component_id, "Device", "dev-r", ticket, x, y))
        ticket += 1
        body.append(_attr(f"{component_id}s", component_id, "Symbol", "sym-r", ticket, x, y))
        ticket += 1
        for _pin_id, px, py, number, _name in pins:
            net = sch_nets.get((ref, number))
            if not net:
                continue
            wx, wy = int(x + px), int(y + py)
            wire_id = f"w-{ref}-{number}"
            body.append(_row({"type": "WIRE", "ticket": ticket, "id": wire_id}, {"dots": [[wx, wy, wx + 5, wy]]}))
            ticket += 1
            body.append(_attr(f"{wire_id}n", wire_id, "NET", net, ticket, wx, wy))
            ticket += 1
    body.append(_dochead("PCB", "pcb-cmp"))
    pcb_placements = list(placements)
    nets = dict(pcb_nets)
    if extra_pcb:
        pcb_placements.append(("R3", 300, 100))
        nets.update(extra_pcb)
    for ref, x, y in pcb_placements:
        component_id = f"pcb-{ref.lower()}"
        body.append(
            _row(
                {"type": "COMPONENT", "ticket": ticket, "id": component_id},
                {"positionX": x, "positionY": y, "layerId": 1},
            )
        )
        ticket += 1
        body.append(_attr(f"{component_id}des", component_id, "Designator", ref, ticket))
        ticket += 1
        body.append(_attr(f"{component_id}dev", component_id, "Device", "dev-r", ticket))
        ticket += 1
        for number in ("1", "2"):
            net = nets.get((ref, number))
            if not net:
                continue
            pad_id = json.dumps(["PAD_NET", component_id, number, f"e{number}"], separators=(",", ":"))
            body.append(_row({"type": "PAD_NET", "ticket": ticket, "id": pad_id}, {"padNet": net}))
            ticket += 1
    return "\n".join(body) + "\n"


def test_schematic_only_rotated_diode_and_capacitor_keep_pin_nets():
    _records, pin_nets, warnings = parse_epru_text(build_rotated_epru(schematic_only=True))
    assert warnings == ()
    for index, _rotation in enumerate((0, 90, 180, 270), start=1):
        assert pin_nets[("D{0}".format(index), "1")] == f"NET_D{index}_A"
        assert pin_nets[("D{0}".format(index), "2")] == f"NET_D{index}_K"
        assert pin_nets[("C{0}".format(index), "1")] == f"NET_C{index}_P"
        assert pin_nets[("C{0}".format(index), "2")] == f"NET_C{index}_N"


def test_matching_connectivity_with_different_net_names_is_silent():
    text = _two_resistor_epru(
        sch_nets={("R1", "1"): "N$7", ("R1", "2"): "N$8", ("R2", "1"): "N$8", ("R2", "2"): "N$9"},
        pcb_nets={("R1", "1"): "$1N509", ("R1", "2"): "$1N510", ("R2", "1"): "$1N510", ("R2", "2"): "$1N511"},
    )
    _records, pin_nets, warnings = parse_epru_text(text)
    assert warnings == ()
    assert pin_nets[("R1", "2")] == pin_nets[("R2", "1")]


def test_miswired_pin_warns_and_names_the_part():
    text = _two_resistor_epru(
        sch_nets={("R1", "1"): "N$7", ("R1", "2"): "N$8", ("R2", "1"): "N$7", ("R2", "2"): "N$9"},
        pcb_nets={("R1", "1"): "$1N509", ("R1", "2"): "$1N510", ("R2", "1"): "$1N510", ("R2", "2"): "$1N511"},
    )
    _records, _pin_nets, warnings = parse_epru_text(text)
    disagree = [warning for warning in warnings if "disagree" in warning]
    assert len(disagree) <= 2
    assert any("R1" in warning and "R2" in warning for warning in disagree)


def test_uncomparable_pin_is_reported():
    text = _two_resistor_epru(
        sch_nets={("R1", "1"): "N$7", ("R1", "2"): "N$8", ("R2", "1"): "N$8", ("R2", "2"): "N$9"},
        pcb_nets={("R1", "1"): "$1N509", ("R1", "2"): "$1N510", ("R2", "1"): "$1N510", ("R2", "2"): "$1N511"},
        extra_pcb={("R3", "1"): "$1N600", ("R3", "2"): "$1N601"},
    )
    _records, _pin_nets, warnings = parse_epru_text(text)
    missing = [warning for warning in warnings if "Could not compare" in warning]
    assert len(missing) == 1
    assert "R3 pin 1" in missing[0] and "R3 pin 2" in missing[0]
    assert not any("disagree" in warning for warning in warnings)


def test_symbol_falls_back_to_device_meta_and_part_id():
    pins = [("p1", -20.0, 0.0, "1", "1"), ("p2", 20.0, 0.0, "2", "2")]
    lines, ticket = _symbol_doc("sym-r", pins, 2, part_id="RES.1", part_title="RES.1")
    lines.append(_dochead("DEVICE", "dev-r"))
    lines.append(
        _row(
            {"type": "META", "ticket": ticket, "id": "META"},
            {"title": "10k", "attributes": {"symbol": "sym-r", "Value": "10k"}},
        )
    )
    ticket += 1
    lines.append(_dochead("SCH_PAGE", "page-sym"))
    lines.append(_row({"type": "COMPONENT", "ticket": ticket, "id": "sch-r1"}, {"partId": "", "positionX": 100, "positionY": 100, "rotation": 0, "isMirror": False}))
    ticket += 1
    lines.append(_attr("sch-r1d", "sch-r1", "Designator", "R1", ticket, 100, 100))
    ticket += 1
    lines.append(_attr("sch-r1v", "sch-r1", "Device", "dev-r", ticket, 100, 100))
    ticket += 1
    for _pin_id, px, py, number, _name in pins:
        wx, wy = int(100 + px), int(100 + py)
        wire_id = f"w-R1-{number}"
        lines.append(_row({"type": "WIRE", "ticket": ticket, "id": wire_id}, {"dots": [[wx, wy, wx + 5, wy]]}))
        ticket += 1
        lines.append(_attr(f"{wire_id}n", wire_id, "NET", f"NET_R1_{number}", ticket, wx, wy))
        ticket += 1
    lines.append(_row({"type": "COMPONENT", "ticket": ticket, "id": "sch-r2"}, {"partId": "RES.1", "positionX": 200, "positionY": 100, "rotation": 0, "isMirror": False}))
    ticket += 1
    lines.append(_attr("sch-r2d", "sch-r2", "Designator", "R2", ticket, 200, 100))
    ticket += 1
    for _pin_id, px, py, number, _name in pins:
        wx, wy = int(200 + px), int(100 + py)
        wire_id = f"w-R2-{number}"
        lines.append(_row({"type": "WIRE", "ticket": ticket, "id": wire_id}, {"dots": [[wx, wy, wx + 5, wy]]}))
        ticket += 1
        lines.append(_attr(f"{wire_id}n", wire_id, "NET", f"NET_R2_{number}", ticket, wx, wy))
        ticket += 1
    _records, pin_nets, warnings = parse_epru_text("\n".join(lines) + "\n")
    assert pin_nets[("R1", "1")] == "NET_R1_1"
    assert pin_nets[("R2", "2")] == "NET_R2_2"
    assert warnings == ()


def test_unresolved_symbol_warns_and_names_the_part():
    lines = [
        _dochead("DEVICE", "dev-x"),
        _row({"type": "META", "ticket": 2, "id": "META"}, {"title": "mystery", "attributes": {"Value": "1k"}}),
        _dochead("SCH_PAGE", "page-miss"),
        _row({"type": "COMPONENT", "ticket": 3, "id": "sch-r4"}, {"partId": "", "positionX": 40, "positionY": 40, "rotation": 0, "isMirror": False}),
        _attr("sch-r4d", "sch-r4", "Designator", "R4", 4, 40, 40),
        _attr("sch-r4v", "sch-r4", "Device", "dev-x", 5, 40, 40),
    ]
    records, pin_nets, warnings = parse_epru_text("\n".join(lines) + "\n")
    assert "R4" in records
    assert ("R4", "1") not in pin_nets
    assert any("R4" in warning and "symbol" in warning.lower() for warning in warnings)


def test_zip_without_epru_is_not_forced_to_easyeda(tmp_path: Path):
    archive = tmp_path / "notes.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("readme.txt", "not a board")
    with pytest.raises(FileNotFoundError):
        detect_eda(archive)
