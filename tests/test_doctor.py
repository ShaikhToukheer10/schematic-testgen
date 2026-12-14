"""Doctor report and the harmless ngspice warning filter."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from testgen import cli
from testgen.tools import doctor
from testgen.tools.doctor import (
    DIVIDER_EXPECTED_V,
    HarmlessNgspiceFilter,
    _quiet_ngspice_noise,
    format_report,
    kicad_prefix,
    run_doctor,
)
from testgen.tools.locate import NgSpiceLocation


def test_divider_expectation_is_the_resistor_ratio():
    assert DIVIDER_EXPECTED_V == 5 * 10 / 32


def test_kicad_prefix_accepts_a_custom_windows_root(tmp_path: Path):
    executable = tmp_path / "KiCad" / "bin" / "kicad-cli.exe"
    assert kicad_prefix(executable) == tmp_path / "KiCad"
    assert kicad_prefix(Path("/usr/bin/kicad-cli")) is None


def test_harmless_filter_drops_spinit_and_version_warnings():
    harmless = HarmlessNgspiceFilter()
    spinit = logging.LogRecord(
        name="PySpice",
        level=logging.WARNING,
        pathname="",
        lineno=0,
        msg="Warning: can't find the initialization file spinit.",
        args=(),
        exc_info=None,
    )
    version = logging.LogRecord(
        name="PySpice",
        level=logging.WARNING,
        pathname="",
        lineno=0,
        msg="Unsupported Ngspice version 46",
        args=(),
        exc_info=None,
    )
    other = logging.LogRecord(
        name="PySpice",
        level=logging.ERROR,
        pathname="",
        lineno=0,
        msg="singular matrix",
        args=(),
        exc_info=None,
    )
    assert harmless.filter(spinit) is False
    assert harmless.filter(version) is False
    assert harmless.filter(other) is True
    assert len(harmless.seen) == 2


def test_quiet_context_hides_logger_and_c_stderr_then_restores(capsys):
    import os

    child = logging.getLogger("PySpice.Spice.NgSpice.Shared")
    original_child_level = child.level
    child.setLevel(logging.WARNING)
    previous = logging.getLogger("PySpice").level
    try:
        with _quiet_ngspice_noise():
            child.warning("Unsupported Ngspice version 46")
            os.write(2, b"Warning: can't find the initialization file spinit.\n")
            sys.stderr.flush()
        captured = capsys.readouterr()
        assert "Unsupported Ngspice version" not in captured.err
        assert "spinit" not in captured.err
        assert logging.getLogger("PySpice").level == previous
        assert child.level == logging.WARNING
        print("stderr-restored", file=sys.stderr)
        assert "stderr-restored" in capsys.readouterr().err
    finally:
        child.setLevel(original_child_level)


def test_doctor_passes_a_good_divider(monkeypatch, capsys, tmp_path: Path):
    kicad_cli = tmp_path / "KiCad" / "bin" / "kicad-cli.exe"
    library = tmp_path / "KiCad" / "bin" / "ngspice.dll"
    monkeypatch.setattr(doctor, "find_kicad_cli", lambda **_kwargs: kicad_cli)
    monkeypatch.setattr(
        doctor,
        "find_ngspice",
        lambda **_kwargs: NgSpiceLocation(library, library),
    )
    monkeypatch.setattr(doctor, "kicad_cli_version", lambda _path: "10.0.8")
    monkeypatch.setattr(doctor, "simulate_divider_midpoint", lambda: 1.5625)
    report = run_doctor()
    assert report.ok
    text = format_report(report)
    assert "10.0.8" in text
    assert "1.562500 V" in text
    assert str(library) in text
    assert "result: pass" in text
    assert cli.main(["doctor"]) == 0
    assert "result: pass" in capsys.readouterr().out


def test_doctor_fails_when_the_library_is_missing(monkeypatch):
    monkeypatch.setattr(doctor, "find_kicad_cli", lambda **_kwargs: None)
    monkeypatch.setattr(doctor, "find_ngspice", lambda **_kwargs: NgSpiceLocation(None, None))
    called = {"sim": False}

    def explode():
        called["sim"] = True
        raise AssertionError("simulation should not start without a library")

    monkeypatch.setattr(doctor, "simulate_divider_midpoint", explode)
    report = run_doctor()
    assert report.ok is False
    assert called["sim"] is False
    assert "NGSPICE_LIBRARY_PATH" in (report.error or "")
