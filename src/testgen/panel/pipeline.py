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
from testgen.panel.errors import PanelError, PanelParseError
from testgen.panel.export import write_json, write_pdf, write_workbook
from testgen.panel.models import Finding, PageCoverage, PanelMetadata, PanelPack
from testgen.panel.nameplate import parse_nameplate_page
from testgen.panel.pdfread import read_pdf
from testgen.panel.textutil import CONFIRM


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
    parse_errors: list[str] = []
    unread_nameplates: list[int] = []
    unclear_links: list[int] = []
    by_number = {page.number: page for page in pages}
    updated_coverage: list[PageCoverage] = []
    for item in coverage:
        page = by_number[item.page]
        try:
            if item.kind == "equipment_list":
                equipment.extend(parse_equipment_page(page))
            elif item.kind == "name_plate_list":
                nameplates.extend(parse_nameplate_page(page))
            elif item.kind == "connection_table":
                connections.extend(parse_connection_page(page))
                if page.link_problems:
                    unclear_links.append(item.page)
            updated_coverage.append(item)
        except PanelParseError as exc:
            if item.kind == "name_plate_list":
                unread_nameplates.append(item.page)
                updated_coverage.append(
                    PageCoverage(
                        page=item.page,
                        kind=item.kind,
                        readable_text=item.readable_text,
                        note="Name plate list was not read. Supporting data only.",
                    )
                )
            else:
                parse_errors.append(str(exc))
                updated_coverage.append(item)
    if parse_errors:
        raise PanelError("\n".join(parse_errors))
    coverage = updated_coverage
    panel_ref = infer_panel_ref(config, equipment, connections)
    parts = build_parts_checks(equipment, nameplates, connections)
    wiring, other = build_wiring_checks(connections, panel_ref, config)
    findings = build_findings(coverage, equipment, nameplates, connections, panel_ref)
    for page in unclear_links:
        findings.append(
            Finding(
                id=f"finding_link_{page}",
                pages=[page],
                text=(
                    f"Check page {page}: a link symbol on this connection table could not be "
                    "matched to terminal rows. No link was assumed for it."
                ),
            )
        )
    for page in unread_nameplates:
        findings.insert(
            0,
            Finding(
                id=f"finding_nameplate_{page}",
                pages=[page],
                text=f"Check page {page}: the name plate list was not read. It is supporting data only.",
            ),
        )
    complete = all(item.kind != "no_readable_text" for item in coverage) and not unread_nameplates
    pack = PanelPack(
        metadata=PanelMetadata(
            source_pdf=Path(drawing).name,
            panel_name=config.panel_name or CONFIRM,
            revision=config.revision or CONFIRM,
            project=config.project or CONFIRM,
            panel_ref=panel_ref or (config.panel_ref or ""),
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
