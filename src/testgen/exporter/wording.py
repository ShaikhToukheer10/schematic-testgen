"""Deterministic technician wording. No language model is called."""

from __future__ import annotations

import re

from testgen.ir.models import Node, SolverIR

_INTERNAL_NET = re.compile(
    r"^(\$|N\$)|^(Net-\()|^(unconnected[-_(])",
    re.IGNORECASE,
)

SECTION_POWER_OFF = "Power-Off Safety"
SECTION_RAILS = "Power-On Rails"
SECTION_SIGNAL = "Signal & Functional"

SECTION_ORDER = (SECTION_POWER_OFF, SECTION_RAILS, SECTION_SIGNAL)

def readable_net(net: str | None) -> str | None:
    """Return a technician-facing net name, or None when the name is internal."""

    token = (net or "").strip()
    if not token or _INTERNAL_NET.search(token):
        return None
    return token


def probe_target(node: Node) -> str:
    net = readable_net(node.net_name)
    if net:
        return f"{node.test_point} ({net})"
    return node.test_point


def _probe_pin(connector: str, pin: str, name: str | None) -> str:
    label = f"{connector} pin {pin}"
    token = (name or "").strip()
    if token and token != pin:
        return f"{label} ({token})"
    return label


def supply_hookup(ir: SolverIR) -> str:
    """Red/black probe placement from the resolved connector pins."""

    primary = ir.power_inputs[0]
    connector = primary.connector
    pos_pin = primary.positive_pin
    gnd_pin = primary.ground_pin
    pos_name = primary.positive_name or "VIN"
    gnd_name = primary.ground_name or "GND"
    if pos_pin and gnd_pin:
        return (
            f"Red probe on {_probe_pin(connector, pos_pin, pos_name)}, "
            f"black probe on {_probe_pin(connector, gnd_pin, gnd_name)}"
        )
    return (
        f"Red probe on the {connector} supply pin, "
        f"black probe on the {connector} ground pin"
    )


def section_notes(ir: SolverIR) -> dict[str, str]:
    """Section instructions taken from the board's configured inputs."""

    primary = ir.power_inputs[0]
    voltage = f"{primary.nominal_voltage_v:.1f} V"
    secondary = ""
    if len(ir.power_inputs) > 1:
        extras = ", ".join(
            f"{item.connector} at {item.nominal_voltage_v:.1f} V" for item in ir.power_inputs[1:]
        )
        secondary = f" Also apply the other configured inputs: {extras}."
    supply_warnings = supply_window_warnings(ir)
    warning_text = (" " + " ".join(supply_warnings)) if supply_warnings else ""
    return {
        SECTION_POWER_OFF: (
            f"Disconnect the bench supply from {primary.connector} before these steps."
        ),
        SECTION_RAILS: (
            f"Connect the bench supply to {primary.connector}. {supply_hookup(ir)}. "
            f"Set {voltage} and confirm it before the later steps.{secondary}{warning_text}"
        ),
        SECTION_SIGNAL: (
            f"Leave the {voltage} supply on {primary.connector}. "
            "Change other inputs only when the step says so."
        ),
    }


# Blank reference-board template. Filled sheets replace these from the solver IR.
SECTION_NOTES = {
    SECTION_POWER_OFF: "Disconnect the bench supply from the input connector before these steps.",
    SECTION_RAILS: (
        "Connect the bench supply to the input connector named in the board config. "
        "Place the red probe on the supply pin and the black probe on the ground pin of that connector. "
        "Set the configured voltage and confirm it before the later steps."
    ),
    SECTION_SIGNAL: (
        "Leave the configured supply on. Change other inputs only when the step says so."
    ),
}

RAIL_NETS = frozenset(
    {
        "NET_24V_IN",
        "NET_24V_FUSED",
        "NET_24V_PROT",
        "NET_5V_RAIL",
        "NET_3V3_RAIL",
    }
)

COLUMNS = (
    "Step No.",
    "Test Point",
    "Instrument Setting",
    "Stimulus/Setup",
    "Instruction",
    "Expected Min",
    "Expected Max",
    "Measured Value",
    "Pass/Fail",
    "If Fail Check",
)


def sheet_section(node: Node) -> str:
    if node.stage_id == "signals":
        return SECTION_SIGNAL
    if node.stage_id == "power_rails":
        return SECTION_RAILS
    if node.measurement_type in {"resistance", "continuity"} or not node.stimulus.power_applied:
        return SECTION_POWER_OFF
    if node.measurement_type == "ripple" or node.net_name in RAIL_NETS:
        return SECTION_RAILS
    return SECTION_SIGNAL


def instrument_setting(node: Node) -> str:
    return {
        "dc_voltage": "DC volts",
        "ripple": "Scope AC, 20 mV/div, or meter AC mV",
        "resistance": "Ohms. Supply disconnected.",
        "continuity": "Continuity. Supply disconnected.",
    }[node.measurement_type]


def ground_reference(ir: SolverIR) -> str:
    """Meter ground named on the sheet: a ground test point, else the input ground pin."""

    for node in ir.nodes:
        if node.net_name == "GND" and node.test_point.startswith("TP"):
            return node.test_point
    primary = ir.power_inputs[0].connector
    return f"{primary} ground pin"


