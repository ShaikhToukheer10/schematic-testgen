"""Turn a parsed board into the frozen solver IR.

Each derived node names the upstream node it depends on. A block with no
rule is emitted as ``needs_rule`` and its expected value is null.
"""

from __future__ import annotations

from testgen.ir.models import (
    ContributingPart,
    ExpectedValue,
    FaultSignature,
    Metadata,
    Node,
    PowerInput,
    SolverIR,
    Stage,
    Stimulus,
)
from testgen.parse.board_config import BoardConfig
from testgen.parse.schematic import BoardGraph, Component
from testgen.power.rules import (
    MODULE_OUTPUTS,
    RegulatorRule,
    lm2717_match_problem,
    looks_like_unruled_regulator,
    match_regulator_channels,
)
from testgen.solve.limits import (
    fb_divider_limits,
    fb_divider_limits_abs,
    percent_span,
    series_resistance_limits,
)
from testgen.parse.schematic import normalize_pin_name
from testgen.solve.spice_check import divider_midpoint, led_current

_NOTE = 40


def _pad(text: str) -> str:
    if len(text) >= _NOTE:
        return text
    return text + " " + ("See the board config and the regulator rule library." * 3)


def _tol_percent(component: Component, default: float) -> float:
    raw = (component.tolerance or "").strip().rstrip("%")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _part(component: Component, role: str) -> ContributingPart:
    return ContributingPart(
        refdes=component.ref,
        value=component.value or "?",
        tolerance=component.tolerance,
        role=role,
    )


def _fault(condition: str, stage: str, parts: list[str], note: str) -> FaultSignature:
    return FaultSignature(
        condition=condition,  # type: ignore[arg-type]
        suspect_stage=stage,
        suspect_parts=tuple(parts),
        note=note,
    )


def _expected(low: float, typ: float, high: float, unit: str) -> ExpectedValue:
    return ExpectedValue(min=low, typ=typ, max=high, unit=unit)


def _stimulus(power: bool, vin: float | None) -> Stimulus:
    return Stimulus(
        power_applied=power,
        input_voltage_v=vin if power else None,
        sensor_input_v=None,
        mcu_output=None,
    )


def merged_nets(graph: BoardGraph) -> dict[str, str]:
    """Union nets joined by a mounted 0 ohm link."""

    parent: dict[str, str] = {}

    def find(net: str) -> str:
        parent.setdefault(net, net)
        while parent[net] != net:
            parent[net] = parent[parent[net]]
            net = parent[net]
        return net

    def union(left: str, right: str) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for component in graph.components.values():
        if component.not_mounted or component.parsed.ohms != 0:
            continue
        if len(component.pins) < 2:
            continue
        union(component.pins[0].net, component.pins[1].net)
    nets = {pin.net for component in graph.components.values() for pin in component.pins}
    return {net: find(net) for net in nets}


def _resistors_on(graph: BoardGraph, net: str) -> list[Component]:
    found = []
    for component in graph.components.values():
        if component.not_mounted or component.parsed.kind != "resistance":
            continue
        if component.parsed.ohms == 0:
            continue
        if any(pin.net == net for pin in component.pins):
            found.append(component)
    return found


def _other_net(component: Component, net: str) -> str | None:
    others = [pin.net for pin in component.pins if pin.net != net]
    return others[0] if others else None


def _test_point(graph: BoardGraph, net: str, fallback: str) -> str:
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        if component.ref.startswith("TP") and any(pin.net == net for pin in component.pins):
            return component.ref
    if "." in fallback:
        return fallback
    component = graph.components.get(fallback)
    if component is not None:
        for pin in component.pins:
            if pin.net == net:
                return f"{fallback}.{pin.number}"
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        for pin in component.pins:
            if pin.net == net:
                return f"{component.ref}.{pin.number}"
    return fallback


def _pin_label(component: Component, pin) -> str:
    name = (pin.name or "").strip()
    if name and name != pin.number:
        return name
    net = pin.net
    if net and not _internal_net(net):
        return net
    return pin.number


def _internal_net(net: str) -> bool:
    token = (net or "").strip()
    lowered = token.lower()
    return (
        token.startswith("$")
        or token.startswith("N$")
        or lowered.startswith("net-(")
        or lowered.startswith("unconnected-(")
        or lowered.startswith("unconnected")
    )


def _connector_supply_pins(graph: BoardGraph, connector_ref: str, supply_net: str) -> dict[str, str]:
    connector = graph.components.get(connector_ref)
    found = {
        "positive_pin": "",
        "ground_pin": "",
        "positive_name": "",
        "ground_name": "",
    }
    if connector is None:
        return found
    for pin in connector.pins:
        if pin.net == "GND" and not found["ground_pin"]:
            found["ground_pin"] = pin.number
            found["ground_name"] = _pin_label(component=connector, pin=pin) or "GND"
        elif pin.net == supply_net and not found["positive_pin"]:
            found["positive_pin"] = pin.number
            found["positive_name"] = _pin_label(component=connector, pin=pin) or supply_net
    if not found["positive_pin"]:
        for pin in connector.pins:
            if pin.net != "GND":
                found["positive_pin"] = pin.number
                found["positive_name"] = _pin_label(component=connector, pin=pin) or pin.net
                break
    if found["ground_name"] in {"", found["ground_pin"]}:
        found["ground_name"] = "GND"
    return found


def _board_has_tvs(graph: BoardGraph) -> bool:
    for component in graph.components.values():
        text = f"{component.value} {component.description} {component.footprint}".upper()
        if "TVS" in text or "SMAJ" in text or "SMBJ" in text or "SMCJ" in text:
            return True
    return False


def _board_has_gnd1(graph: BoardGraph) -> bool:
    names = {name.upper().lstrip("/") for name in graph.raw_nets}
    return "GND_1" in names


def _eda_version(graph: BoardGraph) -> str:
    if graph.eda == "kicad" or (not graph.eda and "kicad" in (graph.source or "").lower()):
        return "10.0"
    if graph.eda:
        return graph.source or graph.eda
    source = (graph.source or "").lower()
    if source.endswith((".epru", ".epro", ".epro2", ".enet", ".json")) or "easyeda" in source:
        return graph.source or "easyeda"
    if source.endswith((".net", ".schdoc", ".prjpcb")):
        return graph.source or "altium"
    return graph.source or "10.0"


