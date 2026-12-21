"""Find kicad-cli and ngspice on Windows and Linux.

Search order, on both operating systems:

1. Environment variables (``KICAD_CLI``, ``NGSPICE_LIBRARY_PATH``, ``NGSPICE_BIN``)
2. ``PATH``
3. Default install directories, plus the ``bin`` directory of the kicad-cli that was found

KiCad is often not under ``C:\\Program Files\\KiCad``. A verified Windows 11
install is ``T:\\KiCad`` (KiCad 10.0.8), and that tree ships ``ngspice.dll``
(ngspice 46) in ``<KiCad>\\bin``. Set ``KICAD_CLI`` and ``NGSPICE_LIBRARY_PATH``
to those files. The defaults are only a fallback.

PySpice 1.5 reads ``NGSPICE_LIBRARY_PATH`` into ``NgSpiceShared.LIBRARY_PATH``
at import time. On Windows, ``NgSpiceShared._load_library`` then does
``Path(NgSpiceShared.NGSPICE_PATH)`` to derive ``SPICE_LIB_DIR``. If
``NGSPICE_PATH`` is still ``None`` that raises ``TypeError``. It also needs
``os.add_dll_directory`` on the DLL's directory so KiCad's other DLLs resolve.
:func:`configure_pyspice` does both before a simulation starts.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# Kept alive so Windows does not drop the DLL search directory.
_DLL_DIRECTORY_HANDLES: list[object] = []


def _which(name: str, path_dirs: list[Path]) -> Path | None:
    for directory in path_dirs:
        for candidate in (directory / name, directory / f"{name}.exe"):
            if candidate.is_file():
                return candidate
    return None


def _path_dirs(env: dict[str, str]) -> list[Path]:
    raw = env.get("PATH", "")
    return [Path(part) for part in raw.split(os.pathsep) if part]


def _existing_file(value: str | None) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return path if path.is_file() else None


def _windows_program_roots(env: dict[str, str]) -> list[Path]:
    roots: list[Path] = []
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        raw = env.get(key)
        if raw:
            roots.append(Path(raw))
    if not roots:
        roots.append(Path(r"C:\Program Files"))
    return roots


def _kicad_bin_dirs(platform: str, env: dict[str, str]) -> list[Path]:
    """Fallback KiCad ``bin`` directories. Custom drives are not scanned."""

    found: list[Path] = []
    if platform == "win32":
        for root in _windows_program_roots(env):
            base = root / "KiCad"
            found.append(base / "10.0" / "bin")
            found.append(base / "9.0" / "bin")
            if base.is_dir():
                for child in sorted(base.iterdir()):
                    found.append(child / "bin")
    else:
        found.extend(
            [
                Path("/usr/bin"),
                Path("/usr/local/bin"),
                Path.home() / ".local" / "bin",
            ]
        )
    return found


def kicad_cli_candidates(platform: str, env: dict[str, str]) -> list[Path]:
    """Default install locations. Does not include ``KICAD_CLI``."""

    name = "kicad-cli.exe" if platform == "win32" else "kicad-cli"
    return [directory / name for directory in _kicad_bin_dirs(platform, env)]


def find_kicad_cli(
    *,
    platform: str | None = None,
    env: dict[str, str] | None = None,
    extra_dirs: list[Path] | None = None,
) -> Path | None:
    """``KICAD_CLI``, then ``PATH``, then default install directories."""

    platform = platform if platform is not None else sys.platform
    env = dict(os.environ if env is None else env)
    override = _existing_file(env.get("KICAD_CLI"))
    if override is not None:
        return override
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
    """Default library locations. Does not include ``NGSPICE_LIBRARY_PATH``."""

    found: list[Path] = []
    names = _library_names(platform)
    if platform == "win32":
        directories = [directory for directory in _kicad_bin_dirs(platform, env)]
        program_files = _windows_program_roots(env)[0]
        directories.extend(
            [
                Path(r"C:\Spice64\bin"),
                program_files / "Spice" / "bin",
                program_files / "ngspice" / "bin",
            ]
        )
        for directory in directories:
            for name in names:
                found.append(directory / name)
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
    """Default ``ngspice`` executables. Does not include ``NGSPICE_BIN``."""

    found: list[Path] = []
    if platform == "win32":
        for directory in _kicad_bin_dirs(platform, env):
            found.append(directory / "ngspice.exe")
        found.append(Path(r"C:\Spice64\bin\ngspice.exe"))
        program_files = _windows_program_roots(env)[0]
        found.append(program_files / "Spice" / "bin" / "ngspice.exe")
        found.append(program_files / "ngspice" / "bin" / "ngspice.exe")
    else:
        found.append(Path("/usr/bin/ngspice"))
        found.append(Path("/usr/local/bin/ngspice"))
    return found


def _library_in_dirs(directories: list[Path], platform: str) -> Path | None:
    names = _library_names(platform)
    for directory in directories:
        if not directory.is_dir():
            continue
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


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
    """Locate the ngspice executable and shared library.

    Library order is ``NGSPICE_LIBRARY_PATH``, then ``PATH``, then the ``bin``
    directory of the kicad-cli that was found (KiCad ships ``ngspice.dll``
    there), then default install directories.
    """

    platform = platform if platform is not None else sys.platform
    env = dict(os.environ if env is None else env)
    search = list(extra_dirs or [])
    search.extend(_path_dirs(env))

    executable = _existing_file(env.get("NGSPICE_BIN"))
    if executable is None:
        executable = _which("ngspice", search)
    if executable is None:
        for candidate in ngspice_executable_candidates(platform, env):
            if candidate.is_file():
                executable = candidate
                break

    library = _existing_file(env.get("NGSPICE_LIBRARY_PATH"))
    if library is None:
        library = _library_in_dirs(search, platform)
    if library is None:
        kicad = find_kicad_cli(platform=platform, env=env, extra_dirs=extra_dirs)
        if kicad is not None:
            library = _library_in_dirs([kicad.parent], platform)
    if library is None:
        for candidate in ngspice_library_candidates(platform, env):
            if candidate.is_file():
                library = candidate
                break
    if library is None and platform == "win32":
        library = _pyspice_dll()
    return NgSpiceLocation(executable=executable, library=library)


def ngspice_install_root(library: Path) -> Path:
    """Directory PySpice stores in ``NgSpiceShared.NGSPICE_PATH``.

    PySpice joins this with ``share/ngspice`` to set ``SPICE_LIB_DIR``.
    KiCad's layout is ``<root>/bin/ngspice.dll`` and ``<root>/share/ngspice``.
    """

    parent = library.parent
    # KiCad: <root>/bin/ngspice.dll and <root>/share/ngspice.
    if parent.name.lower() == "bin":
        return parent.parent
    # PySpice's post-install tree: Spice64_dll/dll-vs/ngspice.dll.
    if parent.name.lower() == "dll-vs":
        return parent.parent
    return parent


def _remember_dll_directory(directory: Path) -> None:
    if not directory.is_dir() or not hasattr(os, "add_dll_directory"):
        return
    handle = os.add_dll_directory(str(directory))  # type: ignore[attr-defined]
    _DLL_DIRECTORY_HANDLES.append(handle)


def configure_pyspice(
    location: NgSpiceLocation | None = None,
    *,
    platform: str | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    """Point PySpice at a real ngspice shared library.

    Returns the install root assigned to ``NgSpiceShared.NGSPICE_PATH``.
    On Windows this also calls ``os.add_dll_directory`` on the DLL directory
    before the library can be loaded.
    """

    platform = platform if platform is not None else sys.platform
    target = os.environ if env is None else env
    if location is None:
        location = find_ngspice(platform=platform, env=dict(target))
    if location.library is None:
        raise FileNotFoundError(
            "ngspice shared library not found. Set NGSPICE_LIBRARY_PATH to "
            "ngspice.dll or libngspice.so.0, or install KiCad (its bin directory "
            "ships ngspice.dll) and set KICAD_CLI."
        )
    library = location.library
    root = ngspice_install_root(library)
    target["NGSPICE_LIBRARY_PATH"] = str(library)
    if platform == "win32":
        _remember_dll_directory(library.parent)
    from PySpice.Spice.NgSpice.Shared import NgSpiceShared

    NgSpiceShared.LIBRARY_PATH = str(library)
    NgSpiceShared.NGSPICE_PATH = str(root)
    return root


def prepare_ngspice_environment(
    *,
    platform: str | None = None,
    env: dict[str, str] | None = None,
) -> NgSpiceLocation:
    """Publish ``NGSPICE_LIBRARY_PATH`` before PySpice is imported.

    Prefer :func:`configure_pyspice` before creating a simulator. That also
    sets ``NgSpiceShared.NGSPICE_PATH``, which PySpice 1.5 requires on Windows.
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
