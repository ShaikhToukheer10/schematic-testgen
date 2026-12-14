"""Find kicad-cli and ngspice on Windows and Linux.

PySpice on Windows loads ``ngspice.dll`` from the package tree after
``pyspice-post-installation --install-ngspice-dll``. On Linux, ``dlopen``
looks for ``libngspice.so``. Ubuntu's ``libngspice0`` package ships
``libngspice.so.0``; the unversioned symlink comes from ``libngspice-dev``.
Set ``NGSPICE_LIBRARY_PATH`` to the file you actually have. PySpice reads
that variable when it is imported, so call :func:`prepare_ngspice_environment`
first.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def _which(name: str, path_dirs: list[Path]) -> Path | None:
    for directory in path_dirs:
        for candidate in (directory / name, directory / f"{name}.exe"):
            if candidate.is_file():
                return candidate
    return None


def _path_dirs(env: dict[str, str]) -> list[Path]:
    raw = env.get("PATH", "")
    return [Path(part) for part in raw.split(os.pathsep) if part]


def kicad_cli_candidates(platform: str, env: dict[str, str]) -> list[Path]:
    """Default install locations. ``platform`` is ``sys.platform``."""

    found: list[Path] = []
    override = env.get("KICAD_CLI")
    if override:
        found.append(Path(override))
    if platform == "win32":
        roots = [
            env.get("ProgramFiles", r"C:\Program Files"),
            env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ]
        for root in roots:
            base = Path(root) / "KiCad"
            found.append(base / "10.0" / "bin" / "kicad-cli.exe")
            found.append(base / "9.0" / "bin" / "kicad-cli.exe")
    else:
        found.append(Path("/usr/bin/kicad-cli"))
        found.append(Path("/usr/local/bin/kicad-cli"))
        found.append(Path.home() / ".local" / "bin" / "kicad-cli")
    return found


def find_kicad_cli(
    *,
    platform: str | None = None,
    env: dict[str, str] | None = None,
    extra_dirs: list[Path] | None = None,
) -> Path | None:
    platform = platform if platform is not None else sys.platform
    env = dict(os.environ if env is None else env)
    search = list(extra_dirs or [])
    search.extend(_path_dirs(env))
    from_path = _which("kicad-cli", search)
    if from_path is not None:
        return from_path
    for candidate in kicad_cli_candidates(platform, env):
        if candidate.is_file():
            return candidate
    return None


def _library_names(platform: str) -> tuple[str, ...]:
    if platform == "win32":
        return ("ngspice.dll",)
    if platform == "darwin":
        return ("libngspice.dylib", "libngspice.0.dylib")
    return ("libngspice.so", "libngspice.so.0")


def ngspice_library_candidates(platform: str, env: dict[str, str]) -> list[Path]:
    found: list[Path] = []
    override = env.get("NGSPICE_LIBRARY_PATH")
    if override:
        found.append(Path(override))
    names = _library_names(platform)
    if platform == "win32":
        spice_roots = [
            Path(r"C:\Spice64\bin"),
            Path(env.get("ProgramFiles", r"C:\Program Files")) / "Spice" / "bin",
            Path(env.get("ProgramFiles", r"C:\Program Files")) / "ngspice" / "bin",
        ]
        for root in spice_roots:
            for name in names:
                found.append(root / name)
    else:
        multiarch = (
            Path("/usr/lib/x86_64-linux-gnu"),
            Path("/usr/lib/aarch64-linux-gnu"),
            Path("/usr/lib64"),
            Path("/usr/lib"),
            Path("/usr/local/lib"),
        )
        for root in multiarch:
            for name in names:
                found.append(root / name)
    return found


def ngspice_executable_candidates(platform: str, env: dict[str, str]) -> list[Path]:
    found: list[Path] = []
    override = env.get("NGSPICE_BIN")
    if override:
        found.append(Path(override))
    if platform == "win32":
        found.append(Path(r"C:\Spice64\bin\ngspice.exe"))
        program_files = Path(env.get("ProgramFiles", r"C:\Program Files"))
        found.append(program_files / "Spice" / "bin" / "ngspice.exe")
        found.append(program_files / "ngspice" / "bin" / "ngspice.exe")
    else:
        found.append(Path("/usr/bin/ngspice"))
        found.append(Path("/usr/local/bin/ngspice"))
    return found


def _pyspice_dll() -> Path | None:
    """DLL dropped by ``pyspice-post-installation --install-ngspice-dll``."""

    try:
        import PySpice
    except ImportError:
        return None
    package = Path(PySpice.__file__).resolve().parent
    candidate = package / "Spice" / "NgSpice" / "Spice64_dll" / "dll-vs" / "ngspice.dll"
    return candidate if candidate.is_file() else None


@dataclass(frozen=True)
class NgSpiceLocation:
    executable: Path | None
    library: Path | None


def find_ngspice(
    *,
    platform: str | None = None,
    env: dict[str, str] | None = None,
    extra_dirs: list[Path] | None = None,
) -> NgSpiceLocation:
    platform = platform if platform is not None else sys.platform
    env = dict(os.environ if env is None else env)
    search = list(extra_dirs or [])
    search.extend(_path_dirs(env))
    override_bin = env.get("NGSPICE_BIN")
    if override_bin and Path(override_bin).is_file():
        executable = Path(override_bin)
    else:
        executable = _which("ngspice", search)
        if executable is None:
            for candidate in ngspice_executable_candidates(platform, env):
                if candidate.is_file():
                    executable = candidate
                    break

    library: Path | None = None
    override_lib = env.get("NGSPICE_LIBRARY_PATH")
    if override_lib and Path(override_lib).is_file():
        library = Path(override_lib)
    else:
        names = set(_library_names(platform))
        for directory in search:
            if not directory.is_dir():
                continue
            for name in names:
                candidate = directory / name
                if candidate.is_file():
                    library = candidate
                    break
            if library is not None:
                break
        if library is None:
            for candidate in ngspice_library_candidates(platform, env):
                if candidate.is_file():
                    library = candidate
                    break
    if library is None and platform == "win32":
        library = _pyspice_dll()
    return NgSpiceLocation(executable=executable, library=library)


def prepare_ngspice_environment(
    *,
    platform: str | None = None,
    env: dict[str, str] | None = None,
) -> NgSpiceLocation:
    """Point PySpice at the shared library before it is imported.

    PySpice 1.5 copies ``NGSPICE_LIBRARY_PATH`` into ``NgSpiceShared.LIBRARY_PATH``
    at import time. On Windows the default is the DLL installed inside the
    package; on Linux the default name is ``libngspice.so``, which
    ``libngspice0`` does not provide.
    """

    target = os.environ if env is None else env
    located = find_ngspice(platform=platform, env=dict(target))
    if located.library is not None and "NGSPICE_LIBRARY_PATH" not in target:
        target["NGSPICE_LIBRARY_PATH"] = str(located.library)
    return located


def main() -> None:
    import json

    kicad = find_kicad_cli()
    spice = prepare_ngspice_environment()
    payload = {
        "kicad_cli": None if kicad is None else str(kicad),
        "ngspice": None if spice.executable is None else str(spice.executable),
        "libngspice": None if spice.library is None else str(spice.library),
    }
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