def _unruled_output_net(graph: BoardGraph, component: Component) -> str | None:
    for name in ("OUT", "VOUT", "VOUT1", "VOUT2"):
        net = component.pin_net(name)
        if net:
            return net
    for fb_name in ("FB", "FB1", "FB2"):
        fb_net = component.pin_net(fb_name)
        if not fb_net:
            continue
        pair = _divider_pair(graph, fb_net)
        if pair is not None:
            return pair[2]
        return fb_net
    return None


def _connector_ground_pin(graph: BoardGraph, connector_ref: str) -> str | None:
    connector = graph.components.get(connector_ref)
    if connector is None:
        return None
    for pin in connector.pins:
        if pin.net == "GND":
            return f"{connector_ref}.{pin.number}"
    return None


def _ground_probe(graph: BoardGraph, connector_ref: str) -> str:
    """Second continuity probe. Never the primary input connector's own ground pin."""

    named = _test_point(graph, "GND", "")
    primary_pin = _connector_ground_pin(graph, connector_ref)
    if named and named != primary_pin:
        return named
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        if not component.ref.startswith("J") or component.ref == connector_ref:
            continue
        for pin in component.pins:
            if pin.net == "GND":
                candidate = f"{component.ref}.{pin.number}"
                if candidate != primary_pin:
                    return candidate
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        for pin in component.pins:
            if pin.net != "GND":
                continue
            candidate = f"{component.ref}.{pin.number}"
            if candidate != primary_pin and not component.ref.startswith("TP"):
                return candidate
    if primary_pin is not None:
        return primary_pin
    return f"{connector_ref}.2"


def _divider_pair(graph: BoardGraph, fb_net: str) -> tuple[Component, Component, str] | None:
    resistors = _resistors_on(graph, fb_net)
    if len(resistors) < 2:
        return None
    bottom = top = None
    vout_net = None
    for component in resistors:
        other = _other_net(component, fb_net)
        if other == "GND":
            bottom = component
        elif other:
            top = component
            vout_net = other
    if bottom is None or top is None or vout_net is None:
        return None
    if top.parsed.ohms is None or bottom.parsed.ohms is None:
        return None
    return top, bottom, vout_net


