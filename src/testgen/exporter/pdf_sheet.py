"""Technician PDF via fpdf2. No GTK, no WeasyPrint."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

from testgen.exporter.wording import (
    direct_feedback_caution,
    fail_text,
    format_limit,
    instruction,
    probe_target,
    section_notes,
    sheet_section,
    stimulus_text,
)
from testgen.ir.models import SolverIR


def _limits(node) -> tuple[str, str]:
    if node.expected is None:
        return "needs rule/datasheet", "needs rule/datasheet"
    return (
        format_limit(node.expected.min, node.expected.unit),
        format_limit(node.expected.max, node.expected.unit),
    )


def write_technician_pdf(ir: SolverIR, path: Path) -> None:
    document = FPDF(orientation="L", format="A4")
    document.set_auto_page_break(auto=True, margin=12)
    document.add_page()
    document.set_font("Helvetica", size=16)
    document.cell(text=f"{ir.metadata.board_name}  rev {ir.metadata.revision}")
    document.ln(8)
    document.set_font("Helvetica", size=10)
    document.cell(text="Technician: ________    Date: ________    Sign-off: ________")
    document.ln(8)
    grouped: dict[str, list] = {}
    for node in sorted(ir.nodes, key=lambda item: item.sequence):
        grouped.setdefault(sheet_section(node), []).append(node)
    notes = section_notes(ir)
    for section, nodes in grouped.items():
        document.set_font("Helvetica", "B", 12)
        document.ln(2)
        document.cell(text=section)
        document.ln(6)
        document.set_font("Helvetica", size=9)
        document.set_x(document.l_margin)
        document.multi_cell(document.epw, 4, text=notes.get(section, ""))
        document.ln(1)
        for node in nodes:
            low, high = _limits(node)
            width = document.epw
            document.set_x(document.l_margin)
            document.set_font("Helvetica", "B", 9)
            document.multi_cell(
                width,
                5,
                text=(
                    f"{node.sequence}. {probe_target(node)}    "
                    f"expected {low} to {high}"
                ),
            )
            document.set_x(document.l_margin)
            document.set_font("Helvetica", size=9)
            document.multi_cell(width, 4, text=stimulus_text(node, ir))
            document.set_x(document.l_margin)
            step_text = instruction(node, ir)
            caution = direct_feedback_caution(node)
            if caution and caution not in step_text:
                step_text = f"{step_text} {caution}"
            document.multi_cell(width, 4, text=step_text)
            document.set_x(document.l_margin)
            document.multi_cell(width, 4, text="If fail: " + fail_text(node))
            document.ln(1)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.output(Path(path))
