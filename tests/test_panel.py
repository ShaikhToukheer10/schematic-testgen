"""Panel drawing PDF flow: classification, tables, checks, and outputs."""

from __future__ import annotations

import json
from pathlib import Path

import pdfplumber
from openpyxl import load_workbook

from testgen import cli as cli_mod
from testgen.panel.designators import expand_designators
from testgen.panel.errors import PanelError, PanelParseError
from testgen.panel.pipeline import run_panel
from tests.fixtures.build_example_panel_layout import build_layout, layout_ground_truth
from tests.fixtures.build_example_panel_layout import equipment_rows, nameplate_rows
from tests.fixtures.build_inset_panel_layout import build_inset_layout
from tests.fixtures.build_panel_pdfs import (
    Drawing,
    build_main,
    build_shifted,
    build_two_unparseable,
    build_unparseable,
    ground_truth_main,
    write_bundle,
)

ROOT = Path(__file__).resolve().parents[1]


def _pack(tmp_path: Path, pdf: Path, config: Path | None = None) -> dict:
    out = tmp_path / "out"
    run_panel(pdf, out, config)
    return json.loads((out / "panel_pack.json").read_text(encoding="utf-8"))


def _equipment_view(rows: list[dict]) -> list[dict]:
    return [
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
        for row in rows
    ]


def _connection_view(rows: list[dict]) -> list[dict]:
    return [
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
        for row in rows
    ]


def _wire_key(item: dict) -> tuple:
    ends = tuple(
        sorted(
            [
                (item["probe_a"]["item"], item["probe_a"]["pin"]),
                (item["probe_b"]["item"], item["probe_b"]["pin"]),
            ]
        )
    )
    return (ends, tuple(sorted(item["pages"])), item["other_panel"])


def test_designator_expansion_groups_ranges_and_suffixes():
    grouped = expand_designators("K1, K2, K3")
    assert [item.ref for item in grouped.designators] == ["K1", "K2", "K3"]
    pair = expand_designators("X1 & S1")
    assert [item.ref for item in pair.designators] == ["X1", "S1"]
    ranged = expand_designators("X10 to X13")
    assert [item.ref for item in ranged.designators] == ["X10", "X11", "X12", "X13"]
    letters = expand_designators("AB, C-M1, C-M2")
    assert [item.ref for item in letters.designators] == ["AB", "C-M1", "C-M2"]
    single = expand_designators("PB")
    assert [item.ref for item in single.designators] == ["PB"]
    assert single.grouped is False
    mixed = expand_designators("BRIDGE, X10, X20 to X23")
    assert [item.ref for item in mixed.designators] == ["BRIDGE", "X10", "X20", "X21", "X22", "X23"]
    suffixed = expand_designators("F1(87B)")
    assert suffixed.designators[0].ref == "F1"
    assert suffixed.designators[0].function_code == "87B"
    ambiguous = expand_designators("X10 to K13")
    assert ambiguous.flag
    assert ambiguous.designators[0].ref == "X10 to K13"


def _assert_pack_matches(pack: dict, truth: dict) -> None:
    assert [{"page": item["page"], "kind": item["kind"]} for item in pack["coverage"]] == truth["coverage"]
    assert _equipment_view(pack["equipment_rows"]) == truth["equipment_rows"]
    if "nameplate_rows" in truth:
        extracted_np = [
            {
                "page": row["page"],
                "row_index": row.get("row_index", index),
                "fun_ref": row["fun_ref"],
                "name_plate": row["name_plate"],
                "mounting": row["mounting"],
            }
            for index, row in enumerate(pack["nameplate_rows"], start=1)
        ]
        expected_np = []
        for index, row in enumerate(truth["nameplate_rows"], start=1):
            expected_np.append(
                {
                    "page": row["page"],
                    "row_index": row.get("row_index", index),
                    "fun_ref": row["fun_ref"],
                    "name_plate": row["name_plate"],
                    "mounting": row["mounting"],
                }
            )
        assert extracted_np == expected_np
    assert _connection_view(pack["connection_rows"]) == truth["connection_rows"]
    wires = [item for item in pack["wiring_checks"] + pack["other_panel_checks"] if item["kind"] == "wire"]
    got_wires = sorted(_wire_key(item) for item in wires)
    expected_wires = []
    for expected in truth["wires"]:
        ends = tuple(sorted([(expected["strip"], expected["terminal"]), (expected["item"], expected["pin"])]))
        expected_wires.append((ends, tuple(sorted(expected["pages"])), bool(expected.get("other_panel"))))
    assert got_wires == sorted(expected_wires)
    links = [item for item in pack["wiring_checks"] if item["kind"] == "link"]
    got_links = sorted(
        (
            item["probe_a"]["item"],
            tuple(sorted((item["probe_a"]["pin"], item["probe_b"]["pin"]), key=lambda value: (len(value), value))),
            tuple(item["pages"]),
        )
        for item in links
    )
    expected_links = sorted(
        (
            item["strip"],
            tuple(sorted((item["a"], item["b"]), key=lambda value: (len(value), value))),
            (item["page"],),
        )
        for item in truth["links"]
    )
    assert got_links == expected_links
    assert [item["designator"] for item in pack["parts_checks"]] == truth["designators"]
    if "findings" in truth:
        assert [item["text"] for item in pack["findings"]] == truth["findings"]
    for strip in truth.get("no_links_on", []):
        assert not any(item["probe_a"]["item"] == strip for item in links)
    texts = " ".join(item["text"] for item in pack["findings"])
    for ref in truth.get("not_missing", []):
        assert f"designator {ref} " not in texts
    if any(row["strip"] == "BRIDGE" for row in pack["connection_rows"]):
        assert "do not list each other" not in texts