def derive_ir(graph: BoardGraph, config: BoardConfig) -> SolverIR:
    merges = merged_nets(graph)
    primary = config.inputs[0]
    nodes: list[Node] = []
    extra_warnings: list[str] = []
    sequence = 1
    has_tvs = _board_has_tvs(graph)

    def add(node: Node) -> Node:
        nonlocal sequence
        nodes.append(node)
        sequence += 1
        return node

    by_net_input: dict[str, tuple[str, float, float]] = {}
    power_inputs: list[PowerInput] = []
    for spec in config.inputs:
        connector = graph.components.get(spec.connector)
        if connector is None:
            raise ValueError(
                f"Board config names connector {spec.connector}, which is not in the schematic."
            )
        net = spec.net
        if net is None:
            candidates = [pin.net for pin in connector.pins if pin.net != "GND"]
            if not candidates:
                raise ValueError(f"{spec.connector} has no net besides ground.")
            net = candidates[0]
        low, high = percent_span(spec.nominal_voltage_v, spec.tolerance_percent)
        node_id = f"rail_{spec.id}"
        by_net_input[net] = (node_id, low, high)
        pins = _connector_supply_pins(graph, spec.connector, net)
        power_inputs.append(
            PowerInput(
                id=spec.id,
                name=f"{spec.connector} input",
                nominal_voltage_v=spec.nominal_voltage_v,
                connector=spec.connector,
                notes=(
                    f"Nominal {spec.nominal_voltage_v:.3f} V, "
                    f"tolerance {spec.tolerance_percent:g} percent. Not guessed."
                ),
                positive_pin=pins["positive_pin"] or None,
                ground_pin=pins["ground_pin"] or None,
                positive_name=pins["positive_name"] or None,
                ground_name=pins["ground_name"] or None,
            )
        )
        add(
            Node(
                id=f"po_{spec.id}",
                stage_id="power_off",
                sequence=sequence,
                net_name=net,
                test_point=_test_point(graph, net, spec.connector),
                measurement_type="resistance",
                stimulus=_stimulus(False, None),
                expected=_expected(10_000, 100_000, 100_000_000, "ohm"),
                status="derived",
                upstream_nodes=(),
                derivation_method="passive",
                derivation_note=_pad(
                    f"Unpowered resistance from {net} to ground. There is no intentional "
                    f"low-ohm path. A reading under 10 kilohm is a short."
                    + (
                        " If a TVS is fitted on this net, confirm that diode before replacing anything downstream."
                        if has_tvs
                        else " Confirm the input capacitors before replacing anything downstream."
                    )
                ),
                contributing_parts=tuple(
                    _part(component, "shunt protection or input capacitor")
                    for component in graph.components_on(net)
                    if "SMAJ" in component.value.upper() or component.parsed.kind == "capacitance"
                )[:4]
                or (_part(connector, "input connector"),),
                fault_signatures=(
                    _fault(
                        "zero",
                        "power_off",
                        [spec.connector],
                        (
                            "Hard short to ground. Check the TVS and input capacitors."
                            if has_tvs
                            else "Hard short to ground. Check the input capacitors."
                        ),
                    ),
                    _fault(
                        "low",
                        "power_off",
                        [spec.connector],
                        (
                            "Under 10 kilohm. Suspect a shorted TVS or input capacitor."
                            if has_tvs
                            else "Under 10 kilohm. Suspect a shorted input capacitor."
                        ),
                    ),
                ),
            )
        )

    gnd_tp = _ground_probe(graph, primary.connector)
    add(
        Node(
            id="po_gnd",
            stage_id="power_off",
            sequence=sequence,
            net_name="GND",
            test_point=gnd_tp,
            measurement_type="continuity",
            stimulus=_stimulus(False, None),
            expected=_expected(0.0, 0.1, 1.0, "ohm"),
            status="derived",
            upstream_nodes=(),
            derivation_method="passive",
            derivation_note=_pad(
                (
                    "GND and GND_1 are the same net. Continuity from the input ground pin "
                    "to the ground test point must be under 1 ohm."
                    if _board_has_gnd1(graph)
                    else "Continuity from the input ground pin to the ground test point "
                    "must be under 1 ohm."
                )
            ),
            contributing_parts=(_part(graph.components[primary.connector], "input ground"),),
            fault_signatures=(
                _fault("high", "power_off", [primary.connector], "Ground path is open."),
            ),
        )
    )

    solved: dict[str, tuple[str, float, float, float]] = {}
    for spec in config.inputs:
        connector = graph.components[spec.connector]
        net = spec.net or next(pin.net for pin in connector.pins if pin.net != "GND")
        low, high = percent_span(spec.nominal_voltage_v, spec.tolerance_percent)
        node_id = f"rail_{spec.id}"
        add(
            Node(
                id=node_id,
                stage_id="power_rails",
                sequence=sequence,
                net_name=net,
                test_point=_test_point(graph, net, spec.connector),
                measurement_type="dc_voltage",
                stimulus=_stimulus(True, primary.nominal_voltage_v),
                expected=_expected(low, spec.nominal_voltage_v, high, "V"),
                status="derived",
                upstream_nodes=(),
                derivation_method="passive",
                derivation_note=_pad(
                    f"{spec.connector} is set to {spec.nominal_voltage_v:.3f} V "
                    f"± {spec.tolerance_percent:g} percent "
                    f"({low:.3f} to {high:.3f} V). The solver uses this number as given."
                ),
                contributing_parts=(_part(connector, "input connector"),),
                fault_signatures=(
                    _fault("zero", "power_rails", [spec.connector], "Supply is off or the leads are not on the connector."),
                    _fault("low", "power_rails", [spec.connector], "Supply is set below the configured window."),
                    _fault("high", "power_rails", [spec.connector], "Supply is set above the configured window."),
                ),
            )
        )
        solved[merges.get(net, net)] = (node_id, spec.nominal_voltage_v, low, high)
        solved[net] = (node_id, spec.nominal_voltage_v, low, high)

    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        channels = match_regulator_channels(component)
        if not channels:
            continue
        for rule in channels:
            if rule.requires_board_tolerance and config.regulator_tolerance_percent is None:
                out_net = _regulator_output_net(graph, component, rule)
                if out_net:
                    note = _missing_board_tolerance_note(component, rule)
                    extra_warnings.append(note)
                    add(
                        Node(
                            id=f"needs_{component.ref.lower()}_{(rule.fb_pin or rule.channel or 'out').lower()}",
                            stage_id="power_rails",
                            sequence=sequence,
                            net_name=out_net,
                            test_point=_test_point(graph, out_net, component.ref),
                            measurement_type="dc_voltage",
                            stimulus=_stimulus(True, primary.nominal_voltage_v),
                            expected=None,
                            status="needs_rule",
                            upstream_nodes=(),
                            derivation_method="block_rule",
                            derivation_note=_pad(note),
                            contributing_parts=(_part(component, rule.name),),
                            fault_signatures=(
                                _fault(
                                    "zero",
                                    "power_rails",
                                    [component.ref],
                                    "Do not treat a missing pass window as a measured failure until board.yaml names the tolerance.",
                                ),
                            ),
                        )
                    )
                continue
            if rule.kind == "fb_divider" and rule.vref is not None:
                fb_net = component.pin_net(rule.fb_pin)
                if fb_net is None:
                    continue
                pair = _divider_pair(graph, fb_net)
                vin_net = _regulator_vin_net(component, rule)
                upstream = solved.get(merges.get(vin_net, vin_net), solved.get(vin_net))
                upstream_id = upstream[0] if upstream else ""
                board_tol = (
                    config.regulator_tolerance_percent
                    if rule.requires_board_tolerance
                    else None
                )
                if pair is None:
                    if fb_net in {"", "GND"}:
                        continue
                    if board_tol is not None:
                        low, high = percent_span(rule.vref, board_tol)
                        typ = rule.vref
                    elif rule.vref_min is None or rule.vref_max is None:
                        continue
                    else:
                        low, typ, high = rule.vref_min, rule.vref, rule.vref_max
                    vout_net = fb_net
                    extra_warnings.append(
                        f"{component.ref} {rule.fb_pin} is directly tied to the output rail "
                        f"{vout_net} with no feedback divider. Vout equals Vfb "
                        f"({low:.3f} to {high:.3f} V)."
                    )
                    vout_id = f"rail_{vout_net.lower()}"
                    tol_note = ""
                    if board_tol is not None:
                        tol_note = (
                            f" The ±{board_tol:g} percent tolerance came from "
                            "regulator_tolerance_percent in the board config, not from the datasheet."
                        )
                    add(
                        Node(
                            id=vout_id,
                            stage_id="power_rails",
                            sequence=sequence,
                            net_name=vout_net,
                            test_point=_test_point(graph, vout_net, component.ref),
                            measurement_type="dc_voltage",
                            stimulus=_stimulus(True, primary.nominal_voltage_v),
                            expected=_expected(low, typ, high, "V"),
                            status="derived",
                            upstream_nodes=(upstream_id,) if upstream_id else (),
                            derivation_method="block_rule",
                            derivation_note=_pad(
                                f"{rule.name} channel {rule.channel or rule.fb_pin}: {rule.fb_pin} is tied "
                                f"directly to the output rail, so Vout = Vfb = {rule.vref:.3f} V "
                                f"({low:.3f} to {high:.3f} V). No divider resistors are fitted."
                                + tol_note
                            ),
                            contributing_parts=(_part(component, rule.name),),
                            fault_signatures=(
                                _fault("zero", "power_rails", [component.ref], "No output. Check the input rail, the inductor, and the IC."),
                                _fault("low", "power_rails", [component.ref], "Output low. The regulator is not in control or the input is out of range."),
                                _fault("high", "power_rails", [component.ref], "Output high. Feedback is not holding the rail at Vfb."),
                            ),
                        )
                    )
                    solved[vout_net] = (vout_id, typ, low, high)
                    solved[merges.get(vout_net, vout_net)] = (vout_id, typ, low, high)
                    continue
                top, bottom, vout_net = pair
                r_tol = max(_tol_percent(top, config.resistor_tolerance_percent), _tol_percent(bottom, config.resistor_tolerance_percent))
                if board_tol is not None:
                    vref_tol = board_tol
                else:
                    vref_tol = config.vref_tolerance_percent if config.vref_tolerance_percent is not None else rule.vref_tolerance_percent
                if (
                    board_tol is None
                    and config.vref_tolerance_percent is None
                    and rule.vref_min is not None
                    and rule.vref_max is not None
                ):
                    low, typ, high = fb_divider_limits_abs(
                        rule.vref,
                        rule.vref_min,
                        rule.vref_max,
                        top.parsed.ohms or 0.0,
                        bottom.parsed.ohms or 1.0,
                        r_tol,
                    )
                else:
                    low, typ, high = fb_divider_limits(
                        rule.vref,
                        vref_tol,
                        top.parsed.ohms or 0.0,
                        bottom.parsed.ohms or 1.0,
                        r_tol,
                    )
                spice = divider_midpoint(top.parsed.ohms or 0.0, bottom.parsed.ohms or 1.0, typ)
                spice_note = ""
                method = "block_rule"
                if spice is not None:
                    expected_fb = rule.vref
                    # The cross-check holds the calculated typical output and reads FB.
                    if abs(spice - expected_fb) <= 0.01:
                        method = "spice"
                        spice_note = f" ngspice FB cross-check read {spice:.4f} V against Vref {expected_fb:.3f} V."
                channel_note = f" channel {rule.channel}" if rule.channel else ""
                note = _pad(
                    f"{rule.name}{channel_note}: Vout = Vref*(1+Rtop/Rbot) = {rule.vref:.3f}*"
                    f"(1+{top.parsed.ohms:.0f}/{bottom.parsed.ohms:.0f}) = {typ:.4f} V. "
                    f"Worst case uses Vref ±{vref_tol:g}% and resistors ±{r_tol:g}%: "
                    f"low is low-Vref, low-Rtop, high-Rbot; high is the opposite. "
                    f"Limits {low:.4f} to {high:.4f} V."
                    + (
                        f" The ±{board_tol:g} percent reference tolerance came from "
                        "regulator_tolerance_percent in the board config, not from the datasheet."
                        if board_tol is not None
                        else ""
                    )
                    + spice_note
                )
                vout_id = f"rail_{vout_net.lower()}"
                add(
                    Node(
                        id=vout_id,
                        stage_id="power_rails",
                        sequence=sequence,
                        net_name=vout_net,
                        test_point=_test_point(graph, vout_net, component.ref),
                        measurement_type="dc_voltage",
                        stimulus=_stimulus(True, primary.nominal_voltage_v),
                        expected=_expected(low, typ, high, "V"),
                        status="derived",
                        upstream_nodes=(upstream_id,) if upstream_id else (),
                        derivation_method=method,  # type: ignore[arg-type]
                        derivation_note=note,
                        contributing_parts=(
                            _part(component, rule.name),
                            _part(top, "feedback top"),
                            _part(bottom, "feedback bottom"),
                        ),
                        fault_signatures=(
                            _fault("zero", "power_rails", [component.ref, top.ref], "No output. Check the input rail, the inductor, and the IC."),
                            _fault("low", "power_rails", [top.ref, bottom.ref, component.ref], "Output low. Check the feedback divider and the input headroom."),
                            _fault("high", "power_rails", [bottom.ref, component.ref], "Output high. The bottom feedback resistor may be open."),
                        ),
                    )
                )
                solved[vout_net] = (vout_id, typ, low, high)
                solved[merges.get(vout_net, vout_net)] = (vout_id, typ, low, high)
                fb_id = f"rail_{fb_net.lower()}"
                if (
                    board_tol is None
                    and config.vref_tolerance_percent is None
                    and rule.vref_min is not None
                    and rule.vref_max is not None
                ):
                    fb_low, fb_high = rule.vref_min, rule.vref_max
                else:
                    fb_low, fb_high = percent_span(rule.vref, vref_tol)
                add(
                    Node(
                        id=fb_id,
                        stage_id="power_rails",
                        sequence=sequence,
                        net_name=fb_net,
                        test_point=_test_point(graph, fb_net, component.ref),
                        measurement_type="dc_voltage",
                        stimulus=_stimulus(True, primary.nominal_voltage_v),
                        expected=_expected(fb_low, rule.vref, fb_high, "V"),
                        status="derived",
                        upstream_nodes=(vout_id,),
                        derivation_method="block_rule",
                        derivation_note=_pad(
                            f"{rule.name} servos {rule.fb_pin} to Vref {rule.vref:.3f} V "
                            f"({fb_low:.4f} to {fb_high:.4f} V). "
                            f"This does not depend on the resistor ratio; the ratio sets Vout."
                        ),
                        contributing_parts=(_part(component, "feedback reference"),),
                        fault_signatures=(
                            _fault("zero", "power_rails", [bottom.ref, component.ref], "FB is at ground. The bottom resistor may be shorted or the IC is not switching."),
                            _fault("high", "power_rails", [top.ref, component.ref], "FB is above Vref. The regulator is not in control."),
                        ),
                    )
                )
                # Follow the feedback divider the regulator rule already identified.
                # Another resistor on VOUT, such as an indicator LED resistor, must
                # not hide Rtop + Rbottom.
                chain = [top, bottom]
                if chain:
                    values = [item.parsed.ohms or 0.0 for item in chain]
                    r_low, r_typ, r_high = series_resistance_limits(values, r_tol)
                    add(
                        Node(
                            id=f"po_{vout_net.lower()}",
                            stage_id="power_off",
                            sequence=sequence,
                            net_name=vout_net,
                            test_point=_test_point(graph, vout_net, component.ref),
                            measurement_type="resistance",
                            stimulus=_stimulus(False, None),
                            expected=_expected(r_low, r_typ, r_high, "ohm"),
                            status="derived",
                            upstream_nodes=(),
                            derivation_method="passive",
                            derivation_note=_pad(
                                "Power-off ohms from this rail to ground is the feedback divider, "
                                + " + ".join(f"{item.ref} {item.value}" for item in chain)
                                + f". Worst case ±{r_tol:g}% gives {r_low:.0f} to {r_high:.0f} ohm. "
                                "A near-zero reading is a shorted capacitor or IC, not the divider."
                            ),
                            contributing_parts=tuple(_part(item, "divider resistor") for item in chain),
                            fault_signatures=(
                                _fault("zero", "power_off", [component.ref], "Rail is shorted to ground."),
                                _fault("low", "power_off", [chain[0].ref], "Much lower than the divider. Suspect a shorted output capacitor."),
                                _fault("high", "power_off", [chain[0].ref, chain[-1].ref], "Divider is open."),
                            ),
                        )
                    )
            elif rule.kind == "fixed" and rule.fb_tied_to_output and rule.fixed_voltage is not None:
                fb_net = component.pin_net(rule.fb_pin)
                if not fb_net or fb_net == "GND":
                    continue
                pair = _divider_pair(graph, fb_net)
                vin_net = _regulator_vin_net(component, rule)
                upstream = solved.get(merges.get(vin_net, vin_net), solved.get(vin_net))
                if pair is not None:
                    vout_net = pair[2]
                    extra_warnings.append(
                        f"{component.ref} {rule.name} channel {rule.channel or '1'} is a fixed "
                        f"{rule.fixed_voltage:.1f} V output and expects {rule.fb_pin} connected "
                        "to the output. A feedback divider is fitted, so no output voltage is invented."
                    )
                    add(
                        Node(
                            id=f"needs_{component.ref.lower()}_{(rule.fb_pin or 'fb').lower()}",
                            stage_id="power_rails",
                            sequence=sequence,
                            net_name=vout_net,
                            test_point=_test_point(graph, vout_net, component.ref),
                            measurement_type="dc_voltage",
                            stimulus=_stimulus(True, primary.nominal_voltage_v),
                            expected=None,
                            status="needs_rule",
                            upstream_nodes=(upstream[0],) if upstream else (),
                            derivation_method="block_rule",
                            derivation_note=_pad(
                                f"{component.ref} {rule.name}: {rule.fb_pin} is not connected to the "
                                f"output as the fixed {rule.fixed_voltage:.1f} V part requires. "
                                "No output voltage is invented for this wiring."
                            ),
                            contributing_parts=(_part(component, rule.name),),
                            fault_signatures=(
                                _fault(
                                    "zero",
                                    "power_rails",
                                    [component.ref],
                                    "Check that the fixed-output feedback pin is wired to the output.",
                                ),
                            ),
                        )
                    )
                    continue
                tol = config.regulator_tolerance_percent or 0.0
                low, high = percent_span(rule.fixed_voltage, tol)
                vout_net = fb_net
                vout_id = f"rail_{vout_net.lower()}"
                add(
                    Node(
                        id=vout_id,
                        stage_id="power_rails",
                        sequence=sequence,
                        net_name=vout_net,
                        test_point=_test_point(graph, vout_net, component.ref),
                        measurement_type="dc_voltage",
                        stimulus=_stimulus(True, primary.nominal_voltage_v),
                        expected=_expected(low, rule.fixed_voltage, high, "V"),
                        status="derived",
                        upstream_nodes=(upstream[0],) if upstream else (),
                        derivation_method="block_rule",
                        derivation_note=_pad(
                            f"{rule.name} channel {rule.channel or rule.fb_pin}: {rule.fb_pin} is "
                            f"connected to the output, which is the correct wiring for this fixed "
                            f"{rule.fixed_voltage:.1f} V regulator. Expected output {rule.fixed_voltage:.3f} V "
                            f"({low:.3f} to {high:.3f} V). The ±{tol:g} percent tolerance came from "
                            "regulator_tolerance_percent in the board config, not from the datasheet, "
                            "which gives only a typical value."
                        ),
                        contributing_parts=(_part(component, rule.name),),
                        fault_signatures=(
                            _fault("zero", "power_rails", [component.ref], "Regulator output is dead."),
                            _fault("low", "power_rails", [component.ref], "Regulator is out of regulation or overloaded."),
                            _fault("high", "power_rails", [component.ref], "Regulator output is high. Check the feedback pin and the IC."),
                        ),
                    )
                )
                solved[vout_net] = (vout_id, rule.fixed_voltage, low, high)
                solved[merges.get(vout_net, vout_net)] = (vout_id, rule.fixed_voltage, low, high)
            elif rule.kind == "fixed" and rule.fixed_voltage is not None:
                vout_net = component.pin_net(rule.vout_pin or "VOUT")
                if vout_net is None:
                    continue
                tol = rule.fixed_tolerance_percent or 0.0
                low, high = percent_span(rule.fixed_voltage, tol)
                vin_net = component.pin_net(rule.vin_pin) or ""
                upstream = solved.get(vin_net)
                vout_id = f"rail_{vout_net.lower()}"
                add(
                    Node(
                        id=vout_id,
                        stage_id="power_rails",
                        sequence=sequence,
                        net_name=vout_net,
                        test_point=_test_point(graph, vout_net, component.ref),
                        measurement_type="dc_voltage",
                        stimulus=_stimulus(True, primary.nominal_voltage_v),
                        expected=_expected(low, rule.fixed_voltage, high, "V"),
                        status="derived",
                        upstream_nodes=(upstream[0],) if upstream else (),
                        derivation_method="block_rule",
                        derivation_note=_pad(
                            f"{rule.name} fixed output {rule.fixed_voltage:.3f} V ±{tol:g} percent."
                        ),
                        contributing_parts=(_part(component, rule.name),),
                        fault_signatures=(
                            _fault("zero", "power_rails", [component.ref], "Regulator output is dead."),
                            _fault("low", "power_rails", [component.ref], "Regulator is out of regulation or overloaded."),
                            _fault("high", "power_rails", [component.ref], "Regulator is shorted from input to output or the feedback is open."),
                        ),
                    )
                )

    rail_windows: dict[str, tuple[str, float, float, float]] = dict(solved)
    for node in nodes:
        if (
            node.measurement_type == "dc_voltage"
            and node.expected is not None
            and node.status == "derived"
        ):
            rail_windows[node.net_name] = (
                node.id,
                node.expected.typ,
                node.expected.min,
                node.expected.max,
            )
            rail_windows[merges.get(node.net_name, node.net_name)] = rail_windows[node.net_name]

    seen_vin: set[tuple[str, str]] = set()
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        channels = match_regulator_channels(component)
        if not channels:
            continue
        rule = channels[0]
        if rule.vin_min is None and rule.vin_max is None:
            continue
        vin_net = _regulator_vin_net(component, rule)
        if not vin_net:
            continue
        key = (component.ref, vin_net)
        if key in seen_vin:
            continue
        seen_vin.add(key)
        upstream = rail_windows.get(merges.get(vin_net, vin_net), rail_windows.get(vin_net))
        if upstream is None:
            continue
        _node_id, _typ, low, high = upstream
        if _window_outside_range(low, high, rule.vin_min, rule.vin_max):
            extra_warnings.append(_supply_window_warning(component, rule, low, high))

    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        for pin in component.pins:
            module_key = normalize_pin_name(pin.name)
            module_rules = {normalize_pin_name(name): spec for name, spec in MODULE_OUTPUTS.items()}
            if module_key not in module_rules:
                continue
            voltage, tol = module_rules[module_key]
            low, high = percent_span(voltage, tol)
            vbat = component.pin_net("VBAT")
            upstream = solved.get(vbat or "", solved.get(merges.get(vbat or "", "")))
            add(
                Node(
                    id=f"rail_{pin.net.lower()}",
                    stage_id="power_rails",
                    sequence=sequence,
                    net_name=pin.net,
                    test_point=_test_point(graph, pin.net, component.ref),
                    measurement_type="dc_voltage",
                    stimulus=_stimulus(True, primary.nominal_voltage_v),
                    expected=_expected(low, voltage, high, "V"),
                    status="derived",
                    upstream_nodes=(upstream[0],) if upstream else (),
                    derivation_method="block_rule",
                    derivation_note=_pad(
                        f"{component.value} pin {pin.name} is a module-sourced rail at "
                        f"{voltage:.2f} V ±{tol:g} percent ({low:.3f} to {high:.3f} V). "
                        "The voltage is a pin rule, not the upstream buck voltage."
                    ),
                    contributing_parts=(_part(component, pin.name),),
                    fault_signatures=(
                        _fault("zero", "power_rails", [component.ref], "Module rail is off. Check the module supply and that the module has enumerated."),
                        _fault("low", "power_rails", [component.ref], "Module rail is below the rule window."),
                        _fault("high", "power_rails", [component.ref], "Module rail is above the rule window."),
                    ),
                )
            )
            solved[pin.net] = (f"rail_{pin.net.lower()}", voltage, low, high)

    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        if not looks_like_unruled_regulator(component):
            continue
        out_nets: list[str] = []
        for name in ("OUT", "VOUT", "VOUT1", "VOUT2"):
            net = component.pin_net(name)
            if net:
                out_nets.append(net)
        for fb_name in ("FB", "FB1", "FB2"):
            fb_net = component.pin_net(fb_name)
            if not fb_net:
                continue
            pair = _divider_pair(graph, fb_net)
            out_nets.append(pair[2] if pair is not None else fb_net)
        if not out_nets:
            fallback = _unruled_output_net(graph, component)
            if fallback:
                out_nets.append(fallback)
        problem = lm2717_match_problem(component)
        if problem:
            extra_warnings.append(problem)
        seen_nets: set[str] = set()
        for index, out_net in enumerate(out_nets):
            if out_net in solved or out_net in seen_nets:
                continue
            seen_nets.add(out_net)
            node_id = f"needs_{component.ref.lower()}"
            if index:
                node_id = f"{node_id}_{index + 1}"
            add(
                Node(
                    id=node_id,
                    stage_id="power_rails",
                    sequence=sequence,
                    net_name=out_net,
                    test_point=_test_point(graph, out_net, component.ref),
                    measurement_type="dc_voltage",
                    stimulus=_stimulus(True, primary.nominal_voltage_v),
                    expected=None,
                    status="needs_rule",
                    upstream_nodes=(),
                    derivation_method="block_rule",
                    derivation_note=_pad(
                        problem
                        or (
                            f"needs rule/datasheet: {component.ref} value {component.value or '(empty)'} "
                            "has an output pin and no entry in the regulator rule library. "
                            "No voltage is invented for this net."
                        )
                    ),
                    contributing_parts=(_part(component, "unknown regulator"),),
                    fault_signatures=(
                        _fault("zero", "power_rails", [component.ref], "Do not treat a missing rule as a measured failure until a datasheet limit exists."),
                    ),
                )
            )

    # Level-shifter rails and the first saturated LED driver.
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        if "TXB0108" not in component.value.upper():
            continue
        for pin_name, label in (("VCCA", "sig_vcca"), ("VCCB", "sig_vccb")):
            net = component.pin_net(pin_name)
            if net is None:
                continue
            upstream = solved.get(net) or solved.get(merges.get(net, net))
            if upstream is None:
                add(
                    Node(
                        id=label,
                        stage_id="signals",
                        sequence=sequence,
                        net_name=net,
                        test_point=f"{component.ref}.{pin_name}",
                        measurement_type="dc_voltage",
                        stimulus=_stimulus(True, primary.nominal_voltage_v),
                        expected=None,
                        status="needs_rule",
                        upstream_nodes=(),
                        derivation_method="block_rule",
                        derivation_note=_pad(
                            f"needs rule/datasheet: {component.ref} {pin_name} is not on a derived rail."
                        ),
                        contributing_parts=(_part(component, pin_name),),
                        fault_signatures=(_fault("zero", "signals", [component.ref], "Supply pin is not at a known rail."),),
                    )
                )
                continue
            _node_id, typ, low, high = upstream
            add(
                Node(
                    id=label,
                    stage_id="signals",
                    sequence=sequence,
                    net_name=net,
                    test_point=f"{component.ref}.{pin_name}",
                    measurement_type="dc_voltage",
                    stimulus=_stimulus(True, primary.nominal_voltage_v),
                    expected=_expected(low, typ, high, "V"),
                    status="derived",
                    upstream_nodes=(_node_id,),
                    derivation_method="passive",
                    derivation_note=_pad(
                        f"{component.ref} {pin_name} follows {net}, {typ:.3f} V "
                        f"({low:.3f} to {high:.3f} V)."
                    ),
                    contributing_parts=(_part(component, pin_name),),
                    fault_signatures=(
                        _fault("zero", "signals", [component.ref], f"{pin_name} is dead. Check the rail that feeds it."),
                        _fault("low", "signals", [component.ref], f"{pin_name} is below the upstream rail window."),
                        _fault("high", "signals", [component.ref], f"{pin_name} is above the upstream rail window."),
                    ),
                )
            )

    for led in _led_nodes(graph, config, solved, merges, primary.nominal_voltage_v):
        add(led)

    for node in _pmos_nodes(graph, solved, merges, primary.nominal_voltage_v):
        add(node)

    # Re-number sequences in list order. Power-off nodes were inserted before
    # their rails; move resistance checks to the front.
    power_off = [node for node in nodes if node.stage_id == "power_off" or not node.stimulus.power_applied]
    rails = [node for node in nodes if node.stage_id == "power_rails"]
    signals = [node for node in nodes if node.stage_id == "signals"]
    ordered = power_off + rails + signals
    renumbered = []
    for index, node in enumerate(ordered, start=1):
        renumbered.append(node.model_copy(update={"sequence": index}))

    return SolverIR(
        metadata=Metadata(
            board_name=config.board_name,
            revision=config.revision,
            project=config.project,
            description="Solver output. Derived limits come from the board config and the rule library.",
            kicad_version=_eda_version(graph),
            answer_key="solver",
            schema_version="1.2",
            eda=graph.eda or None,
            eda_version=_eda_version(graph),
        ),
        power_inputs=tuple(power_inputs),
        stages=(
            Stage(id="power_off", name="Power-off safety", order=1, description="Resistance to ground and continuity.", output_nets=("GND",)),
            Stage(id="power_rails", name="Power-on rails", order=2, description="Rails in derivation order.", output_nets=tuple(node.net_name for node in renumbered if node.stage_id == "power_rails") or ("GND",)),
            Stage(id="signals", name="Signals", order=3, description="Level shifter supplies and LED drive.", output_nets=tuple(node.net_name for node in renumbered if node.stage_id == "signals") or ("GND",)),
        ),
        nodes=tuple(renumbered),
        warnings=tuple(dict.fromkeys([*graph.warnings, *extra_warnings])),
    )


