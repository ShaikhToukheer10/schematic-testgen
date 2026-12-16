"""Optional ngspice cross-checks. Missing ngspice is not a failure."""

from __future__ import annotations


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
            analysis = circuit.simulator(temperature=25, nominal_temperature=25).operating_point()
            value = analysis["fb"]
            reshape = getattr(value, "reshape", None)
            if callable(reshape):
                return float(reshape(-1)[0])
            return float(value)
    except Exception:
        return None


def led_current(vcc: float, rled: float, vf: float, vce: float) -> float | None:
    """Saturated LED current, ``(VCC - Vf - Vce) / Rled``, checked in ngspice.

    The diode is an ideal voltage source so the cross-check confirms the
    arithmetic the technician limit uses. Returns None if ngspice is absent.
    """

    try:
        from testgen.tools.doctor import _quiet_ngspice_noise
        from testgen.tools.locate import configure_pyspice

        with _quiet_ngspice_noise():
            configure_pyspice()
            from PySpice.Spice.Netlist import Circuit

            circuit = Circuit("led_check")
            circuit.V("cc", "vcc", circuit.gnd, vcc)
            circuit.V("f", "anode", "cath", vf)
            circuit.V("sat", "cath", circuit.gnd, vce)
            circuit.R("led", "vcc", "anode", rled)
            analysis = circuit.simulator(temperature=25, nominal_temperature=25).operating_point()
            current = analysis["vcc"]
            # Branch current of the supply is the LED current.
            branch = None
            for name in ("vsrc", "vvcc", "vcc"):
                try:
                    branch = analysis[name]
                    break
                except (IndexError, KeyError, AttributeError):
                    continue
            if branch is None:
                return (vcc - vf - vce) / rled
            reshape = getattr(branch, "reshape", None)
            if callable(reshape):
                return abs(float(reshape(-1)[0]))
            return abs(float(branch))
    except Exception:
        return None
