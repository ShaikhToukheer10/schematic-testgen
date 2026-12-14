"""Minimal s-expression writer for KiCad files.

Numbers and bare tokens are unquoted. Strings are quoted. Lists are
pretty-printed so a diff of the reference schematic stays readable.
"""

from __future__ import annotations

import re
from decimal import Decimal

GRID = Decimal("1.27")


class Tok:
    """A bare s-expression atom such as ``yes`` or ``passive``."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


class Num:
    """An unquoted numeric atom, already formatted."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


def grid_to_mm(units: int) -> Num:
    value = (GRID * Decimal(units)).quantize(Decimal("0.01"))
    return Num(format(value, "f"))


def mm_to_grid(value: float | int | str) -> int:
    scaled = Decimal(str(value)) / GRID
    return int(scaled.quantize(Decimal("1")))


_KEYWORD = re.compile(r"[A-Za-z_][A-Za-z0-9_+-]*")


def dump(node: object, indent: int = 0) -> str:
    if isinstance(node, list):
        rendered: list[str] = []
        for index, child in enumerate(node):
            # KiCad keywords are the first atom of a list and are never quoted.
            # String values stay quoted even when they look like identifiers.
            if index == 0 and isinstance(child, str) and _KEYWORD.fullmatch(child):
                rendered.append(child)
            else:
                rendered.append(dump(child, indent + 1))
        if rendered and all("\n" not in item for item in rendered):
            flat = " ".join(rendered)
            if len(flat) <= 88:
                return "(" + flat + ")"
        pad = "  " * (indent + 1)
        body = "\n".join(pad + item for item in rendered)
        return "(\n" + body + "\n" + ("  " * indent) + ")"
    if isinstance(node, (Tok, Num)):
        return node.text
    if isinstance(node, str):
        escaped = node.replace("\\", "\\\\").replace('"', '\\"')
        return '"' + escaped + '"'
    if isinstance(node, bool):
        return "yes" if node else "no"
    if isinstance(node, int):
        return str(node)
    raise TypeError(f"Cannot emit {type(node)!r}")


YES = Tok("yes")
NO = Tok("no")
DEFAULT = Tok("default")
NONE = Tok("none")
LINE = Tok("line")
PASSIVE = Tok("passive")
POWER_IN = Tok("power_in")
POWER_OUT = Tok("power_out")
INPUT = Tok("input")
OUTPUT = Tok("output")
LEFT = Tok("left")
RIGHT = Tok("right")
BACKGROUND = Tok("background")