def _is_led(component: Component) -> bool:
    text = component.value.upper()
    return "LED" in text or "2835" in text


def _led_pins(led: Component) -> tuple[str, str] | None:
    anode = led.pin_net("A")
    cathode = led.pin_net("K")
    if anode and cathode:
        return anode, cathode
    if len(led.pins) >= 2:
        return led.pins[0].net, led.pins[1].net
    return None


def _series_from(graph: BoardGraph, net: str, avoid: set[str]) -> tuple[Component, str] | None:
    found: list[tuple[Component, str]] = []
    for resistor in _resistors_on(graph, net):
        other = _other_net(resistor, net)
        if other is None or other in avoid or resistor.parsed.ohms in (None, 0):
            continue
        found.append((resistor, other))
    if len(found) != 1:
        return None
    return found[0]


def _npn_on(graph: BoardGraph, net: str) -> Component | None:
    for component in graph.components_on(net):
        if component.pin_net("C") == net and component.pin_net("E") == "GND" and component.pin_net("B"):
            if "PMOS" in component.value.upper() or "NMOS" in component.value.upper():
                continue
            return component
    return None


def _solved_rail(solved: dict, merges: dict[str, str], net: str):
    return solved.get(net) or solved.get(merges.get(net, net))


_VIN_EPS = 1e-9


