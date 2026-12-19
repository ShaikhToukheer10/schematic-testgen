"""Tool location on both Windows-style and Linux-style layouts."""

from __future__ import annotations

from pathlib import Path

from testgen.tools.locate import (
    find_kicad_cli,
    find_ngspice,
    kicad_cli_candidates,
    ngspice_library_candidates,
    prepare_ngspice_environment,
)


def test_default_candidates_cover_both_operating_systems():
    linux = kicad_cli_candidates("linux", {})
    windows = kicad_cli_candidates("win32", {"ProgramFiles": r"C:\Program Files"})
    assert Path("/usr/bin/kicad-cli") in linux
    assert any(path.name == "kicad-cli.exe" and "10.0" in path.parts for path in windows)
    libs = ngspice_library_candidates("linux", {})
    assert any(path.name == "libngspice.so.0" for path in libs)
    dlls = ngspice_library_candidates("win32", {"ProgramFiles": r"C:\Program Files"})
    assert any(path.name == "ngspice.dll" for path in dlls)


def test_kicad_cli_on_path_and_in_the_windows_install_dir(tmp_path: Path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "kicad-cli"
    exe.write_text("", encoding="utf-8")
    found = find_kicad_cli(platform="linux", env={"PATH": str(bindir)})
    assert found == exe

    program_files = tmp_path / "Program Files"
    windows_exe = program_files / "KiCad" / "10.0" / "bin" / "kicad-cli.exe"
    windows_exe.parent.mkdir(parents=True)
    windows_exe.write_text("", encoding="utf-8")
    found = find_kicad_cli(
        platform="win32",
        env={"ProgramFiles": str(program_files), "PATH": ""},
    )
    assert found == windows_exe


def test_kicad_env_beats_path_and_program_files(tmp_path: Path):
    path_exe = tmp_path / "pathbin" / "kicad-cli.exe"
    path_exe.parent.mkdir()
    path_exe.write_text("path", encoding="utf-8")
    custom = tmp_path / "T" / "KiCad" / "bin" / "kicad-cli.exe"
    custom.parent.mkdir(parents=True)
    custom.write_text("custom", encoding="utf-8")
    program = tmp_path / "Program Files" / "KiCad" / "10.0" / "bin" / "kicad-cli.exe"
    program.parent.mkdir(parents=True)
    program.write_text("default", encoding="utf-8")
    found = find_kicad_cli(
        platform="win32",
        env={
            "KICAD_CLI": str(custom),
            "PATH": str(path_exe.parent),
            "ProgramFiles": str(tmp_path / "Program Files"),
        },
    )
    assert found == custom


def test_ngspice_env_beats_kicad_bin_and_program_files(tmp_path: Path):
    kicad_bin = tmp_path / "T" / "KiCad" / "bin"
    kicad_bin.mkdir(parents=True)
    (kicad_bin / "kicad-cli.exe").write_text("cli", encoding="utf-8")
    beside = kicad_bin / "ngspice.dll"
    beside.write_bytes(b"beside")
    program_dll = tmp_path / "Program Files" / "KiCad" / "10.0" / "bin" / "ngspice.dll"
    program_dll.parent.mkdir(parents=True)
    program_dll.write_bytes(b"program")
    chosen = tmp_path / "custom" / "ngspice.dll"
    chosen.parent.mkdir()
    chosen.write_bytes(b"chosen")
    env = {
        "KICAD_CLI": str(kicad_bin / "kicad-cli.exe"),
        "NGSPICE_LIBRARY_PATH": str(chosen),
        "PATH": "",
        "ProgramFiles": str(tmp_path / "Program Files"),
    }
    assert find_ngspice(platform="win32", env=env).library == chosen

    del env["NGSPICE_LIBRARY_PATH"]
    assert find_ngspice(platform="win32", env=env).library == beside


def test_configure_pyspice_sets_windows_paths(tmp_path: Path, monkeypatch):
    import os

    dll = tmp_path / "KiCad" / "bin" / "ngspice.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"dll")
    calls: list[Path] = []
    monkeypatch.setattr(
        os,
        "add_dll_directory",
        lambda path: calls.append(Path(path)),
        raising=False,
    )
    from testgen.tools.locate import NgSpiceLocation, configure_pyspice

    root = configure_pyspice(NgSpiceLocation(None, dll), platform="win32", env={})
    assert root == tmp_path / "KiCad"
    from PySpice.Spice.NgSpice.Shared import NgSpiceShared

    assert NgSpiceShared.LIBRARY_PATH == str(dll)
    assert NgSpiceShared.NGSPICE_PATH == str(root)
    assert NgSpiceShared.NGSPICE_PATH is not None
    assert calls == [dll.parent]


def test_ngspice_library_and_environment(tmp_path: Path):
    libdir = tmp_path / "lib"
    libdir.mkdir()
    library = libdir / "libngspice.so.0"
    library.write_bytes(b"not-a-real-library")
    binary = libdir / "ngspice"
    binary.write_text("", encoding="utf-8")
    env = {"PATH": str(libdir)}
    located = prepare_ngspice_environment(platform="linux", env=env)
    assert located.library == library
    assert located.executable == binary
    assert env["NGSPICE_LIBRARY_PATH"] == str(library)

    # An explicit override wins, and a second prepare does not replace it.
    other = tmp_path / "custom" / "libngspice.so"
    other.parent.mkdir()
    other.write_bytes(b"x")
    env["NGSPICE_LIBRARY_PATH"] = str(other)
    again = find_ngspice(platform="linux", env=env)
    assert again.library == other
