"""Parse equipment-list tables."""

from __future__ import annotations

from testgen.panel.designators import expand_designators
from testgen.panel.errors import PanelParseError
from testgen.panel.models import EquipmentRow
from testgen.panel.pdfread import PageGeometry
from testgen.panel.tables import header_blob, require_table
from testgen.panel.textutil import header_key

COLUMN_ALIASES = {
    "fun_ref": ("FUN REF", "FUNCTIONAL REF", "FUNREF", "REF"),
    "description": ("DESCRIPTION",),
    "specification": ("SPECIFICATION", "SPEC"),
    "maker": ("MAKE COUNTRY", "MAKE", "MAKER", "MANUFACTURER"),
    "type": ("TYPE",),
    "mounting": ("MOUNTING", "MOUNT"),
    "quantity": ("QTY PANEL", "QTY", "QUANTITY"),
}


def parse_equipment_page(page: PageGeometry) -> list[EquipmentRow]:
    def predicate(blob: str, grid: list[list[str]]) -> bool:
        return "DESCRIPTION" in blob and ("FUN REF" in blob or "REF" in blob or _looks_like_data(grid))

    table, grid = require_table(page, predicate, "Equipment list")
    header_index, mapping = _map_columns(grid)
    if mapping.get("fun_ref") is None or mapping.get("description") is None:
        # Continuation sheet: reuse the standard column order if the grid is wide enough.
        if max(len(row) for row in grid) >= 7 and header_index is None:
            mapping = {
                "fun_ref": 0,
                "description": 1,
                "specification": 2,
                "maker": 3,
                "type": 4,
                "mounting": 5,
                "quantity": 6,
            }
            header_index = -1
        else:
            raise PanelParseError(page.number, "Equipment list headers could not be mapped to columns.")
    rows: list[EquipmentRow] = []
    data_index = 0
    for offset, raw in enumerate(grid):
        if offset <= header_index:
            continue
        if _is_header_row(raw):
            continue
        fun_ref = _cell(raw, mapping.get("fun_ref"))
        description = _cell(raw, mapping.get("description"))
        if not fun_ref and not description:
            continue
        if not fun_ref:
            raise PanelParseError(
                page.number,
                f"Equipment list row {offset + 1} has a description but no functional reference.",
            )
        data_index += 1
        expansion = expand_designators(fun_ref)
        rows.append(
            EquipmentRow(
                page=page.number,
                row_index=data_index,
                fun_ref=fun_ref,
                description=description,
                specification=_cell(raw, mapping.get("specification")),
                maker=_cell(raw, mapping.get("maker")),
                type=_cell(raw, mapping.get("type")),
                mounting=_cell(raw, mapping.get("mounting")),
                quantity=_cell(raw, mapping.get("quantity")),
                designators=[item.ref for item in expansion.designators],
                expansion_flag=expansion.flag,
            )
        )
    if not rows:
        raise PanelParseError(page.number, "Equipment list table contained no data rows.")
    return rows


def _map_columns(grid: list[list[str]]) -> tuple[int | None, dict[str, int | None]]:
    mapping: dict[str, int | None] = {key: None for key in COLUMN_ALIASES}
    header_index = None
    for index, row in enumerate(grid[:4]):
        keys = [header_key(cell) for cell in row]
        hits = 0
        trial = dict(mapping)
        for col, key in enumerate(keys):
            for field, aliases in COLUMN_ALIASES.items():
                if trial[field] is None and any(alias == key or alias in key for alias in aliases):
                    trial[field] = col
                    hits += 1
                    break
        if hits >= 3:
            return index, trial
        if hits > 0 and header_index is None:
            header_index = index
            mapping = trial
    return header_index, mapping


def _is_header_row(row: list[str]) -> bool:
    blob = header_key(" ".join(row))
    return "DESCRIPTION" in blob and ("FUN REF" in blob or "QTY" in blob)


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


def _looks_like_data(grid: list[list[str]]) -> bool:
    blob = header_blob(grid)
    return "DESCRIPTION" in blob
