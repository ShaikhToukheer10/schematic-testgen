"""Parse equipment-list tables."""

from __future__ import annotations

from testgen.panel.designators import expand_designators
from testgen.panel.errors import PanelParseError
from testgen.panel.models import EquipmentRow
from testgen.panel.pdfread import PageGeometry
from testgen.panel.tables import extract_table
from testgen.panel.textutil import header_key

COLUMN_ALIASES = {
    "fun_ref": ("FUN REF", "FUNCTIONAL REF", "FUNREF"),
    "description": ("DESCRIPTION",),
    "specification": ("SPECIFICATION", "SPEC"),
    "maker": ("MAKE COUNTRY", "MAKE", "MAKER", "MANUFACTURER"),
    "type": ("TYPE",),
    "mounting": ("MOUNTING", "MOUNT"),
    "quantity": ("QTY PANEL", "QTY", "QUANTITY"),
}


def parse_equipment_page(page: PageGeometry) -> list[EquipmentRow]:
    table = extract_table(page, "equipment_list")
    mapping = _map_columns(table.grid, table.header_end)
    if mapping.get("fun_ref") is None or mapping.get("description") is None:
        raise PanelParseError(page.number, "Equipment list headers could not be mapped to columns.")
    rows: list[EquipmentRow] = []
    data_index = 0
    for offset, raw in enumerate(table.grid):
        if offset <= table.header_end:
            continue
        if _is_header_row(raw):
            continue
        fun_ref = _cell(raw, mapping.get("fun_ref"))
        description = _cell(raw, mapping.get("description"))
        if _grid_letter_only(fun_ref) and not description:
            continue
        if not fun_ref and not description:
            continue
        if _grid_letter_only(fun_ref):
            fun_ref = ""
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


def _map_columns(grid: list[list[str]], header_end: int) -> dict[str, int | None]:
    mapping: dict[str, int | None] = {key: None for key in COLUMN_ALIASES}
    width = max((len(row) for row in grid), default=0)
    combined = [""] * width
    for row in grid[: header_end + 1]:
        for col in range(width):
            piece = header_key(row[col]) if col < len(row) else ""
            combined[col] = f"{combined[col]} {piece}".strip()
    for col, key in enumerate(combined):
        for field, aliases in COLUMN_ALIASES.items():
            if mapping[field] is None and any(alias == key or alias in key for alias in aliases):
                mapping[field] = col
                break
    return mapping


def _is_header_row(row: list[str]) -> bool:
    blob = header_key(" ".join(row))
    return "DESCRIPTION" in blob and ("FUN REF" in blob or "QTY" in blob)


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return row[index]


def _grid_letter_only(text: str) -> bool:
    return len(text) == 1 and text.isalpha()
