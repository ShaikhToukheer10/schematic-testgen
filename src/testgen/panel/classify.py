"""Classify every page. Pages without a text layer are never skipped."""

from __future__ import annotations

from testgen.panel.models import PageCoverage
from testgen.panel.pdfread import PageGeometry
from testgen.panel.textutil import header_key


def classify_page(page: PageGeometry, previous: str | None = None) -> PageCoverage:
    if not page.has_readable_text():
        return PageCoverage(
            page=page.number,
            kind="no_readable_text",
            readable_text=False,
            note="No readable text layer. Needs OCR or manual reading.",
        )
    blob = header_key(page.upright_text())
    if _is_connection(blob):
        return PageCoverage(
            page=page.number,
            kind="connection_table",
            readable_text=True,
            note="Terminal connection table.",
        )
    if _is_equipment(blob):
        return PageCoverage(
            page=page.number,
            kind="equipment_list",
            readable_text=True,
            note="Equipment list.",
        )
    if _is_nameplate(blob):
        return PageCoverage(
            page=page.number,
            kind="name_plate_list",
            readable_text=True,
            note="Name plate list.",
        )
    if previous == "equipment_list" and _looks_like_continuation_table(page):
        return PageCoverage(
            page=page.number,
            kind="equipment_list",
            readable_text=True,
            note="Equipment list continuation.",
        )
    return PageCoverage(
        page=page.number,
        kind="other",
        readable_text=True,
        note="Not an equipment list, connection table, or name plate list. Circuit tracing is out of scope.",
    )


def classify_pages(pages: list[PageGeometry]) -> list[PageCoverage]:
    coverage: list[PageCoverage] = []
    previous = None
    for page in pages:
        item = classify_page(page, previous)
        coverage.append(item)
        previous = item.kind
    return coverage


def _is_equipment(blob: str) -> bool:
    has_ref = "FUN REF" in blob or "FUNCTIONAL REF" in blob or "FUNREF" in blob
    has_desc = "DESCRIPTION" in blob
    has_qty = "QTY" in blob or "QUANTITY" in blob
    has_type = "TYPE" in blob
    # A row description may say "Terminal strip". Connection sheets are identified
    # later by the strip title plus a terminal-number column.
    return has_ref and has_desc and (has_qty or has_type)


def _is_connection(blob: str) -> bool:
    return "TERMINAL STRIP" in blob and (
        "TERM NO" in blob or "TERMINAL NO" in blob or "CROSS REF" in blob or "CROSSREF" in blob
    )


def _is_nameplate(blob: str) -> bool:
    if "NAME PLATE" in blob or "NAMEPLATE" in blob:
        return True
    has_ref = "FUN REF" in blob or "DESIGNATOR" in blob
    return has_ref and "MOUNTING" in blob and "DESCRIPTION" not in blob and "QTY" not in blob


def _looks_like_continuation_table(page: PageGeometry) -> bool:
    for table in page.tables:
        grid = table.extract() or []
        if len(grid) >= 2 and max((len(row) for row in grid), default=0) >= 6:
            return True
    return False
