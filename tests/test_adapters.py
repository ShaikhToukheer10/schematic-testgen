"""EasyEDA and Altium adapters, auto-detection, and cross-EDA solver parity."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from openpyxl import load_workbook

from testgen import cli as cli_mod
from testgen.adapters.altium import parse_schdoc
from testgen.adapters.easyeda import parse_pro_netlist, parse_standard_document
from testgen.adapters.registry import detect_eda, load_graph
from testgen.ir.load import load_solver_ir
from testgen.parse.bom import load_bom_parts
from testgen.parse.schematic import build_graph
from testgen.pipeline import run_pipeline

ROOT = Path(__file__).resolve().parents[1]
KICAD = ROOT / "tests" / "fixtures" / "standin_lte_breakout"
EASY = ROOT / "tests" / "fixtures" / "standin_easyeda"
ALTIUM = ROOT / "tests" / "fixtures" / "standin_altium"


def _node_signature(ir) -> list[tuple]:
    rows = []
    for node in ir.nodes:
        expected = None
        if node.expected is not None:
            expected = (
                round(node.expected.min, 9),
                round(node.expected.typ, 9),
                round(node.expected.max, 9),
                node.expected.unit,
            )
        rows.append(
            (
                node.id,
                node.net_name,
                node.test_point,
                node.status,
                node.measurement_type,
                expected,
            )
        )
    return rows


def _excel_steps(path: Path) -> list[tuple]:
    sheet = load_workbook(path)["Test Sheet"]
    rows = []
    for row in range(1, sheet.max_row + 1):
        step = sheet.cell(row, 1).value
        if isinstance(step, int):
            rows.append(
                (
                    step,
                    sheet.cell(row, 2).value,
                    sheet.cell(row, 6).value,
                    sheet.cell(row, 7).value,
                )
            )
    return rows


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


def test_auto_detects_kicad_easyeda_and_altium():
    assert detect_eda(KICAD) == "kicad"
    assert detect_eda(KICAD / "standin.kicad_sch") == "kicad"
    assert detect_eda(EASY) == "easyeda"
    assert detect_eda(EASY / "standin.json") == "easyeda"
    assert detect_eda(EASY / "standin.epro") == "easyeda"
    assert detect_eda(ALTIUM) == "altium"
    assert detect_eda(ALTIUM / "standin.NET") == "altium"
    assert detect_eda(ALTIUM / "standin.SchDoc") == "altium"
    assert detect_eda(ALTIUM / "standin.PrjPcb") == "altium"


def test_easyeda_json_and_epro_match_kicad_connectivity():
    kicad = build_graph(KICAD / "standin.kicad_sch", KICAD / "bom_kicad.csv")
    standard = load_graph(EASY / "standin.json", EASY / "bom_easyeda.csv", eda="easyeda")
    archive = load_graph(EASY / "standin.epro", EASY / "bom_easyeda.csv", eda="easyeda")
    netlist = load_graph(EASY / "standin.enet", EASY / "bom_easyeda.csv", eda="easyeda")
    assert standard.pin_nets == kicad.pin_nets
    assert archive.pin_nets == kicad.pin_nets
    assert netlist.pin_nets == kicad.pin_nets
    assert standard.components["U1"].pin_net("FB") == "NET_FB"
    assert archive.components["U2"].pin_net("VDD_EXT") == "NET_VDD_EXT"
    records, pin_nets = parse_standard_document(json.loads((EASY / "standin.json").read_text(encoding="utf-8")))
    assert pin_nets[("U1", "1")] == "NET_FB"
    assert records["U1"].pin_names["1"] == "FB"
    pro_records, pro_nets = parse_pro_netlist(json.loads((EASY / "standin.enet").read_text(encoding="utf-8")))
    assert pro_nets[("D10", "1")] == "NET_LED0_A"
    assert pro_records["D10"].pin_names["1"] == "A"


def test_altium_netlist_and_schdoc_match_kicad_connectivity():
    kicad = build_graph(KICAD / "standin.kicad_sch", KICAD / "bom_kicad.csv")
    folder = load_graph(ALTIUM, ALTIUM / "bom_altium.csv", eda="altium")
    netlist = load_graph(ALTIUM / "standin.NET", ALTIUM / "bom_altium.csv", eda="altium")
    schdoc = load_graph(ALTIUM / "standin.SchDoc", ALTIUM / "bom_altium.csv", eda="altium")
    assert folder.pin_nets == kicad.pin_nets
    assert netlist.pin_nets == kicad.pin_nets
    assert schdoc.pin_nets == kicad.pin_nets
    records, pin_nets, _warnings = parse_schdoc(ALTIUM / "standin.SchDoc")
    assert pin_nets[("Q1", "2")] == "NET_LED0_K"
    assert records["Q1"].pin_names["2"] == "C"
    assert records["U3"].pin_names["1"] == "VCCA"


def test_cross_eda_pipeline_parity(tmp_path: Path):
    outputs = {}
    cases = (
        ("kicad", KICAD, KICAD / "bom_kicad.csv", KICAD / "board.yaml"),
        ("easyeda", EASY, EASY / "bom_easyeda.csv", EASY / "board.yaml"),
        ("altium", ALTIUM, ALTIUM / "bom_altium.csv", ALTIUM / "board.yaml"),
    )
    for name, source, bom, config in cases:
        out = tmp_path / name
        code = cli_mod.main(
            [
                "run",
                str(source),
                "--bom",
                str(bom),
                "--board-config",
                str(config),
                "--out",
                str(out),
                "--eda",
                "auto",
            ]
        )
        assert code == 0
        ir = load_solver_ir(out / "solver_ir.json")
        outputs[name] = {
            "ir": ir,
            "nodes": _node_signature(ir),
            "excel": _excel_steps(out / "technician_sheet.xlsx"),
            "pdf": _pdf_text(out / "technician_sheet.pdf"),
        }
        assert (out / "technician_sheet.pdf").read_bytes().startswith(b"%PDF")
        assert len(ir.nodes) == 17
        mystery = next(node for node in ir.nodes if node.net_name == "NET_MYSTERY")
        assert mystery.status == "needs_rule"
        vbat = next(node for node in ir.nodes if node.id == "rail_net_vbat")
        assert vbat.expected is not None
        assert vbat.expected.typ == 3.8

    assert outputs["kicad"]["nodes"] == outputs["easyeda"]["nodes"] == outputs["altium"]["nodes"]
    assert outputs["kicad"]["excel"] == outputs["easyeda"]["excel"] == outputs["altium"]["excel"]
    assert outputs["kicad"]["pdf"] == outputs["easyeda"]["pdf"] == outputs["altium"]["pdf"]
    for token in ("NET_VBAT", "NET_FB", "needs rule/datasheet", "3.8", "Power-On Rails"):
        assert token in outputs["kicad"]["pdf"]
    sheets = {
        name: load_workbook(tmp_path / name / "technician_sheet.xlsx").sheetnames
        for name in outputs
    }
    assert sheets["kicad"] == sheets["easyeda"] == sheets["altium"]


def test_easyeda_multisheet_and_utf16_bom(tmp_path: Path):
    sheet_a = {
        "head": {"docType": "1"},
        "shape": [
            "LIB~10~10~package`R`name`160k`Designator`R1`Value`160k`~0~0~gge1~0#@$"
            "T~P~10~0~0~#000~Arial~~~~~comment~R1~1~start~gge2#@$"
            "T~N~10~4~0~#000~Arial~~~~~comment~160k~1~start~gge3#@$"
            "P~show~0~1~20~10~0~gge4~0^^20~10^^M 20 10 h -10~#800^^1~20~10~0~1~start~~~^^1~20~10~0~1~start~~~^^0~20~10^^0~#@$"
            "P~show~0~2~40~10~0~gge5~0^^40~10^^M 40 10 h -10~#800^^1~40~10~0~2~start~~~^^1~40~10~0~2~start~~~^^0~40~10^^0~",
            "W~20 10 20 30~#080~1~0~none~gge6~0",
            "N~20~30~0~#00F~NET_VBAT~gge7~start~20~30~Arial~",
            "W~40 10 40 30~#080~1~0~none~gge8~0",
            "N~40~30~0~#00F~NET_FB~gge9~start~40~30~Arial~",
        ],
    }
    sheet_b = {
        "head": {"docType": "1"},
        "shape": [
            "LIB~10~10~package`R`name`30k`Designator`R2`Value`30k`~0~0~gge1~0#@$"
            "T~P~10~0~0~#000~Arial~~~~~comment~R2~1~start~gge2#@$"
            "P~show~0~1~20~10~0~gge4~0^^20~10^^M 20 10 h -10~#800^^1~20~10~0~1~start~~~^^1~20~10~0~1~start~~~^^0~20~10^^0~#@$"
            "P~show~0~2~40~10~0~gge5~0^^40~10^^M 40 10 h -10~#800^^1~40~10~0~2~start~~~^^1~40~10~0~2~start~~~^^0~40~10^^0~",
            "W~20 10 20 30~#080~1~0~none~gge6~0",
            "N~20~30~0~#00F~NET_FB~gge7~start~20~30~Arial~",
            "W~40 10 40 30~#080~1~0~none~gge8~0",
            "F~part_netLabel_gnD~40~30~0~gge9~0^^40~30^^GND~#000~40~30~0~start~1~Arial~",
        ],
    }
    document = {"docType": "5", "schematics": [sheet_a, {"dataStr": sheet_b}]}
    schematic = tmp_path / "multi.json"
    schematic.write_text(json.dumps(document), encoding="utf-8")
    bom = tmp_path / "bom.csv"
    bom.write_bytes(
        "Designator,Name,Footprint,Manufacturer Part,LCSC Part\nR1,160k,R0805,MPN1,C1\nR2,30k,R0805,MPN2,C2\n".encode(
            "utf-16"
        )
    )
    parts = {part.ref: part for part in load_bom_parts(bom)}
    assert parts["R1"].value == "160k"
    graph = load_graph(schematic, bom, eda="easyeda")
    assert graph.components["R1"].pin_net("1") == "NET_VBAT"
    assert graph.components["R2"].pin_net("2") == "GND"
    assert graph.pin_nets[("R1", "2")] == graph.pin_nets[("R2", "1")] == "NET_FB"


def test_epro_archive_with_standard_json_only(tmp_path: Path):
    archive = tmp_path / "board.epro"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("project.json", json.dumps({"title": "mini"}))
        handle.write(EASY / "standin.json", arcname="SHEET/1.json")
    assert detect_eda(archive) == "easyeda"
    graph = load_graph(archive, EASY / "bom_easyeda.csv", eda="auto")
    assert graph.components["U1"].pin_net("IN") == "NET_VIN"
    assert graph.components["TP2"].pin_net("1") == "NET_VBAT"


def test_altium_semicolon_bom_and_forced_eda(tmp_path: Path):
    bom = tmp_path / "bom.csv"
    bom.write_text(
        "Designator;Comment;Description;Footprint;LibRef\n"
        "R1;160k;feedback top;standin:ref;RES\n"
        "R2;30k;feedback bottom;standin:ref;RES\n",
        encoding="utf-8",
    )
    parts = {part.ref: part for part in load_bom_parts(bom)}
    assert parts["R1"].value == "160k"
    out = tmp_path / "out"
    path = run_pipeline(ALTIUM, ALTIUM / "bom_altium.csv", ALTIUM / "board.yaml", out, eda="altium")
    ir = load_solver_ir(path)
    assert any(node.id == "needs_q2" for node in ir.nodes)
