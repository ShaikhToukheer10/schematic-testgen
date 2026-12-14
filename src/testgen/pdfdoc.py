"""PDF export helper.

fpdf2 is pure Python and installs with pip on Windows. WeasyPrint is not used:
it needs GTK, which is a poor fit for a technician laptop. PDF output is
optional in phase 1; the technician deliverable is the Excel sheet.
"""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF


def write_text_pdf(path: Path, title: str, lines: list[str]) -> None:
    document = FPDF()
    document.add_page()
    document.set_font("Helvetica", size=16)
    document.cell(text=title)
    document.ln(12)
    document.set_font("Helvetica", size=11)
    for line in lines:
        document.multi_cell(0, 8, text=line)
        document.ln(2)
    document.output(Path(path))
