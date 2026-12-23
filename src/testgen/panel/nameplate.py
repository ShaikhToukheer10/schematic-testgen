"""Parse name-plate list tables."""

from __future__ import annotations

from testgen.panel.errors import PanelParseError
from testgen.panel.models import NameplateRow
from testgen.panel.pdfread import PageGeometry
from testgen.panel.tables import extract_table
from testgen.panel.textutil import header_key


def parse_nameplate_page(page: PageGeometry) -> list[NameplateRow]:
    table = extract_table(page, "name_plate_list")
    mapping = {"fun_ref": None, "name_plate": None, "mounting": None}
    width = max((len(row) for row in table.grid), default=0)
    combined = [""] * width
    for row in table.grid[: table.header_end + 1]:
        for col in range(width):
            piece = header_key(row[col]) if col < len(row) else ""
            combined[col] = f"{combined[col]} {piece}".strip()
    for col, key in enumerate(combined):
        if mapping["fun_ref"] is None and (
            key in {"FUN REF", "DESIGNATOR", "EQUIPMENT DESIGNATION", "REF", "ITEM"} or "DESIGNATION" in key
        ):
            mapping["fun_ref"] = col
        elif mapping["name_plate"] is None and ("NAME PLATE" in key or "ENGRAVING" in key or key == "TEXT"):
            mapping["name_plate"] = col
        elif mapping["mounting"] is None and "MOUNT" in key:
            mapping["mounting"] = col
    if mapping["name_plate"] is None:
        # Lists without a separate plate column carry the plate text in the
        # description column.
        for col, key in enumerate(combined):
            if col != mapping["fun_ref"] and "DESCRIPTION" in key:
                mapping["name_plate"] = col
                break
    if mapping["fun_ref"] is None or mapping["mounting"] is None:
        raise PanelParseError(page.number, "Name plate list headers could not be mapped to columns.")
    rows: list[NameplateRow] = []
    data_index = 0
    for offset, raw in enumerate(table.grid):
        if offset <= table.header_end:
            continue
        fun_ref = raw[mapping["fun_ref"]] if mapping["fun_ref"] < len(raw) else ""
        mounting = raw[mapping["mounting"]] if mapping["mounting"] < len(raw) else ""
        name_plate = ""
        if mapping["name_plate"] is not None and mapping["name_plate"] < len(raw):
            name_plate = raw[mapping["name_plate"]]
        if not fun_ref and not mounting and not name_plate:
            continue
        data_index += 1
        note = None
        if not fun_ref:
            note = "Blank designator. This row is kept as the panel title plate or an unnamed plate."
        rows.append(
            NameplateRow(
                page=page.number,
                row_index=data_index,
                fun_ref=fun_ref,
                name_plate=name_plate,
                mounting=mounting,
                note=note,
            )
        )
    if not rows:
        raise PanelParseError(page.number, "Name plate list table contained no data rows.")
    return rows
