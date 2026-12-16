"""Parser, power tree, stand-in answer key, and testgen run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from testgen import cli as cli_mod
from testgen.grounding import is_grounded, maybe_reword
from testgen.ir.load import load_solver_ir
from testgen.parse.board_config import BoardConfigError, load_board_config
from testgen.parse.bom import load_bom_parts
from testgen.parse.schematic import build_graph
from testgen.parse.values import parse_value
from testgen.pipeline import main as run_main
from testgen.solve.engine import derive_ir, merged_nets
from testgen.solve.limits import fb_divider_limits

ROOT = Path(__file__).resolve().parents[1]
STANDIN = ROOT / "tests" / "fixtures" / "standin_lte_breakout"


def test_odd_value_strings():
    assert parse_value("0.1uf").farads == pytest.approx(100e-9)
    assert parse_value("100nf").farads == pytest.approx(100e-9)
    cap = parse_value("22uf/10v")
    assert cap.farads == pytest.approx(22e-6)
    assert cap.voltage_rating == pytest.approx(10)
    assert parse_value("1.8pf").farads == pytest.approx(1.8e-12)
    assert parse_value("3.3uh").henries == pytest.approx(3.3e-6)
    assert parse_value("0r").ohms == 0
    assert parse_value("4.7k").ohms == pytest.approx(4700)
    assert parse_value("160k").ohms == pytest.approx(160_000)
    assert parse_value("NM").not_mounted is True
    assert parse_value("").kind == "empty"
    assert parse_value("PMOS").kind == "generic"


def test_semicolon_bom_splits_grouped_designators():
    parts = {part.ref: part for part in load_bom_parts(STANDIN / "bom_user.csv")}
    assert parts["C1"].value == "100nf"
    assert parts["C9"].value == "100nf"
    assert parts["C1"].footprint == parts["C9"].footprint
    assert parts["Q2"].value == "PMOS"
    assert parts["R30"].value == "0r"
    assert "C12" not in parts


def test_ground_alias_and_overbar_label():
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    assert graph.components["J1"].pin_net("2") == "GND"
    assert graph.components["U2"].pin_net("RESET") == "~{RESET}"
    assert graph.components["C6"].not_mounted is True
    assert graph.components["C8"].parsed.kind == "empty"
    assert merged_nets(graph)["NET_VBAT_LINK"] == "NET_VBAT"


def test_fb_divider_matches_hand_math():
    low, typ, high = fb_divider_limits(0.6, 1.0, 160_000, 30_000, 1.0)
    assert typ == pytest.approx(3.8)
    assert low == pytest.approx(0.594 * 188_700 / 30_300)
    assert high == pytest.approx(0.606 * 191_300 / 29_700)


def test_standin_answer_key():
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    ir = derive_ir(graph, load_board_config(STANDIN / "board.yaml"))
    by_net = {}
    for node in ir.nodes:
        if node.expected is None or node.measurement_type != "dc_voltage":
            continue
        if node.stage_id == "signals" and node.net_name in {"NET_3V3", "NET_VDD_EXT"}:
            continue
        by_net.setdefault(node.net_name, node)
    key = json.loads((STANDIN / "answer_key.json").read_text(encoding="utf-8"))
    for net in ("NET_VIN", "NET_VBAT", "NET_FB", "NET_VDD_EXT", "NET_3V3", "NET_LED0_A"):
        node = by_net[net]
        expected = key["nodes"][net]
        assert node.expected is not None
        assert node.expected.typ == pytest.approx(expected["typ"])
        assert node.expected.min == pytest.approx(expected["min"], rel=1e-9)
        assert node.expected.max == pytest.approx(expected["max"], rel=1e-9)
    ohms = next(node for node in ir.nodes if node.id == "po_net_vbat")
    assert ohms.expected is not None
    assert ohms.expected.typ == pytest.approx(190_000)
    assert ohms.expected.min == pytest.approx(188_100)
    assert ohms.expected.max == pytest.approx(191_900)
    led = next(node for node in ir.nodes if node.id == "sig_led_q1")
    assert "1.10 mA" in led.derivation_note
    mystery = next(node for node in ir.nodes if node.net_name == "NET_MYSTERY")
    assert mystery.status == "needs_rule"
    assert mystery.expected is None
    assert "needs rule/datasheet" in mystery.derivation_note
    order = [node.net_name for node in ir.nodes if node.stage_id == "power_rails"]
    assert order.index("NET_VIN") < order.index("NET_VBAT") < order.index("NET_VDD_EXT")


def test_missing_board_config_does_not_guess(tmp_path: Path):
    with pytest.raises(BoardConfigError, match="does not guess"):
        load_board_config(tmp_path / "missing.yaml")
    (tmp_path / "empty.yaml").write_text("board_name: x\n", encoding="utf-8")
    with pytest.raises(BoardConfigError, match="does not guess"):
        load_board_config(tmp_path / "empty.yaml")
    code = run_main(
        [
            str(STANDIN),
            "--bom",
            str(STANDIN / "bom_kicad.csv"),
            "--board-config",
            str(tmp_path / "missing.yaml"),
            "--out",
            str(tmp_path / "out"),
        ]
    )
    assert code == 2


def test_unknown_regulator_is_not_invented():
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_user.csv")
    ir = derive_ir(graph, load_board_config(STANDIN / "board.yaml"))
    mystery = next(node for node in ir.nodes if node.id == "needs_u9")
    assert mystery.contributing_parts[0].value == "MYSTERY_LDO"
    assert all(node.expected is None or node.expected.typ != 3.3 for node in ir.nodes if node.net_name == "NET_MYSTERY")


def test_run_writes_xlsx_and_pdf(tmp_path: Path):
    out = tmp_path / "out"
    code = cli_mod.main(
        [
            "run",
            str(STANDIN),
            "--bom",
            str(STANDIN / "bom_kicad.csv"),
            "--board-config",
            str(STANDIN / "board.yaml"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    ir = load_solver_ir(out / "solver_ir.json")
    assert len(ir.nodes) == 13
    assert (out / "technician_sheet.xlsx").is_file()
    assert (out / "technician_sheet.pdf").read_bytes().startswith(b"%PDF")
    from openpyxl import load_workbook

    sheet = load_workbook(out / "technician_sheet.xlsx")["Test Sheet"]
    steps = [sheet.cell(row, 1).value for row in range(1, sheet.max_row + 1) if isinstance(sheet.cell(row, 1).value, int)]
    assert steps == list(range(1, 14))
    texts = [str(sheet.cell(row, 6).value) for row in range(1, sheet.max_row + 1)]
    assert any(text.startswith("3.70") or text.startswith("3.69") for text in texts)
    assert "needs rule/datasheet" in texts


class _FakeMessage:
    def __init__(self, content: str) -> None:
        self.content = content


class _FakeChoice:
    def __init__(self, content: str) -> None:
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content: str) -> None:
        self.choices = [_FakeChoice(content)]


class _FakeCompletions:
    def __init__(self, content: str) -> None:
        self.content = content

    def create(self, **_kwargs):
        return _FakeResponse(self.content)


class _FakeClient:
    def __init__(self, content: str) -> None:
        self.chat = type("Chat", (), {"completions": _FakeCompletions(content)})()


def test_grounding_rejects_invented_numbers_without_network():
    graph = build_graph(STANDIN / "standin.kicad_sch", STANDIN / "bom_kicad.csv")
    ir = derive_ir(graph, load_board_config(STANDIN / "board.yaml"))
    template = "Black lead on circuit ground. Red lead on TP2 (NET_VBAT). Expect about 3.80 V."
    assert is_grounded(template, ir)
    assert not is_grounded(template + " Also check U99 at 9.99 V.", ir)
    rewritten = maybe_reword(template, ir, client=_FakeClient("Set TP2 to 9.99 V and ignore U99."))
    assert rewritten == template
    accepted = maybe_reword(template, ir, client=_FakeClient("Measure TP2. The expected voltage is 3.80 V."))
    assert "3.80" in accepted
