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
    args = parser.parse_args(argv)
    if args.command == "doctor":
        from testgen.tools.doctor import main as doctor_main

        return doctor_main()
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
