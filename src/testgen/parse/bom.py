"""Load a CSV or XLSX BOM from KiCad, EasyEDA, Altium, or a bench export.

Grouped designators (``C12, C49, C55`` or ``C1,C2``) become one component
each, sharing the row's value.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BomPart:
    ref: str
    value: str
    footprint: str
    tolerance: str | None
    description: str
    manufacturer_part: str


def _detect_dialect(sample: str) -> csv.Dialect:
    if sample.count(";") > sample.count(","):
        class _Semi(csv.excel):
            delimiter = ";"

        return _Semi()
    return csv.excel


def _split_designators(text: str) -> list[str]:
    parts = []
    for chunk in text.replace(";", ",").split(","):
        ref = chunk.strip()
        if ref:
            parts.append(ref)
    return parts


def _header_map(fieldnames: list[str]) -> dict[str, str]:
    return {name.strip().lower(): name for name in fieldnames if name}


def _read_bom_text(path: Path) -> str:
    data = Path(path).read_bytes()
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    for encoding in ("utf-8-sig", "utf-8", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _xlsx_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    from openpyxl import load_workbook

    book = load_workbook(Path(path), data_only=True, read_only=True)
    try:
        sheet = book.active
        rows = list(sheet.iter_rows(values_only=True))
    finally:
        book.close()
    if not rows:
        raise ValueError(f"BOM {path} has no header")
    headers = [_cell_text(cell) for cell in rows[0]]
    if not any(headers):
        raise ValueError(f"BOM {path} has no header")
    records = []
    for raw in rows[1:]:
        record = {}
        for index, header in enumerate(headers):
            if not header:
                continue
            record[header] = _cell_text(raw[index] if index < len(raw) else None)
        if any(record.values()):
            records.append(record)
    return headers, records


def _tabular_bom(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    suffix = Path(path).suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return _xlsx_rows(path)
    raw = _read_bom_text(Path(path))
    sample = raw[:2000]
    reader = csv.DictReader(raw.splitlines(), dialect=_detect_dialect(sample))
    if not reader.fieldnames:
        raise ValueError(f"BOM {path} has no header")
    rows = []
    for row in reader:
        rows.append({str(key): (value or "") for key, value in row.items() if key})
    return list(reader.fieldnames), rows


def load_bom_parts(path: Path) -> list[BomPart]:
    fieldnames, rows = _tabular_bom(Path(path))
    headers = _header_map(list(fieldnames))
    designator_key = (
        headers.get("designator")
        or headers.get("reference")
        or headers.get("references")
        or headers.get("refs")
        or headers.get("ref")
    )
    if designator_key is None:
        raise ValueError(f"BOM {path} has no Reference, Refs, or Designator column")
    value_key = (
        headers.get("value")
        or headers.get("comment")
        or headers.get("name")
        or headers.get("designation")
        or headers.get("description")
    )
    footprint_key = headers.get("footprint") or headers.get("package")
    tolerance_key = headers.get("tolerance")
    description_key = (
        headers.get("description")
        or headers.get("designation")
        or headers.get("comment")
        or headers.get("name")
    )
    mpn_key = (
        headers.get("manufacturer part number")
        or headers.get("manufacturer part")
        or headers.get("mpn")
        or headers.get("supplier part")
        or headers.get("lcsc part")
        or headers.get("lcsc part #")
        or headers.get("supplier and ref")
        or headers.get("supplier and reference")
        or headers.get("manufacturer")
    )
    parts: list[BomPart] = []
    for row in rows:
        designators = _split_designators(row.get(designator_key) or "")
        value = (row.get(value_key) or "").strip() if value_key else ""
        footprint = (row.get(footprint_key) or "").strip() if footprint_key else ""
        tolerance = (row.get(tolerance_key) or "").strip() if tolerance_key else ""
        description = (row.get(description_key) or "").strip() if description_key else ""
        mpn = (row.get(mpn_key) or "").strip() if mpn_key else ""
        for ref in designators:
            parts.append(
                BomPart(
                    ref=ref,
                    value=value,
                    footprint=footprint,
                    tolerance=tolerance or None,
                    description=description,
                    manufacturer_part=mpn,
                )
            )
    if not parts:
        raise ValueError(f"BOM {path} has no parts")
    return parts
