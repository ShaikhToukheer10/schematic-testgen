"""KiCad 10 adapter. Wraps the existing schematic, netlist, and kicad-cli path."""

from __future__ import annotations

from pathlib import Path

from testgen.parse.schematic import BoardGraph, build_graph, find_schematic


class KiCadAdapter:
    name = "kicad"

    def matches(self, path: Path) -> bool:
        candidate = Path(path)
        if candidate.is_file():
            return candidate.suffix.lower() in {".kicad_sch", ".kicad_pro"}
        if candidate.is_dir():
            return any(candidate.glob("*.kicad_sch")) or any(candidate.glob("*.kicad_pro"))
        return False

    def load(self, path: Path, bom: Path) -> BoardGraph:
        schematic = find_schematic(path)
        return build_graph(schematic, bom)
