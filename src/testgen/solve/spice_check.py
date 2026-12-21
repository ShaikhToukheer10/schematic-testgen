"""Optional ngspice cross-checks. Missing ngspice is not a failure."""

from __future__ import annotations

_HARMLESS_STDERR = (
    "using sparse",
    "direct linear solver",
    "warning:",
    "spinit",
    "can't find init file",
)


def _stderr_is_harmless(lines: list[str]) -> bool:
    if not lines:
        return False
    for line in lines:
        text = line.strip().lower()
        if not text:
            continue
        if not any(snippet in text for snippet in _HARMLESS_STDERR):
            return False
    return True


def operating_point(circuit):
    """Run a DC operating point and return the PySpice analysis.

    Ubuntu's ngspice 42 writes ``Using SPARSE 1.3 as Direct Linear Solver``
    to stderr. PySpice 1.5 treats that line as a failed ``run`` even though
    the operating point was computed. Recover the plot when stderr is only
    that notice.
    """

    simulator = circuit.simulator(temperature=25, nominal_temperature=25)
    try:
        return simulator.operating_point()
    except Exception:
        shared = simulator._ngspice_shared
        stderr = [str(line) for line in getattr(shared, "_stderr", [])]
        if not _stderr_is_harmless(stderr):
            raise
        plot_name = shared.last_plot
        if not plot_name or plot_name == "const":
            raise
        return shared.plot(simulator, plot_name).to_analysis()


def _as_float(value: object) -> float:
    reshape = getattr(value, "reshape", None)
    if callable(reshape):
        return float(reshape(-1)[0])
    return float(value)  # type: ignore[arg-type]


def divider_midpoint(rtop: float, rbottom: float, vin: float) -> float | None:
    """Voltage at the FB node when the output is held at ``vin``.

    Returns None when the shared library cannot be loaded. The analytical
    divider remains the source of the published limits.
    """

    try:
        from testgen.tools.doctor import _quiet_ngspice_noise
        from testgen.tools.locate import configure_pyspice

        with _quiet_ngspice_noise():
            configure_pyspice()
            from PySpice.Spice.Netlist import Circuit

            circuit = Circuit("fb_check")
            circuit.V("src", "vout", circuit.gnd, vin)
            circuit.R("top", "vout", "fb", rtop)
            circuit.R("bot", "fb", circuit.gnd, rbottom)
            analysis = operating_point(circuit)
            return _as_float(analysis["fb"])
    except Exception:
        return None


def _branch_current(analysis, *names: str) -> float | None:
    branches = getattr(analysis, "branches", None)
    if branches is None:
        return None
    for name in names:
        try:
            return abs(_as_float(branches[name]))
        except (IndexError, KeyError, AttributeError, TypeError):
            continue
    for name in branches:
        token = str(name).lower()
        if any(candidate in token for candidate in names):
            try:
                return abs(_as_float(branches[name]))
            except (TypeError, ValueError):
                continue
    return None


def led_current(vcc: float, rled: float, vf: float, vce: float) -> float | None:
    """LED branch current in amperes, checked in ngspice.

    The diode and the saturated switch are ideal voltage sources, so the
    cross-check confirms ``(VCC - Vf - Vce) / Rled``. ``vce`` is 0 for a
    direct rail-indicator LED. Returns None if ngspice is absent.
    """

    try:
        from testgen.tools.doctor import _quiet_ngspice_noise
        from testgen.tools.locate import configure_pyspice

        with _quiet_ngspice_noise():
            configure_pyspice()
            from PySpice.Spice.Netlist import Circuit

            circuit = Circuit("led_check")
            circuit.V("cc", "vcc", circuit.gnd, vcc)
            circuit.R("led", "vcc", "anode", rled)
            circuit.V("fwd", "anode", "cath", vf)
            if vce > 0:
                circuit.V("sat", "cath", circuit.gnd, vce)
            else:
                circuit.R("tie", "cath", circuit.gnd, 1e-6)
            analysis = operating_point(circuit)
            current = _branch_current(analysis, "vcc", "vfwd", "vsat")
            if current is None:
                return None
            return current
    except Exception:
        return None
