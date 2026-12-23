"""Pydantic models for the panel technician pack."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PageKind = Literal[
    "equipment_list",
    "connection_table",
    "name_plate_list",
    "other",
    "no_readable_text",
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PageCoverage(_Frozen):
    page: int
    kind: PageKind
    readable_text: bool
    note: str


class EquipmentRow(_Frozen):
    page: int
    row_index: int
    fun_ref: str
    description: str
    specification: str
    maker: str
    type: str
    mounting: str
    quantity: str
    designators: list[str]
    expansion_flag: str | None = None


class NameplateRow(_Frozen):
    page: int
    row_index: int
    fun_ref: str
    name_plate: str
    mounting: str
    note: str | None = None


class Destination(_Frozen):
    panel: str
    item: str
    pin: str

    def label(self) -> str:
        bits = [part for part in (self.panel, self.item, self.pin) if part]
        return " ".join(bits)

    def is_empty(self) -> bool:
        return not (self.panel or self.item or self.pin)


class ConnectionRow(_Frozen):
    page: int
    row_index: int
    strip_panel: str
    strip: str
    terminal: str | None
    continuation: bool
    spare: bool
    cable: str
    level: str
    link_group: str | None
    link_partners: list[str] = Field(default_factory=list)
    cross_ref: str
    termination_a: Destination
    termination_b: Destination


class PartsCheck(_Frozen):
    id: str
    sequence: int
    designator: str
    grouped: bool
    source_fun_ref: str
    page: int
    row_index: int
    description: str
    specification: str
    maker: str
    type: str
    mounting: str
    quantity: str
    quantity_note: str | None = None
    result_choices: list[str] = Field(default_factory=lambda: ["Ok", "Missing", "Mismatch"])
    as_mounted: str = ""
    remarks: str = ""
    flags: list[str] = Field(default_factory=list)


class ProbePoint(_Frozen):
    panel: str
    item: str
    pin: str
    label: str


class WiringCheck(_Frozen):
    id: str
    sequence: int
    kind: Literal["wire", "link"]
    probe_a: ProbePoint
    probe_b: ProbePoint
    pages: list[int]
    cross_refs: list[str]
    instruction: str
    limit_text: str
    other_panel: bool = False
    result_choices: list[str] = Field(default_factory=lambda: ["Pass", "Fail"])
    reading: str = ""
    remarks: str = ""


class Finding(_Frozen):
    id: str
    pages: list[int]
    text: str


class PanelMetadata(_Frozen):
    schema_version: str = "1.0"
    source_pdf: str
    panel_name: str
    revision: str
    project: str
    panel_ref: str
    continuity_limit_ohm: float | None = None
    continuity_limit_text: str
    complete: bool


class PanelPack(_Frozen):
    metadata: PanelMetadata
    coverage: list[PageCoverage]
    equipment_rows: list[EquipmentRow]
    nameplate_rows: list[NameplateRow]
    connection_rows: list[ConnectionRow]
    parts_checks: list[PartsCheck]
    wiring_checks: list[WiringCheck]
    other_panel_checks: list[WiringCheck]
    findings: list[Finding]
    notes: list[str]
