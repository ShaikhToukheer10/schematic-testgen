"""``testgen panel`` — read a vector drawing PDF and write the technician pack."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from testgen.panel.checks import (
    NOTES,
    build_findings,
    build_parts_checks,
    build_wiring_checks,
    continuity_limit_text,
    infer_panel_ref,
)
from testgen.panel.classify import classify_pages
from testgen.panel.config import load_panel_config
from testgen.panel.connections import parse_connection_page
from testgen.panel.equipment import parse_equipment_page
from testgen.panel.errors import PanelError
from testgen.panel.export import write_json, write_pdf, write_workbook
from testgen.panel.models import PanelMetadata, PanelPack
from testgen.panel.nameplate import parse_nameplate_page
from testgen.panel.pdfread import read_pdf


def run_panel(
    drawing: Path,
    out_dir: Path,
    panel_config: Path | None = None,
) -> Path:
    config = load_panel_config(panel_config)
    pages = read_pdf(drawing)
    coverage = classify_pages(pages)
    equipment = []
    nameplates = []
    connections = []
    by_number = {page.number: page for page in pages}
    for item in coverage:
        page = by_number[item.page]
        if item.kind == "equipment_list":
            equipment.extend(parse_equipment_page(page))
        elif item.kind == "name_plate_list":
            nameplates.extend(parse_nameplate_page(page))
        elif item.kind == "connection_table":
            connections.extend(parse_connection_page(page))
    panel_ref = infer_panel_ref(config, equipment, connections)
    parts = build_parts_checks(equipment, nameplates, connections)
    wiring, other = build_wiring_checks(connections, panel_ref, config)
    findings = build_findings(coverage, equipment, nameplates, connections, panel_ref)
    complete = all(item.kind != "no_readable_text" for item in coverage)
    pack = PanelPack(
        metadata=PanelMetadata(
            source_pdf=Path(drawing).name,
            panel_name=config.panel_name or Path(drawing).stem,
            revision=config.revision or "A",
            project=config.project or (config.panel_name or Path(drawing).stem),
            panel_ref=panel_ref,
            continuity_limit_ohm=config.continuity_limit_ohm,
            continuity_limit_text=continuity_limit_text(config),
            complete=complete,
        ),
        coverage=coverage,
        equipment_rows=equipment,
        nameplate_rows=nameplates,
        connection_rows=connections,
        parts_checks=parts,
        wiring_checks=wiring,
        other_panel_checks=other,
        findings=findings,
        notes=list(NOTES),
    )
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "panel_pack.json"
    write_json(pack, json_path)
    write_workbook(pack, out_dir / "panel_technician_sheet.xlsx")
    write_pdf(pack, out_dir / "panel_technician_sheet.pdf")
    return json_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="testgen panel")
    parser.add_argument("drawing", type=Path, help="Vector PDF drawing set")
    parser.add_argument("--out", type=Path, required=True, help="Output directory")
    parser.add_argument("--panel-config", type=Path, default=None, help="Optional YAML or JSON panel config")
    args = parser.parse_args(argv)
    try:
        path = run_panel(args.drawing, args.out, args.panel_config)
    except PanelError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