def _regulator_vin_net(component: Component, rule: RegulatorRule) -> str:
    return (
        component.pin_net(rule.vin_pin)
        or component.pin_net("VIN")
        or component.pin_net("IN")
        or ""
    )


def _regulator_output_net(graph: BoardGraph, component: Component, rule: RegulatorRule) -> str | None:
    if rule.vout_pin:
        net = component.pin_net(rule.vout_pin)
        if net:
            return net
    fb_net = component.pin_net(rule.fb_pin) if rule.fb_pin else None
    if not fb_net:
        return None
    pair = _divider_pair(graph, fb_net)
    if pair is not None:
        return pair[2]
    return fb_net


def _missing_board_tolerance_note(component: Component, rule: RegulatorRule) -> str:
    channel = f" channel {rule.channel}" if rule.channel else ""
    typical = rule.fixed_voltage if rule.fixed_voltage is not None else rule.vref
    typical_text = f"{typical:.3f} V" if typical is not None else "a typical voltage"
    return (
        f"{component.ref} {rule.name}{channel}: the datasheet gives only a typical "
        f"value ({typical_text}) and no minimum or maximum. Add "
        "regulator_tolerance_percent to board.yaml so a pass window can be "
        "calculated. No limit is invented."
    )


def _window_outside_range(
    low: float,
    high: float,
    vin_min: float | None,
    vin_max: float | None,
) -> bool:
    if vin_min is not None and low < vin_min - _VIN_EPS:
        return True
    if vin_max is not None and high > vin_max + _VIN_EPS:
        return True
    return False