def stimulus_text(node: Node, ir: SolverIR | None = None) -> str:
    if not node.stimulus.power_applied:
        return "Bench supply disconnected. Board unpowered."
    if ir is not None and node.stage_id == "power_rails":
        primary = ir.power_inputs[0]
        for spec in ir.power_inputs[1:]:
            if any(
                part.refdes == spec.connector and part.role == "input connector"
                for part in node.contributing_parts
            ):
                return (
                    f"{spec.connector} supply set to {spec.nominal_voltage_v:.1f} V "
                    f"(primary {primary.connector} at {primary.nominal_voltage_v:.1f} V)."
                )
    vin = node.stimulus.input_voltage_v
    if vin is None:
        parts = ["Bench supply on at the voltage in the board config."]
    else:
        parts = [f"Bench supply set to {vin:.1f} V."]
    sensor = node.stimulus.sensor_input_v
    if sensor is not None:
        parts.append(f"Sensor input J3 set to {sensor:.1f} V.")
    if node.stimulus.mcu_output == "low":
        parts.append("MCU input J4 at 0 V, no jumper.")
    elif node.stimulus.mcu_output == "high":
        parts.append(
            "MCU input on: jumper TP4 to TP8, or set a second supply to 3.3 V on J4 pin 1."
        )
    if any(part.role == "NPN switch" for part in node.contributing_parts):
        parts.append("Reading applies when the driver transistor is switched on.")
    return " ".join(parts)


def supply_window_warnings(ir: SolverIR) -> tuple[str, ...]:
    """Warnings that a configured supply window sits outside a regulator input range."""

    return tuple(
        warning
        for warning in ir.warnings
        if "operating range" in warning and "supply window" in warning
    )


def direct_feedback_caution(node: Node) -> str:
    """Plain-language caution when a regulator FB pin is tied to the output."""

    if node.measurement_type != "dc_voltage" or node.expected is None:
        return ""
    note = (node.derivation_note or "").lower()
    if "correct wiring for this fixed" in note:
        return ""
    if "tied directly" not in note and "directly tied" not in note:
        return ""
    low = format_limit(node.expected.min, node.expected.unit)
    high = format_limit(node.expected.max, node.expected.unit)
    extra = ""
    if "lm2717-adj" in note and ("channel 1" in note or "fb1" in note):
        extra = (
            " The fixed 3.3 V LM2717 uses the same pinout and may have been intended."
        )
    return (
        f"Caution: this output is wired to regulate at the reference voltage "
        f"({low} to {high}). A pass only confirms the board matches its wiring. "
        f"Check the intended output voltage with the designer.{extra}"
    )


def instruction(node: Node, ir: SolverIR | None = None) -> str:
    point = node.test_point
    target = probe_target(node)
    if node.status == "needs_rule" or node.expected is None:
        note = (node.derivation_note or "").strip()
        if "board.yaml" in note:
            clean = note.split("See the board config")[0].strip()
            return (
                f"Do not guess a number for {target}. {clean} "
                "This step cannot be tested until that board.yaml value is added."
            )
        return (
            f"Do not guess a number for {target}. "
            "This step needs a datasheet rule before it can be tested."
        )
    if node.measurement_type == "continuity":
        ground = ground_reference(ir) if ir is not None else "the input connector ground pin"
        # The ground test point is the second probe. Using it for both leads
        # would tell the technician to measure TP10 against itself.
        if ir is not None and ground == point:
            ground = f"{ir.power_inputs[0].connector} ground pin"
        return (
            f"Put one meter lead on {ground} and the other on {point}. "
            "The meter should beep. A reading above 1 ohm is a fail."
        )
    if node.measurement_type == "resistance":
        extra = {
            "NET_5V_RAIL": " About 47 ohms is correct. That is preload resistor R7, not a short.",
            "NET_3V3_RAIL": " About 330 ohms is correct. That is load resistor R8, not a short.",
            "NET_OUT_24V": (
                " About 2.2 kilohms is correct. That is load resistor R13. "
                "Near 0 ohms means Q1 is shorted."
            ),
            "NET_24V_PROT": (
                " Wait two seconds for the capacitor to charge. "
                "Under 10 kilohms is a short. A very high reading or OL is a pass."
            ),
        }.get(node.net_name, "")
        return (
            f"Black lead on circuit ground. Red lead on {target}. "
            f"Write the ohms you read.{extra}"
        )
    if node.measurement_type == "ripple":
        return (
            f"Black lead on circuit ground. Red lead on {target}. "
            "Prefer a scope on AC, 20 mV per division. Read peak to peak. "
            "With only a meter, use AC millivolts."
        )
    switched = any(part.role == "NPN switch" for part in node.contributing_parts)
    extra = " This reading applies when the driver transistor is switched on." if switched else ""
    caution = direct_feedback_caution(node)
    suffix = f" {caution}" if caution else ""
    return (
        f"Black lead on circuit ground. Red lead on {target}. "
        f"Meter on DC volts. Write the reading in Measured Value.{extra}{suffix}"
    )


def fail_text(node: Node) -> str:
    order = {"zero": 0, "low": 1, "high": 2}
    chunks: list[str] = []
    for signature in sorted(node.fault_signatures, key=lambda item: order[item.condition]):
        refs = ", ".join(signature.suspect_parts)
        label = {
            "zero": "If the reading is zero",
            "low": "If the reading is low",
            "high": "If the reading is high",
        }[signature.condition]
        chunks.append(f"{label}, check {refs}. {signature.note}")
    return " ".join(chunks)


def format_limit(value: float, unit: str) -> str:
    if unit == "V":
        return f"{value:.2f} V"
    if unit == "mVpp":
        return f"{value:.0f} mVpp"
    if unit == "ohm":
        if value >= 1_000_000:
            return f"{value / 1_000_000:.0f} Mohm"
        if value >= 1000:
            scaled = value / 1000
            text = f"{scaled:.0f}" if scaled == int(scaled) else f"{scaled:.1f}"
            return f"{text} kohm"
        if float(value) == int(value):
            return f"{int(value)} ohm"
        return f"{value:.1f} ohm"
    return f"{value:g} {unit}"