def test_main_drawing_matches_ground_truth_rows_and_wires(tmp_path: Path):
    bundle = write_bundle(tmp_path / "fixtures")
    pack = _pack(tmp_path, bundle["main"], bundle["main"].parent / "panel.yaml")
    truth = ground_truth_main()
    _assert_pack_matches(pack, truth)
    unread = [item for item in pack["coverage"] if item["kind"] == "no_readable_text"]
    assert unread and "OCR" in unread[0]["note"]
    x10 = next(item for item in pack["parts_checks"] if item["designator"] == "X10")
    assert x10["quantity"] == "to be confirmed"
    assert x10["quantity_note"] and "not the specified quantity" in x10["quantity_note"]
    h1 = next(item for item in pack["parts_checks"] if item["designator"] == "H1")
    assert h1["quantity"] == "to be confirmed"
    assert next(row for row in pack["equipment_rows"] if row["fun_ref"] == "H1, H2")["quantity"] == ", ,"
    texts = " ".join(item["text"] for item in pack["findings"])
    assert "K9" in texts
    assert "X30" in texts
    assert "terminal strip X1 " not in texts
    assert pack["metadata"]["panel_name"] == "Example Panel A"
    assert pack["metadata"]["revision"] == "A"
    out = tmp_path / "out"
    assert (out / "panel_technician_sheet.xlsx").is_file()
    book = load_workbook(out / "panel_technician_sheet.xlsx")
    assert book["Parts check"].data_validations.dataValidation
    assert book["Wiring check"].data_validations.dataValidation


def test_shifted_scaled_layout_matches_the_same_rows(tmp_path: Path):
    pdf = build_shifted(tmp_path / "example_panel_shifted.pdf")
    pack = _pack(tmp_path, pdf)
    truth = ground_truth_main()
    assert _equipment_view(pack["equipment_rows"]) == truth["equipment_rows"]
    assert _connection_view(pack["connection_rows"]) == truth["connection_rows"]
    assert pack["metadata"]["panel_name"] == "to be confirmed"
    assert pack["metadata"]["revision"] == "to be confirmed"
    assert pack["metadata"]["continuity_limit_text"] == "Record reading; limit to be confirmed"


def test_real_layout_matches_every_row_wire_link_and_finding(tmp_path: Path):
    pdf = build_layout(tmp_path / "example_panel_layout.pdf")
    pack = _pack(tmp_path, pdf)
    truth = layout_ground_truth()
    _assert_pack_matches(pack, truth)
    blank = pack["nameplate_rows"][0]
    assert blank["fun_ref"] == ""
    assert blank["note"]
    bridge = next(item for item in pack["parts_checks"] if item["designator"] == "BRIDGE")
    assert bridge["quantity_note"] and "Counted 3 terminals" in bridge["quantity_note"]
    x10 = next(item for item in pack["parts_checks"] if item["designator"] == "X10")
    assert x10["quantity_note"] and "Counted 6 terminals" in x10["quantity_note"]
    texts = " ".join(item["text"] for item in pack["findings"])
    assert "not found on the equipment list" not in texts
    assert "do not list each other" not in texts
    assert "does not match" not in texts


def test_shifted_real_layout_matches_the_same_rows(tmp_path: Path):
    pdf = build_layout(tmp_path / "example_panel_layout_shifted.pdf", scale=0.9, shift=(12.0, 8.0))
    pack = _pack(tmp_path, pdf)
    truth = layout_ground_truth()
    assert _equipment_view(pack["equipment_rows"]) == truth["equipment_rows"]
    assert _connection_view(pack["connection_rows"]) == truth["connection_rows"]
    links = [item for item in pack["wiring_checks"] if item["kind"] == "link"]
    assert len(links) == 3


def test_unparseable_pages_are_all_reported(tmp_path: Path):
    pdf = build_unparseable(tmp_path / "bad.pdf")
    try:
        run_panel(pdf, tmp_path / "out")
    except PanelError as exc:
        assert "Page 1" in str(exc)
    else:
        raise AssertionError("unparseable table must not produce a pack")
    assert not (tmp_path / "out" / "panel_pack.json").exists()
    pair = build_two_unparseable(tmp_path / "bad-two.pdf")
    try:
        run_panel(pair, tmp_path / "out-two")
    except PanelError as exc:
        message = str(exc)
        assert "Page 1" in message and "Page 2" in message
    else:
        raise AssertionError("both unreadable pages must be reported")