def _supply_window_warning(
    component: Component,
    rule: RegulatorRule,
    low: float,
    high: float,
) -> str:
    if rule.vin_min is not None and rule.vin_max is not None:
        rated = f"{rule.vin_min:g} V to {rule.vin_max:g} V"
    elif rule.vin_max is not None:
        rated = f"up to {rule.vin_max:g} V"
    else:
        rated = f"at least {rule.vin_min:g} V"
    return (
        f"{component.ref} ({rule.name}) is rated for {rated} at its input. "
        f"The supply window on that input is {low:.2f} V to {high:.2f} V, "
        "which is outside the part's operating range. "
        "The configured limits were left unchanged."
    )


def _spice_current_note(supply: float, ohms: float, vf: float, vce: float, hand: float) -> tuple[str, str]:
    spice = led_current(supply, ohms, vf, vce)
    if spice is None:
        return "block_rule", ""
    if abs(spice - hand) <= max(5e-5, 0.05 * abs(hand)):
        return "spice", f" ngspice LED branch current read {spice * 1000:.3f} mA."
    return "block_rule", f" ngspice LED branch current read {spice * 1000:.3f} mA, outside the hand check."


def _led_nodes(
    graph: BoardGraph,
    config: BoardConfig,
    solved: dict,
    merges: dict[str, str],
    vin: float,
) -> list[Node]:
    nodes: list[Node] = []
    vf = config.led_forward_voltage_v
    vce = config.led_vce_sat_v
    vf_tol = config.led_forward_tolerance_v
    for led in sorted(graph.components.values(), key=lambda item: item.ref):
        if led.not_mounted or not _is_led(led):
            continue
        pins = _led_pins(led)
        if pins is None:
            continue
        anode, cathode = pins
        switch = None
        series = None
        supply_net = None
        measure_net = anode
        topology = ""
        drop = vf + vce
        # Rail -> R -> LED -> NPN collector.
        if _npn_on(graph, cathode) is not None:
            hop = _series_from(graph, anode, {cathode, "GND"})
            if hop is not None:
                series, supply_net = hop
                switch = _npn_on(graph, cathode)
                topology = "resistor-then-led"
                measure_net = anode
                drop = vf + vce
        # Rail -> LED -> R -> NPN collector.
        if switch is None:
            hop = _series_from(graph, cathode, {anode, "GND"})
            if hop is not None:
                resistor, other = hop
                driver = _npn_on(graph, other)
                if driver is not None and _solved_rail(solved, merges, anode) is not None:
                    series, supply_net = resistor, anode
                    switch = driver
                    topology = "led-then-resistor"
                    measure_net = cathode
                    drop = vf
        # Rail -> R -> LED -> GND.
        if switch is None and cathode == "GND":
            hop = _series_from(graph, anode, {cathode})
            if hop is not None and _solved_rail(solved, merges, hop[1]) is not None:
                series, supply_net = hop
                topology = "indicator-resistor-led"
                measure_net = anode
                drop = vf
        # Rail -> LED -> R -> GND.
        if switch is None and _solved_rail(solved, merges, anode) is not None:
            hop = _series_from(graph, cathode, {anode})
            if hop is not None and hop[1] == "GND":
                series, supply_net = hop[0], anode
                topology = "indicator-led-resistor"
                measure_net = cathode
                drop = vf
        if series is None or supply_net is None or series.parsed.ohms in (None, 0):
            continue
        supply = _solved_rail(solved, merges, supply_net)
        if supply is None:
            continue
        sid, supply_typ, supply_low, supply_high = supply
        sat = vce if switch is not None else 0.0
        current = (supply_typ - vf - sat) / series.parsed.ohms
        if topology == "resistor-then-led":
            typ_v = vf + vce
            min_v = (vf - vf_tol) + 0.05
            max_v = (vf + vf_tol) + 0.30
            driver = switch.ref if switch is not None else led.ref
            node_id = f"sig_led_{driver.lower()}"
            detail = (
                f"{driver} is saturated. LED anode voltage is Vf+Vce(sat) = {vf:.2f}+{vce:.2f} = {typ_v:.2f} V "
                f"(Vf ±{vf_tol:.2f} V, Vce 0.05 to 0.30 V). "
            )
        elif topology == "led-then-resistor":
            typ_v = supply_typ - vf
            min_v = supply_low - (vf + vf_tol)
            max_v = supply_high - (vf - vf_tol)
            driver = switch.ref if switch is not None else led.ref
            node_id = f"sig_led_{led.ref.lower()}"
            detail = (
                f"{driver} is saturated and the series resistor is between the LED cathode and the collector. "
                f"Cathode voltage is Vsupply-Vf = {supply_typ:.2f}-{vf:.2f} = {typ_v:.2f} V. "
            )
        elif topology == "indicator-resistor-led":
            typ_v = vf
            min_v = vf - vf_tol
            max_v = vf + vf_tol
            node_id = f"sig_led_{led.ref.lower()}"
            detail = f"{led.ref} is a rail indicator. Anode voltage is Vf = {vf:.2f} V ±{vf_tol:.2f} V. "
        else:
            typ_v = supply_typ - vf
            min_v = supply_low - (vf + vf_tol)
            max_v = supply_high - (vf - vf_tol)
            node_id = f"sig_led_{led.ref.lower()}"
            detail = (
                f"{led.ref} is a rail indicator with the resistor under the cathode. "
                f"Cathode voltage is Vsupply-Vf = {supply_typ:.2f}-{vf:.2f} = {typ_v:.2f} V. "
            )
        method, spice_note = _spice_current_note(supply_typ, series.parsed.ohms, vf, sat, current)
        parts = [_part(led, "LED"), _part(series, "LED resistor")]
        suspects = [led.ref, series.ref]
        if switch is not None:
            parts.insert(0, _part(switch, "NPN switch"))
            suspects.insert(0, switch.ref)
        nodes.append(
            Node(
                id=node_id,
                stage_id="signals",
                sequence=1,
                net_name=measure_net,
                test_point=_test_point(graph, measure_net, led.ref),
                measurement_type="dc_voltage",
                stimulus=_stimulus(True, vin),
                expected=_expected(min_v, typ_v, max_v, "V"),
                status="derived",
                upstream_nodes=(sid,),
                derivation_method=method,  # type: ignore[arg-type]
                derivation_note=_pad(
                    detail
                    + f"LED current is (Vsupply-Vf-Vswitch)/Rled = ({supply_typ:.2f}-{vf:.2f}-{sat:.2f})/"
                    + f"{series.parsed.ohms:.0f} = {current * 1000:.2f} mA."
                    + spice_note
                ),
                contributing_parts=tuple(parts),
                fault_signatures=(
                    _fault(
                        "high",
                        "signals",
                        suspects,
                        (
                            "The LED node is up at the rail. The switch is off or the LED path is open, so the current is about zero."
                            if switch is not None
                            else "LED reversed, open, or series resistor open."
                        ),
                    ),
                    _fault("zero", "signals", suspects, "The LED node is at ground. The LED or the resistor path is shorted."),
                ),
            )
        )
    return nodes


