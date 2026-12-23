"""Detect KiCad, EasyEDA, or Altium and load the matching adapter."""

from __future__ import annotations

from pathlib import Path

from testgen.adapters.altium import AltiumAdapter
from testgen.adapters.easyeda import EasyEDAAdapter
from testgen.adapters.kicad import KiCadAdapter
from testgen.parse.schematic import BoardGraph

ADAPTERS = {
    "kicad": KiCadAdapter(),
    "easyeda": EasyEDAAdapter(),
    "altium": AltiumAdapter(),
}

EDA_CHOICES = ("auto", "kicad", "easyeda", "altium")


def detect_eda(path: Path) -> str:
    candidate = Path(path)
    order = ("kicad", "easyeda", "altium")
    if candidate.is_file():
        suffix = candidate.suffix.lower()
        if suffix in {".kicad_sch", ".kicad_pro"}:
            return "kicad"
        if suffix in {".epro", ".epro2", ".epru", ".enet"}:
            return "easyeda"
        if suffix == ".zip":
            from testgen.adapters.epru import zip_contains_epru

            if zip_contains_epru(candidate):
                return "easyeda"
            raise FileNotFoundError(
                f"Could not detect KiCad, EasyEDA, or Altium inputs at {path}. "
                "Pass --eda kicad, --eda easyeda, or --eda altium."
            )
        if suffix in {".schdoc", ".prjpcb"}:
            return "altium"
        if suffix == ".json" and ADAPTERS["easyeda"].matches(candidate):
            return "easyeda"
        if suffix == ".net":
            if ADAPTERS["altium"].matches(candidate):
                return "altium"
            return "kicad"
    for name in order:
        if ADAPTERS[name].matches(candidate):
            return name
    raise FileNotFoundError(
        f"Could not detect KiCad, EasyEDA, or Altium inputs at {path}. "
        "Pass --eda kicad, --eda easyeda, or --eda altium."
    )


def load_graph(source: Path, bom: Path, eda: str = "auto") -> BoardGraph:
    kind = eda if eda != "auto" else detect_eda(source)
    if kind not in ADAPTERS:
        raise ValueError(f"Unknown EDA {eda!r}. Use auto, kicad, easyeda, or altium.")
    adapter = ADAPTERS[kind]
    if eda != "auto" and not adapter.matches(Path(source)):
        # KiCad still raises from find_schematic with the historical message.
        if kind != "kicad":
            raise FileNotFoundError(f"No {kind} inputs at {source}")
    return adapter.load(Path(source), Path(bom))
