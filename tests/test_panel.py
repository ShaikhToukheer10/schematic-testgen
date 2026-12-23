"""Panel drawing PDF flow: classification, tables, checks, and outputs."""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from testgen import cli as cli_mod
from testgen.panel.designators import expand_designators
from testgen.panel.errors import PanelParseError
from testgen.panel.pipeline import run_panel
from tests.fixtures.build_panel_pdfs import (
    build_main,
    build_shifted,
    build_unparseable,
    ground_truth_main,
    write_bundle,
)

ROOT = Path(__file__).resolve().parents[1]


def _pack(tmp_path: Path, pdf: Path, config: Path | None = None) -> dict:
    out = tmp_path / "out"
    run_panel(pdf, out, config)
    return json.loads((out / "panel_pack.json").read_text(encoding="utf-8"))


def test_designator_expansion_groups_ranges_and_suffixes():
    grouped = expand_designators("K1, K2, K3")
    assert [item.ref for item in grouped.designators] == ["K1", "K2", "K3"]
    pair = expand_designators("X1 & S1")
    assert [item.ref for item in pair.designators] == ["X1", "S1"]
    ranged = expand_designators("X10 to X13")
    assert [item.ref for item in ranged.designators] == ["X10", "X11", "X12", "X13"]
    ranged_set = expand_designators("X20 to X21")
    assert [item.ref for item in ranged_set.designators] == ["X20", "X21"]
    suffixed = expand_designators("F1(87B)")
    assert suffixed.designators[0].ref == "F1"
    assert suffixed.designators[0].function_code == "87B"
    ambiguous = expand_designators("X10 to K13")
    assert ambiguous.flag
    assert ambiguous.designators[0].ref == "X10 to K13"


def test_main_drawing_matches_ground_truth_rows_and_wires(tmp_path: Path):
    bundle = write_bundle(tmp_path / "fixtures")
    pack = _pack(tmp_path, bundle["main"], bundle["main"].parent / "panel.yaml")
    truth = ground_truth_main()

    assert [{"page": item["page"], "kind": item["kind"]} for item in pack["coverage"]] == truth["coverage"]
    unread = [item for item in pack["coverage"] if item["kind"] == "no_readable_text"]
    assert unread and "OCR" in unread[0]["note"]

    extracted_eq = [
        {
            "page": row["page"],
            "row_index": row["row_index"],
            "fun_ref": row["fun_ref"],
            "description": row["description"],
            "specification": row["specification"],
            "maker": row["maker"],
            "type": row["type"],
            "mounting": row["mounting"],
            "quantity": row["quantity"],
        }
        for row in pack["equipment_rows"]
    ]
    assert extracted_eq == truth["equipment_rows"]

    extracted_np = [
        {
            "page": row["page"],
            "fun_ref": row["fun_ref"],
            "name_plate": row["name_plate"],
            "mounting": row["mounting"],
        }
        for row in pack["nameplate_rows"]
    ]
    assert extracted_np == truth["nameplate_rows"]

    extracted_conn = [
        {
            "page": row["page"],
            "row_index": row["row_index"],
            "strip": row["strip"],
            "terminal": row["terminal"],
            "continuation": row["continuation"],
            "spare": row["spare"],
            "cross_ref": row["cross_ref"],
            "termination_b": row["termination_b"],
        }
        for row in pack["connection_rows"]
    ]
    assert extracted_conn == truth["connection_rows"]

    local_and_other = pack["wiring_checks"] + pack["other_panel_checks"]
    wires = [item for item in local_and_other if item["kind"] == "wire"]
    for expected in truth["wires"]:
        match = [
            item
            for item in wires
            if item["probe_a"]["item"] == expected["strip"]
            and item["probe_a"]["pin"] == expected["terminal"]
            and item["probe_b"]["item"] == expected["item"]
            and item["probe_b"]["pin"] == expected["pin"]
        ]
        if not match:
            match = [
                item
                for item in wires
                if item["probe_b"]["item"] == expected["strip"]
                and item["probe_b"]["pin"] == expected["terminal"]
                and item["probe_a"]["item"] == expected["item"]
                and item["probe_a"]["pin"] == expected["pin"]
            ]
        assert match, expected
        assert sorted(match[0]["pages"]) == expected["pages"]
        if expected.get("other_panel"):
            assert match[0]["other_panel"] is True
            assert match[0] in pack["other_panel_checks"]

    links = [item for item in pack["wiring_checks"] if item["kind"] == "link"]
    for expected in truth["links"]:
        match = [
            item
            for item in links
            if {item["probe_a"]["pin"], item["probe_b"]["pin"]} == {expected["a"], expected["b"]}
            and item["probe_a"]["item"] == expected["strip"]
        ]
        assert match, expected
        assert expected["page"] in match[0]["pages"]

    designators = [item["designator"] for item in pack["parts_checks"]]
    assert designators == truth["designators"]
    x10 = next(item for item in pack["parts_checks"] if item["designator"] == "X10")
    assert x10["quantity"] == "to be confirmed"
    assert x10["quantity_note"]
    assert "not the specified quantity" in x10["quantity_note"]
    f1 = next(item for item in pack["parts_checks"] if item["designator"] == "F1")
    assert "Feeder protection relay" in f1["description"]
    blank_type = next(item for item in pack["parts_checks"] if item["designator"] == "X1")
    assert blank_type["type"] == "to be confirmed"

    texts = " ".join(item["text"] for item in pack["findings"])
    assert "Q1" in texts and "mounting" in texts
    assert "K9" in texts
    assert "X30" in texts
    assert "terminal strip X1 " not in texts
    assert "more than once" in texts
    assert "do not list each other" in texts or "no matching destination" in texts
    assert "H1, H2" in texts
    assert "K4" in texts
    assert all("proven" not in item["text"].lower() for item in pack["findings"])

    notes = " ".join(pack["notes"])
    assert "directly between devices" in notes
    assert "parallel path" in notes
    assert "supply voltage" in notes
    assert pack["metadata"]["continuity_limit_ohm"] == 1.0
    assert "should be open" not in json.dumps(pack).lower()

    out = tmp_path / "out"
    assert (out / "panel_technician_sheet.xlsx").is_file()
    assert (out / "panel_technician_sheet.pdf").read_bytes().startswith(b"%PDF")
    book = load_workbook(out / "panel_technician_sheet.xlsx")
    parts = book["Parts check"]
    assert parts["M1"].value == "Result"
    assert parts.data_validations.dataValidation
    wiring = book["Wiring check"]
    assert wiring.data_validations.dataValidation