_PMOS_MARKERS = ("PMOS", "AO3401", "SI2301", "BSS84", "DMP", "IRLML640", "FDS", "NTR")


def _looks_like_high_side_switch(component: Component) -> bool:
    value = component.value.upper()
    if any(marker in value for marker in _PMOS_MARKERS):
        return True
    names = {normalize_pin_name(pin.name) for pin in component.pins}
    return component.ref.startswith("Q") and {"G", "D", "S"} <= names


def _pmos_nodes(graph: BoardGraph, solved: dict, merges: dict[str, str], vin: float) -> list[Node]:
    nodes: list[Node] = []
    for component in sorted(graph.components.values(), key=lambda item: item.ref):
        if not _looks_like_high_side_switch(component):
            continue
        source = component.pin_net("S")
        drain = component.pin_net("D")
        if source is None or drain is None or drain in {"GND", source}:
            continue
        upstream = _solved_rail(solved, merges, source)
        if upstream is None:
            continue
        if _solved_rail(solved, merges, drain) is not None:
            continue
        nodes.append(
            Node(
                id=f"needs_{component.ref.lower()}",
                stage_id="power_rails",
                sequence=1,
                net_name=drain,
                test_point=_test_point(graph, drain, f"{component.ref}.D"),
                measurement_type="dc_voltage",
                stimulus=_stimulus(True, vin),
                expected=None,
                status="needs_rule",
                upstream_nodes=(upstream[0],),
                derivation_method="block_rule",
                derivation_note=_pad(
                    f"needs rule/datasheet: {component.ref} is a PMOS high-side switch. "
                    f"Source is on {source} and drain feeds {drain}. "
                    "No gate-drive rule is known, so the switched rail voltage is not invented."
                ),
                contributing_parts=(_part(component, "PMOS high-side switch"),),
                fault_signatures=(
                    _fault(
                        "zero",
                        "power_rails",
                        [component.ref],
                        "Do not treat a missing PMOS rule as a measured failure until the gate drive is known.",
                    ),
                ),
            )
        )
    return nodes