def test_cli_panel_writes_pack_and_run_is_unchanged(tmp_path: Path):
    pdf = build_main(tmp_path / "example_panel.pdf")
    code = cli_mod.main(["panel", str(pdf), "--out", str(tmp_path / "panel-out")])
    assert code == 0
    pack = json.loads((tmp_path / "panel-out" / "panel_pack.json").read_text(encoding="utf-8"))
    assert pack["metadata"]["panel_name"] == "to be confirmed"
    assert "example_panel" not in pack["metadata"]["panel_name"]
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
    pdf = build_main(tmp_path / "example_panel.pdf")
    pack = _pack(tmp_path, pdf)
    assert pack["metadata"]["continuity_limit_ohm"] is None
    assert pack["wiring_checks"]
    assert all(
        item["limit_text"] == "Record reading; limit to be confirmed" for item in pack["wiring_checks"]
    )


def test_unreadable_nameplate_continues_and_is_listed(tmp_path: Path):
    from tests.fixtures.build_panel_pdfs import _equipment_page, equipment_sheet_1

    broken = Drawing()
    _equipment_page(broken, "EL01", equipment_sheet_1(), "EQUIPMENT LIST")
    broken.start("NAME PLATE LIST", "NP01")
    broken.set_font("Helvetica", size=11)
    broken.set_xy(30, 40)
    broken.cell(text="EQUIPMENT DESIGNATION   NAME PLATE   MOUNTING")
    broken.set_xy(30, 50)
    broken.cell(text="K1   K1 AUX RELAY   DIN rail")
    path = tmp_path / "nameplate-unread.pdf"
    broken.output(path)
    pack = _pack(tmp_path, path)
    note = next(item for item in pack["coverage"] if item["page"] == 2)
    assert "not read" in note["note"]
    assert any("name plate list was not read" in item["text"] for item in pack["findings"])
    assert pack["equipment_rows"]


def test_pdf_text_is_left_aligned_and_uses_confirmed_title(tmp_path: Path):
    pdf = build_main(tmp_path / "example_panel.pdf")
    run_panel(pdf, tmp_path / "out")
    with pdfplumber.open(tmp_path / "out" / "panel_technician_sheet.pdf") as document:
        text = "\n".join(page.extract_text() or "" for page in document.pages)
    assert "to be confirmed" in text
    assert "example_panel" not in text
    assert "rev A" not in text


def _inset_pack(tmp_path: Path, scale: float = 1.0, shift: tuple[float, float] = (0.0, 0.0)) -> dict:
    pdf = build_inset_layout(tmp_path / "inset_panel_layout.pdf", scale=scale, shift=shift)
    return _pack(tmp_path, pdf)


def _link_set(pack: dict) -> set[tuple[str, str, str]]:
    return {
        (
            item["probe_a"]["item"],
            *sorted((item["probe_a"]["pin"], item["probe_b"]["pin"]), key=lambda v: (len(v), v)),
        )
        for item in pack["wiring_checks"]
        if item["kind"] == "link"
    }


INSET_LINKS = {
    # Bracket from terminal 2 to terminal 3, drawn across the continuation row of terminal 2.
    ("X10", "2", "3"),
    ("X10", "3", "4"),
    ("X10", "4", "5"),
    # Jumpers between terminals that are not next to each other.
    ("X20", "1", "3"),
    ("X20", "2", "4"),
}


def _assert_inset(pack: dict) -> None:
    assert [row["fun_ref"] for row in pack["equipment_rows"]] == [row[0] for row in equipment_rows()]
    plates = {row["fun_ref"]: row["name_plate"] for row in pack["nameplate_rows"]}
    assert len(pack["nameplate_rows"]) == len(nameplate_rows())
    assert plates["K1"] == "K1 AUX RELAY"
    rows = pack["connection_rows"]
    assert [(row["strip"], row["terminal"], row["continuation"]) for row in rows if row["page"] == 6] == [
        ("X10", "1", False),
        ("X10", "2", False),
        ("X10", "2", True),
        ("X10", "3", False),
        ("X10", "4", False),
        ("X10", "5", False),
        ("X10", "6", False),
    ]
    other = next(row for row in rows if row["page"] == 6 and row["terminal"] == "2" and not row["continuation"])
    assert other["termination_b"]["panel"] == "=ZZ-9"
    assert _link_set(pack) == INSET_LINKS
    for designator in ("BRIDGE", "X10", "X20"):
        part = next(item for item in pack["parts_checks"] if item["designator"] == designator)
        assert part["quantity_note"] and "from the connection table on the drawing" in part["quantity_note"]
    texts = " ".join(item["text"] for item in pack["findings"])
    assert "could not be matched" not in texts
    assert "not found on the equipment list" not in texts


def test_inset_layout_with_title_block_rules_and_drawn_links(tmp_path: Path):
    _assert_inset(_inset_pack(tmp_path))


def test_shifted_scaled_inset_layout(tmp_path: Path):
    _assert_inset(_inset_pack(tmp_path, scale=0.85, shift=(15.0, 10.0)))