def test_shifted_scaled_layout_matches_the_same_rows(tmp_path: Path):
    pdf = build_shifted(tmp_path / "shifted.pdf")
    pack = _pack(tmp_path, pdf)
    truth = ground_truth_main()
    extracted_eq = [
        {
            "page": row["page"],
            "row_index": row["row_index"],
            "fun_ref": row["fun_ref"],
            "description": row["description"],
            "specification": row["specification"],
            "maker": row["maker"],
            "type": row["type"],
            "mounting": row["mounting"],
            "quantity": row["quantity"],
        }
        for row in pack["equipment_rows"]
    ]
    assert extracted_eq == truth["equipment_rows"]
    extracted_conn = [
        {
            "page": row["page"],
            "row_index": row["row_index"],
            "strip": row["strip"],
            "terminal": row["terminal"],
            "continuation": row["continuation"],
            "spare": row["spare"],
            "cross_ref": row["cross_ref"],
            "termination_b": row["termination_b"],
        }
        for row in pack["connection_rows"]
    ]
    assert extracted_conn == truth["connection_rows"]
    assert pack["metadata"]["continuity_limit_text"] == "Record reading; limit to be confirmed"


def test_unparseable_equipment_list_names_the_page(tmp_path: Path):
    pdf = build_unparseable(tmp_path / "bad.pdf")
    try:
        run_panel(pdf, tmp_path / "out")
    except PanelParseError as exc:
        assert exc.page == 1
        assert "Page 1" in str(exc)
    else:
        raise AssertionError("unparseable table must not produce a pack")


def test_cli_panel_writes_pack_and_run_is_unchanged(tmp_path: Path):
    pdf = build_main(tmp_path / "panel.pdf")
    code = cli_mod.main(["panel", str(pdf), "--out", str(tmp_path / "panel-out")])
    assert code == 0
    assert (tmp_path / "panel-out" / "panel_pack.json").is_file()
    parser_help = cli_mod.main
    assert parser_help
    standin = ROOT / "tests" / "fixtures" / "standin_lte_breakout"
    run_code = cli_mod.main(
        [
            "run",
            str(standin),
            "--bom",
            str(standin / "bom_kicad.csv"),
            "--board-config",
            str(standin / "board.yaml"),
            "--out",
            str(tmp_path / "pcb-out"),
        ]
    )
    assert run_code == 0
    assert (tmp_path / "pcb-out" / "solver_ir.json").is_file()


def test_missing_limit_does_not_invent_a_continuity_ohm(tmp_path: Path):
    pdf = build_main(tmp_path / "panel.pdf")
    pack = _pack(tmp_path, pdf)
    assert pack["metadata"]["continuity_limit_ohm"] is None
    assert pack["wiring_checks"]
    assert all(
        item["limit_text"] == "Record reading; limit to be confirmed" for item in pack["wiring_checks"]
    )
