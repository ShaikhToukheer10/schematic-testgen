"""Pydantic models for the frozen solver intermediate representation.

Field names match schemas/solver_ir.schema.json. Instances are frozen so a
grounding check can treat the solver output as an immutable answer key.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MeasurementType = Literal["dc_voltage", "ripple", "resistance", "continuity"]
DerivationMethod = Literal["spice", "block_rule", "passive"]
FaultCondition = Literal["low", "high", "zero"]
McuOutput = Literal["low", "high"]
NodeStatus = Literal["derived", "needs_rule"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Metadata(_Frozen):
    board_name: str
    revision: str
    project: str
    description: str
    kicad_version: str
    answer_key: str
    schema_version: str = "1.0"
    eda: str | None = None
    eda_version: str | None = None


class PowerInput(_Frozen):
    id: str
    name: str
    nominal_voltage_v: float
    connector: str
    notes: str
    positive_pin: str | None = None
    ground_pin: str | None = None
    positive_name: str | None = None
    ground_name: str | None = None


class Stage(_Frozen):
    id: str
    name: str
    order: int = Field(ge=1)
    description: str
    output_nets: tuple[str, ...] = Field(min_length=1)


class Stimulus(_Frozen):
    power_applied: bool
    input_voltage_v: float | None = None
    sensor_input_v: float | None = None
    mcu_output: McuOutput | None = None


class ExpectedValue(_Frozen):
    min: float
    typ: float
    max: float
    unit: str


class ContributingPart(_Frozen):
    refdes: str
    value: str
    tolerance: str | None = None
    role: str


class FaultSignature(_Frozen):
    condition: FaultCondition
    suspect_stage: str
    suspect_parts: tuple[str, ...] = Field(min_length=1)
    note: str


class Node(_Frozen):
    id: str
    stage_id: str
    sequence: int = Field(ge=1)
    net_name: str
    test_point: str
    measurement_type: MeasurementType
    stimulus: Stimulus
    expected: ExpectedValue | None = None
    status: NodeStatus = "derived"
    upstream_nodes: tuple[str, ...]
    derivation_method: DerivationMethod
    derivation_note: str = Field(min_length=40)
    contributing_parts: tuple[ContributingPart, ...]
    fault_signatures: tuple[FaultSignature, ...] = Field(min_length=1)


class SolverIR(_Frozen):
    metadata: Metadata
    power_inputs: tuple[PowerInput, ...] = Field(min_length=1)
    stages: tuple[Stage, ...] = Field(min_length=1)
    nodes: tuple[Node, ...] = Field(min_length=1)
    warnings: tuple[str, ...] = ()
