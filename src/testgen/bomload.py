"""Load the reference-board CSV BOM with pandas."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

BOM_COLUMNS = (
    "Reference",
    "Value",
    "Tolerance",
    "Footprint",
    "Manufacturer Part Number",
    "Description",
)


def load_bom(path: Path) -> pd.DataFrame:
    source = Path(path)
    if source.suffix.lower() in {".xlsx", ".xlsm"}:
        frame = pd.read_excel(source, dtype=str, keep_default_na=False)
    else:
        frame = pd.read_csv(source, dtype=str, keep_default_na=False)
    missing = [column for column in BOM_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"BOM is missing columns: {', '.join(missing)}")
    return frame.loc[:, list(BOM_COLUMNS)]
