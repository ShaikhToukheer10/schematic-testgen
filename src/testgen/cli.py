"""``testgen doctor`` and the other top-level commands."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="testgen")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "doctor",
        help="Locate KiCad and ngspice, then check a 22k/10k divider at 5 V",
    )
    run = sub.add_parser("run", help="Solve a board and write the technician pack")
    run.add_argument("schematic", help="Project directory or schematic (KiCad, EasyEDA, or Altium)")
    run.add_argument("--bom", required=True, help="CSV or XLSX BOM (KiCad, EasyEDA, Altium, or semicolon export)")
    run.add_argument("--board-config", required=True, help="YAML or JSON input voltage")
    run.add_argument("--out", required=True, help="Output directory")
    run.add_argument(
        "--eda",
        choices=("auto", "kicad", "easyeda", "altium"),
        default="auto",
        help="EDA source. Default auto-detects KiCad, EasyEDA, or Altium.",
    )
    args = parser.parse_args(argv)
    if args.command == "doctor":
        from testgen.tools.doctor import main as doctor_main

        return doctor_main()
    if args.command == "run":
        from testgen.pipeline import main as run_main

        return run_main(
            [
                args.schematic,
                "--bom",
                args.bom,
                "--board-config",
                args.board_config,
                "--out",
                args.out,
                "--eda",
                args.eda,
            ]
        )
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
