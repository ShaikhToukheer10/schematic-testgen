"""Load a solver IR JSON file into the frozen model."""

from __future__ import annotations

import json
from pathlib import Path

from testgen.ir.models import SolverIR


def load_solver_ir(path: Path) -> SolverIR:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return SolverIR.model_validate(payload)
