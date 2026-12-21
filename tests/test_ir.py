"""The hand-written answer key matches the schema, the models, and the BOM."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from testgen.bomload import load_bom
from testgen.graphbuild import build_upstream_graph
from testgen.ir.load import load_solver_ir

ROOT = Path(__file__).resolve().parents[1]
IR_PATH = ROOT / "reference_board" / "expected_ir.json"
SCHEMA_PATH = ROOT / "schemas" / "solver_ir.schema.json"


@pytest.fixture(scope="module")
def raw():
    return json.loads(IR_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ir():
    return load_solver_ir(IR_PATH)


def test_schema_and_model_accept_the_answer_key(raw, schema, ir):
    jsonschema.Draft202012Validator(schema).validate(raw)
    again = type(ir).model_validate(ir.model_dump())
    assert again == ir
    assert ir.metadata.board_name == "24V Industrial Control Interface"
    assert ir.metadata.revision == "A"
    assert ir.metadata.kicad_version == "10.0"


def test_schema_rejects_a_node_missing_its_limits(schema, raw):
    broken = json.loads(json.dumps(raw))
    del broken["nodes"][0]["expected"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(schema).validate(broken)


def test_five_stages_and_the_published_windows(ir):
    stages = sorted(ir.stages, key=lambda stage: stage.order)
    assert [stage.id for stage in stages] == [
        "input_protection",
        "primary_buck",
        "logic_ldo",
        "sensor_conditioning",
        "isolated_output",
    ]
    by_id = {node.id: node for node in ir.nodes}
    prot = by_id["rail_24v_prot"]
    assert (prot.expected.min, prot.expected.typ, prot.expected.max) == (23.20, 23.45, 23.70)
    rail = by_id["rail_5v"]
    assert (rail.expected.min, rail.expected.typ, rail.expected.max) == (4.85, 5.00, 5.15)
    ripple = by_id["rail_5v_ripple"]
    assert ripple.measurement_type == "ripple"
    assert ripple.expected.max == 50
    assert ripple.expected.unit == "mVpp"
    ldo = by_id["rail_3v3"]
    assert (ldo.expected.min, ldo.expected.typ, ldo.expected.max) == (3.20, 3.30, 3.40)
    adc = by_id["adc_5"]
    assert (adc.expected.min, adc.expected.typ, adc.expected.max) == (1.53, 1.56, 1.60)
    assert by_id["adc_10"].expected.typ == 3.13
    assert by_id["adc_10"].expected.min == 3.05
    assert by_id["adc_10"].expected.max == 3.20
    assert by_id["out_on"].expected.typ == 23.40
    assert by_id["out_off"].expected.max == 0.10
    assert by_id["out_off"].expected.min == 0.0


def test_every_node_is_ordered_and_bounded(ir):
    sequences = [node.sequence for node in ir.nodes]
    assert sequences == list(range(1, len(sequences) + 1))
    ids = [node.id for node in ir.nodes]
    assert len(ids) == len(set(ids))
    stage_ids = {stage.id for stage in ir.stages}
    for node in ir.nodes:
        assert node.stage_id in stage_ids
        assert node.expected.min <= node.expected.typ <= node.expected.max
        assert len(node.derivation_note) >= 40
        assert node.fault_signatures


def test_upstream_graph_is_acyclic(ir):
    graph = build_upstream_graph(ir)
    assert graph.number_of_nodes() == len(ir.nodes)
    assert "rail_24v_in" in graph
    assert graph.has_edge("rail_24v_prot", "rail_5v")
    assert graph.has_edge("div_5", "adc_5")


def test_contributing_parts_match_the_bom(ir):
    bom = load_bom(ROOT / "reference_board" / "reference_board_bom.csv")
    values = dict(zip(bom["Reference"], bom["Value"]))
    tolerances = dict(zip(bom["Reference"], bom["Tolerance"]))
    for node in ir.nodes:
        assert node.test_point in values
        for part in node.contributing_parts:
            assert values[part.refdes] == part.value
            if part.tolerance is not None:
                assert tolerances[part.refdes] == part.tolerance
        for signature in node.fault_signatures:
            for refdes in signature.suspect_parts:
                assert refdes in values


def test_power_off_checks_cover_the_rails(ir):
    off = [node for node in ir.nodes if not node.stimulus.power_applied]
    kinds = {(node.net_name, node.measurement_type) for node in off}
    assert ("GND", "continuity") in kinds
    assert ("NET_24V_PROT", "resistance") in kinds
    assert ("NET_5V_RAIL", "resistance") in kinds
    assert ("NET_3V3_RAIL", "resistance") in kinds
    assert ("NET_OUT_24V", "resistance") in kinds
