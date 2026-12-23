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
from testgen.adapters.registry import EDA_CHOICES, load_graph
from testgen.parse.board_config import BoardConfigError, load_board_config
from testgen.solve.engine import derive_ir


def run_pipeline(
    source: Path,
    bom: Path,
    board_config: Path,
    out_dir: Path,
    *,
    llm_client=None,
    eda: str = "auto",
) -> Path:
    config = load_board_config(board_config)
    graph = load_graph(source, bom, eda=eda)
    ir = derive_ir(graph, config)
    for warning in ir.warnings:
        print(f"Warning: {warning}", file=sys.stderr)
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
    parser.add_argument(
        "schematic",
        type=Path,
        help="Project directory or schematic file (KiCad, EasyEDA .epru/.zip, or Altium)",
    )
    parser.add_argument("--bom", type=Path, required=True)
    parser.add_argument("--board-config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--eda", choices=EDA_CHOICES, default="auto")
    args = parser.parse_args(argv)
    try:
        path = run_pipeline(args.schematic, args.bom, args.board_config, args.out, eda=args.eda)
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
