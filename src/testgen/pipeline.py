"""``testgen run`` — parse, solve, and write the technician pack."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from testgen.exporter.fill_sheet import fill_workbook
from testgen.exporter.pdf_sheet import write_technician_pdf
from testgen.exporter.template import build_template
from testgen.exporter.wording import instruction
from testgen.grounding import maybe_reword
from testgen.parse.board_config import BoardConfigError, load_board_config
from testgen.parse.schematic import build_graph, find_schematic
from testgen.solve.engine import derive_ir


def run_pipeline(
    source: Path,
    bom: Path,
    board_config: Path,
    out_dir: Path,
    *,
    llm_client=None,
) -> Path:
    schematic = find_schematic(source)
    config = load_board_config(board_config)
    graph = build_graph(schematic, bom)
    ir = derive_ir(graph, config)
    instructions = None
    if llm_client is not None or __import__("os").environ.get("LLM_BASE_URL"):
        instructions = {
            node.id: maybe_reword(instruction(node, ir), ir, client=llm_client) for node in ir.nodes
        }
    out_dir.mkdir(parents=True, exist_ok=True)
    ir_path = out_dir / "solver_ir.json"
    ir_path.write_text(
        json.dumps(ir.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    workbook = out_dir / "technician_sheet.xlsx"
    with tempfile.TemporaryDirectory() as folder:
        template = Path(folder) / "template.xlsx"
        build_template().save(template)
        fill_workbook(ir, template, workbook, instructions)
    write_technician_pdf(ir, out_dir / "technician_sheet.pdf")
    return ir_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="testgen run")
    parser.add_argument("schematic", type=Path, help="KiCad project directory or .kicad_sch")
    parser.add_argument("--bom", type=Path, required=True)
    parser.add_argument("--board-config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        path = run_pipeline(args.schematic, args.bom, args.board_config, args.out)
    except BoardConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
