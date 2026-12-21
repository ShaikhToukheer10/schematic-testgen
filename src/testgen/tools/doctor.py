"""Locate KiCad and ngspice, then run a DC divider check.

``testgen doctor`` prints the kicad-cli it found, that program's version,
the ngspice shared library, and the midpoint of a 22 kΩ / 10 kΩ divider
biased at 5 V. The exact result is 1.5625 V.

On Windows, PySpice 1.5 raises ``TypeError`` from ``Path(None)`` unless
``NgSpiceShared.NGSPICE_PATH`` is set, and the KiCad DLL directory has to be
on the loader path. :func:`testgen.tools.locate.configure_pyspice` does that
before this simulation.

Two messages are expected and are not failures:

* ``can't find the initialization file spinit`` when ``SPICE_LIB_DIR`` does
  not point at KiCad's ``share/ngspice`` scripts.
* ``Unsupported Ngspice version 46`` (or 45). PySpice 1.5's version table
  stops before the ngspice that ships with KiCad 10. The operating-point
  API still works.

Doctor raises the PySpice logger to ERROR and, while ngspice initializes,
points the process stderr file descriptor at ``os.devnull``. That hides
ngspice's own ``spinit`` line and PySpice's "Unsupported Ngspice version"
warning. The divider node is named ``vin`` so PySpice does not warn that
``in`` is a Python keyword.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from testgen.tools.locate import (
    NgSpiceLocation,
    configure_pyspice,
    find_kicad_cli,
    find_ngspice,
    ngspice_install_root,
)

# 5 V * 10 / (22 + 10)
DIVIDER_EXPECTED_V = 1.5625
DIVIDER_TOLERANCE_V = 1e-4

_HARMLESS_SNIPPETS = (
    "can't find the initialization file spinit",
    "can't find init file",
    "spinit was not found",
    "Unsupported Ngspice version",
    "Using SPARSE",
    "Direct Linear Solver",
)


class HarmlessNgspiceFilter(logging.Filter):
    """Drop known ngspice/PySpice noise and remember that it happened."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[str] = []

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if any(snippet in message for snippet in _HARMLESS_SNIPPETS):
            self.seen.append(message)
            return False
        return True


def _attach_filter() -> HarmlessNgspiceFilter:
    harmless = HarmlessNgspiceFilter()
    logging.getLogger("PySpice").addFilter(harmless)
    return harmless


def _detach_filter(harmless: HarmlessNgspiceFilter) -> None:
    logging.getLogger("PySpice").removeFilter(harmless)


def _pyspice_loggers() -> list[logging.Logger]:
    found = [logging.getLogger("PySpice")]
    for name, logger in list(logging.Logger.manager.loggerDict.items()):
        if isinstance(logger, logging.Logger) and name.startswith("PySpice."):
            found.append(logger)
    return found


@contextmanager
def _quiet_ngspice_noise():
    """Hide PySpice warnings and ngspice's C stderr while the DLL starts.

    ``Unsupported Ngspice version`` is logged by a PySpice child logger, so
    raising only a filter on the parent does not stop it. ``can't find the
    initialization file spinit`` is written by ngspice to C file descriptor 2.
    """

    previous_levels = {logger.name: logger.level for logger in _pyspice_loggers()}
    for logger in _pyspice_loggers():
        logger.setLevel(logging.ERROR)
    saved: list[tuple[int, int]] = []
    try:
        fds = [2]
        try:
            sys.stderr.flush()
            stderr_fd = sys.stderr.fileno()
        except (AttributeError, OSError, ValueError):
            stderr_fd = None
        if stderr_fd is not None and stderr_fd not in fds:
            fds.append(stderr_fd)
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            for fd in fds:
                saved.append((fd, os.dup(fd)))
                os.dup2(devnull, fd)
        finally:
            os.close(devnull)
        yield
    finally:
        sys.stderr.flush()
        for fd, copy in reversed(saved):
            os.dup2(copy, fd)
            os.close(copy)
        for name, level in previous_levels.items():
            logging.getLogger(name).setLevel(level)


def kicad_cli_version(executable: Path) -> str | None:
    """First line of ``kicad-cli version``, or None if the program did not run."""

    for args in ([str(executable), "version"], [str(executable), "--version"]):
        try:
            completed = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        text = (completed.stdout or completed.stderr).strip()
        if completed.returncode == 0 and text:
            return text.splitlines()[0].strip()
    return None


def _as_float(value: object) -> float:
    reshape = getattr(value, "reshape", None)
    if callable(reshape):
        return float(reshape(-1)[0])
    return float(value)  # type: ignore[arg-type]


