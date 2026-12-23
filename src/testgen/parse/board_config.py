"""Per-board input voltage. The solver does not invent this number."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class BoardConfigError(Exception):
    """The board config is missing, so no input voltage may be assumed."""


@dataclass(frozen=True)
class InputSpec:
    id: str
    connector: str
    nominal_voltage_v: float
    tolerance_percent: float
    net: str | None = None


@dataclass(frozen=True)
class BoardConfig:
    board_name: str
    revision: str
    project: str
    inputs: tuple[InputSpec, ...]
    resistor_tolerance_percent: float = 1.0
    vref_tolerance_percent: float | None = None
    regulator_tolerance_percent: float | None = None
    led_forward_voltage_v: float = 2.0
    led_forward_tolerance_v: float = 0.2
    led_vce_sat_v: float = 0.2

    def input_for_connector(self, connector: str) -> InputSpec | None:
        for item in self.inputs:
            if item.connector == connector:
                return item
        return None


def _as_inputs(payload: dict) -> list[InputSpec]:
    raw_inputs = payload.get("inputs")
    if raw_inputs is None and "input" in payload:
        raw_inputs = [payload["input"]]
    if not raw_inputs:
        raise BoardConfigError(
            "Board config has no input voltage. Add inputs[].nominal_voltage_v "
            "for each input connector. This tool does not guess the supply."
        )
    specs: list[InputSpec] = []
    for index, item in enumerate(raw_inputs, start=1):
        if "nominal_voltage_v" not in item:
            name = item.get("connector", f"input {index}")
            raise BoardConfigError(
                f"Board config input {name} has no nominal_voltage_v. "
                "This tool does not guess the supply."
            )
        specs.append(
            InputSpec(
                id=str(item.get("id") or f"vin_{index}"),
                connector=str(item["connector"]),
                nominal_voltage_v=float(item["nominal_voltage_v"]),
                tolerance_percent=float(item.get("tolerance_percent", 0.0)),
                net=item.get("net"),
            )
        )
    return specs


def load_board_config(path: Path) -> BoardConfig:
    file = Path(path)
    if not file.is_file():
        raise BoardConfigError(
            f"Board config not found: {file}. Pass --board-config with the "
            "input connector voltage. This tool does not guess."
        )
    text = file.read_text(encoding="utf-8")
    if file.suffix.lower() in {".yaml", ".yml"}:
        import yaml

        payload = yaml.safe_load(text) or {}
    else:
        payload = json.loads(text)
    if not isinstance(payload, dict):
        raise BoardConfigError("Board config must be a JSON or YAML object.")
    led = payload.get("led") or {}
    return BoardConfig(
        board_name=str(payload.get("board_name") or file.stem),
        revision=str(payload.get("revision") or "A"),
        project=str(payload.get("project") or file.stem),
        inputs=tuple(_as_inputs(payload)),
        resistor_tolerance_percent=float(payload.get("resistor_tolerance_percent", 1.0)),
        vref_tolerance_percent=(
            None
            if payload.get("vref_tolerance_percent") is None
            else float(payload["vref_tolerance_percent"])
        ),
        regulator_tolerance_percent=(
            None
            if payload.get("regulator_tolerance_percent") is None
            else float(payload["regulator_tolerance_percent"])
        ),
        led_forward_voltage_v=float(led.get("forward_voltage_v", 2.0)),
        led_forward_tolerance_v=float(led.get("forward_tolerance_v", 0.2)),
        led_vce_sat_v=float(led.get("vce_sat_v", 0.2)),
    )
