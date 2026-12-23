"""Parse name-plate list tables."""

from __future__ import annotations

from testgen.panel.errors import PanelParseError
from testgen.panel.models import NameplateRow
from testgen.panel.pdfread import PageGeometry
from testgen.panel.tables import require_table
from testgen.panel.textutil import header_key


def parse_nameplate_page(page: PageGeometry) -> list[NameplateRow]:
    def predicate(blob: str, _grid: list[list[str]]) -> bool:
        return "MOUNTING" in blob and (
            "NAME PLATE" in blob or "NAMEPLATE" in blob or "FUN REF" in blob or "DESIGNATOR" in blob
        )

    _table, grid = require_table(page, predicate, "Name plate list")
    mapping = {"fun_ref": None, "name_plate": None, "mounting": None}
    header_index = None
    for index, row in enumerate(grid[:4]):
        keys = [header_key(cell) for cell in row]
        trial = dict(mapping)
        hits = 0
        for col, key in enumerate(keys):
            if trial["fun_ref"] is None and key in {"FUN REF", "DESIGNATOR", "REF", "ITEM"}:
                trial["fun_ref"] = col
                hits += 1
            elif trial["name_plate"] is None and ("NAME PLATE" in key or "ENGRAVING" in key or key == "TEXT"):
                trial["name_plate"] = col
                hits += 1
            elif trial["mounting"] is None and "MOUNT" in key:
                trial["mounting"] = col
                hits += 1
        if hits >= 2:
            mapping = trial
            header_index = index
            break
    if mapping["fun_ref"] is None or mapping["mounting"] is None or header_index is None:
        raise PanelParseError(page.number, "Name plate list headers could not be mapped to columns.")
    rows: list[NameplateRow] = []
    data_index = 0
    for offset, raw in enumerate(grid):
        if offset <= header_index:
            continue
        fun_ref = raw[mapping["fun_ref"]] if mapping["fun_ref"] < len(raw) else ""
        mounting = raw[mapping["mounting"]] if mapping["mounting"] < len(raw) else ""
        name_plate = ""
        if mapping["name_plate"] is not None and mapping["name_plate"] < len(raw):
            name_plate = raw[mapping["name_plate"]]
        if not fun_ref and not mounting:
            continue
        if not fun_ref:
            raise PanelParseError(page.number, f"Name plate row {offset + 1} has no designator.")
        data_index += 1
        rows.append(
            NameplateRow(
                page=page.number,
                row_index=data_index,
                fun_ref=fun_ref,
                name_plate=name_plate,
                mounting=mounting,
            )
        )
    if not rows:
        raise PanelParseError(page.number, "Name plate list table contained no data rows.")
    return rows
