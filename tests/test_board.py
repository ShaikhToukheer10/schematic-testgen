"""Schematic, netlist, and BOM describe the same reference board."""

from __future__ import annotations

import json
from pathlib import Path

from sexpdata import Symbol, loads

from testgen.bomload import load_bom
from testgen.kicad.connectivity import load_pin_nets
from testgen.reference.generate_board import generate

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "reference_board"


def _atom(value):
    return value.value() if isinstance(value, Symbol) else value


def _netlist_pins(text: str) -> dict[tuple[str, str], str]:
    tree = loads(text)
    nets = next(child for child in tree if isinstance(child, list) and child and _atom(child[0]) == "nets")
    found: dict[tuple[str, str], str] = {}
    for net in nets[1:]:
        name = None
        for item in net:
            if isinstance(item, list) and item and _atom(item[0]) == "name":
                name = _atom(item[1])
        assert name
        for item in net:
            if isinstance(item, list) and item and _atom(item[0]) == "node":
                ref = pin = None
                for piece in item:
                    if isinstance(piece, list) and piece and _atom(piece[0]) == "ref":
                        ref = _atom(piece[1])
                    if isinstance(piece, list) and piece and _atom(piece[0]) == "pin":
                        pin = _atom(piece[1])
                found[(ref, pin)] = name
    return found


def test_schematic_is_kicad_10_and_matches_the_project():
    schematic = (BOARD / "reference_board.kicad_sch").read_text(encoding="utf-8")
    assert schematic.lstrip().startswith("(")
    assert "\n  kicad_sch\n" in schematic
    assert "(version 20260306)" in schematic
    assert "(generator \"testgen\")" in schematic
    project = json.loads((BOARD / "reference_board.kicad_pro").read_text(encoding="utf-8"))
    root_uuid = project["sheets"][0][0]
    assert f'(uuid "{root_uuid}")' in schematic
    assert "\r" not in schematic


def test_bom_netlist_and_schematic_agree():
    bom = load_bom(BOARD / "reference_board_bom.csv")
    pins = load_pin_nets(BOARD / "reference_board.kicad_sch")
    netlist = _netlist_pins((BOARD / "reference_board.net").read_text(encoding="utf-8"))
    assert netlist == pins
    schematic_refs = {ref for ref, _pin in pins}
    assert set(bom["Reference"]) == schematic_refs
    values = dict(zip(bom["Reference"], bom["Value"], strict=True))
    assert values["R4"] == "22k"
    assert values["R5"] == "10k"
    assert values["U1"] == "LM2596S-5.0"
    assert values["U2"] == "AMS1117-3.3"
    assert values["U3"] == "LM358"
    assert values["U4"] == "PC817"
    assert values["Q1"] == "IRF9540"
    assert values["D1"] == "SMBJ24A"
    assert values["D2"] == "SS34"
    assert values["F1"] == "2A"
    for column in (
        "Reference",
        "Value",
        "Tolerance",
        "Footprint",
        "Manufacturer Part Number",
        "Description",
    ):
        assert column in bom.columns
    for index in range(1, 13):
        assert f"TP{index}" in schematic_refs
    assert pins[("R4", "1")] == "NET_SENSOR_IN"
    assert pins[("R4", "2")] == "NET_DIV_MID"
    assert pins[("R5", "2")] == "GND"
    assert pins[("U1", "4")] == "NET_5V_RAIL"
    assert pins[("U1", "2")] == "NET_SW"
    assert pins[("Q1", "3")] == "NET_24V_PROT"
    assert pins[("Q1", "2")] == "NET_OUT_24V"
    assert pins[("D2", "1")] == "NET_24V_PROT"
    assert {pins[("U3", str(pin))] for pin in (1, 2)} == {"NET_ADC_CH0"}


def test_generator_matches_the_committed_files():
    before = {
        name: (BOARD / name).read_bytes()
        for name in (
            "reference_board.kicad_sch",
            "reference_board.kicad_pro",
            "reference_board.net",
            "reference_board_bom.csv",
        )
    }
    generate(ROOT)
    after = {name: (BOARD / name).read_bytes() for name in before}
    assert after == before
