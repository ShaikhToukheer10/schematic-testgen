"""Classify every page from that sheet's own table headers."""

from __future__ import annotations

from testgen.panel.tables import rebuilt_words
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
    keys = _stacked_header_keys(page)
    blob = " ".join(keys)
    if _is_connection(page, blob):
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
    if previous == "equipment_list" and _is_equipment(blob):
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


def _stacked_header_keys(page: PageGeometry) -> list[str]:
    # Some fonts place glyphs so that default word extraction splits header
    # words into single letters; rebuild words from the glyph positions.
    words = [word for word in rebuilt_words(page) if word.get("upright", True)]
    keys: list[str] = []
    used = set()
    for index, word in enumerate(words):
        if index in used:
            continue
        key = header_key(word["text"])
        partner = None
        for other_index, other in enumerate(words):
            if other_index == index or other_index in used:
                continue
            overlap = min(word["x1"], other["x1"]) - max(word["x0"], other["x0"])
            narrow = min(word["x1"] - word["x0"], other["x1"] - other["x0"])
            if overlap < max(2.0, 0.4 * narrow):
                continue
            if 0 < other["top"] - word["bottom"] <= 16 or 0 < word["top"] - other["bottom"] <= 16:
                partner = other
                used.add(other_index)
                break
        if partner is not None:
            keys.append(header_key(f"{word['text']} {partner['text']}"))
        else:
            keys.append(key)
        used.add(index)
    return keys


def _is_equipment(blob: str) -> bool:
    has_ref = "FUN REF" in blob or "FUNCTIONAL REF" in blob or ("FUN" in blob and "REF" in blob)
    has_desc = "DESCRIPTION" in blob
    has_qty = "QTY" in blob or "QUANTITY" in blob
    has_type = "TYPE" in blob
    return has_ref and has_desc and (has_qty or has_type)


def _is_connection(page: PageGeometry, blob: str) -> bool:
    text = header_key(page.upright_text())
    has_strip_title = "TERMINAL STRIP" in text
    has_term = "TERM NO" in blob or "TERMINAL NO" in blob
    has_cross = "CROSS REF" in blob
    return has_strip_title and (has_term or has_cross)


def _is_nameplate(blob: str) -> bool:
    if "EQUIPMENT DESIGNATION" in blob and "MOUNTING" in blob:
        return True
    has_ref = "FUN REF" in blob or "DESIGNATOR" in blob or ("FUN" in blob and "REF" in blob)
    has_plate = "NAME PLATE" in blob or ("NAME" in blob and "PLATE" in blob)
    return has_ref and has_plate and "MOUNTING" in blob and "DESCRIPTION" not in blob