def simulate_divider_midpoint() -> float:
    """DC operating point at the middle of a 22 kΩ / 10 kΩ divider from 5 V."""

    with _quiet_ngspice_noise():
        configure_pyspice()
        from PySpice.Spice.Netlist import Circuit

        circuit = Circuit("divider")
        # "in" is a Python keyword; PySpice warns on that node name.
        circuit.V("input", "vin", circuit.gnd, 5)
        circuit.R(1, "vin", "mid", 22_000)
        circuit.R(2, "mid", circuit.gnd, 10_000)
        from testgen.solve.spice_check import operating_point

        analysis = operating_point(circuit)
    return _as_float(analysis["mid"])


@dataclass
class DoctorReport:
    kicad_cli: Path | None
    kicad_version: str | None
    ngspice: NgSpiceLocation
    ngspice_root: Path | None
    divider_voltage: float | None
    divider_ok: bool
    notes: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.divider_ok and self.error is None


def run_doctor() -> DoctorReport:
    kicad = find_kicad_cli()
    version = kicad_cli_version(kicad) if kicad is not None else None
    spice = find_ngspice()
    notes: list[str] = []
    if kicad is None:
        notes.append("kicad-cli was not found. Set KICAD_CLI to the executable.")
    root = ngspice_install_root(spice.library) if spice.library is not None else None
    if spice.library is None:
        return DoctorReport(
            kicad_cli=kicad,
            kicad_version=version,
            ngspice=spice,
            ngspice_root=None,
            divider_voltage=None,
            divider_ok=False,
            notes=notes,
            error=(
                "ngspice shared library was not found. Set NGSPICE_LIBRARY_PATH "
                "to ngspice.dll (KiCad's bin directory) or libngspice.so.0."
            ),
        )
    harmless = _attach_filter()
    try:
        voltage = simulate_divider_midpoint()
    except Exception as exc:  # noqa: BLE001 — doctor reports the loader error
        _detach_filter(harmless)
        return DoctorReport(
            kicad_cli=kicad,
            kicad_version=version,
            ngspice=spice,
            ngspice_root=root,
            divider_voltage=None,
            divider_ok=False,
            notes=notes + _note_lines(harmless.seen),
            error=f"{type(exc).__name__}: {exc}",
        )
    _detach_filter(harmless)
    notes.extend(_note_lines(harmless.seen))
    ok = abs(voltage - DIVIDER_EXPECTED_V) <= DIVIDER_TOLERANCE_V
    error = None
    if not ok:
        error = (
            f"divider midpoint {voltage:.6f} V is outside "
            f"{DIVIDER_EXPECTED_V:.4f} ± {DIVIDER_TOLERANCE_V} V"
        )
    return DoctorReport(
        kicad_cli=kicad,
        kicad_version=version,
        ngspice=spice,
        ngspice_root=root,
        divider_voltage=voltage,
        divider_ok=ok,
        notes=notes,
        error=error,
    )


def _note_lines(messages: list[str]) -> list[str]:
    unique: list[str] = []
    for message in messages:
        text = " ".join(message.split())
        if text and text not in unique:
            unique.append(text)
    if not unique:
        return []
    return [
        "Ignored harmless ngspice messages (DC operating point still runs): "
        + "; ".join(unique)
    ]


def kicad_prefix(executable: Path | None) -> Path | None:
    """KiCad install root when ``kicad-cli`` lives in ``<root>/bin``.

    Distro packages in ``/usr/bin`` or ``/usr/local/bin`` are not a prefix.
    A Windows layout such as ``T:\\KiCad\\bin\\kicad-cli.exe`` is.
    """

    if executable is None or executable.parent.name.lower() != "bin":
        return None
    root = executable.parent.parent
    if root in {Path("/usr"), Path("/usr/local")}:
        return None
    return root


def format_report(report: DoctorReport) -> str:
    prefix = kicad_prefix(report.kicad_cli)
    lines = [
        f"KiCad: {prefix if prefix is not None else 'not found'}",
        f"kicad-cli: {report.kicad_cli if report.kicad_cli is not None else 'not found'}",
        f"kicad-cli version: {report.kicad_version or 'not found'}",
        f"ngspice executable: {report.ngspice.executable or 'not found'}",
        f"ngspice library: {report.ngspice.library or 'not found'}",
        f"ngspice prefix: {report.ngspice_root or 'not found'}",
    ]
    if report.divider_voltage is None:
        lines.append("divider midpoint: not run")
    else:
        lines.append(
            f"divider midpoint: {report.divider_voltage:.6f} V "
            f"(expected {DIVIDER_EXPECTED_V:.4f} V)"
        )
    lines.extend(report.notes)
    if report.error:
        lines.append(f"result: fail ({report.error})")
    else:
        lines.append("result: pass")
    return "\n".join(lines)


def main() -> int:
    report = run_doctor()
    print(format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
