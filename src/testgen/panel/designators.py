"""Expand grouped functional references only when the grouping is unambiguous."""

from __future__ import annotations

import re
from dataclasses import dataclass

_DESIGNATOR = re.compile(
    r"^(?P<ref>"
    r"[A-Za-z]{1,4}\d+[A-Za-z]?"
    r"|[A-Za-z]+(?:-[A-Za-z0-9]+)+"
    r"|[A-Za-z]{1,12}"
    r")(?:\((?P<fn>[^)]+)\))?$"
)
_RANGE = re.compile(
    r"^(?P<a>[A-Za-z]{1,4}\d+[A-Za-z]?)\s+to\s+(?P<b>[A-Za-z]{1,4}\d+[A-Za-z]?)$",
    re.IGNORECASE,
)
_SPLIT = re.compile(r"\s*(?:,|&|\band\b)\s*", re.IGNORECASE)
_PREFIX_NUM = re.compile(r"^(?P<prefix>[A-Za-z]+)(?P<num>\d+)(?P<suffix>[A-Za-z]?)$")
MAX_RANGE = 64


@dataclass(frozen=True)
class Designator:
    ref: str
    function_code: str | None = None
    printed: str = ""


@dataclass(frozen=True)
class Expansion:
    designators: tuple[Designator, ...]
    grouped: bool
    flag: str | None = None
    assembly_note: str | None = None


def parse_one(token: str) -> Designator | None:
    text = token.strip()
    match = _DESIGNATOR.match(text)
    if not match:
        return None
    return Designator(ref=match.group("ref"), function_code=match.group("fn"), printed=text)


def expand_designators(raw: str) -> Expansion:
    text = " ".join((raw or "").split())
    if not text:
        return Expansion((), True, "functional reference is blank")
    parts = [part for part in _SPLIT.split(text) if part]
    if not parts:
        return Expansion((), True, "functional reference is blank")
    found: list[Designator] = []
    for part in parts:
        range_match = _RANGE.match(part)
        if range_match:
            expanded = _expand_range(range_match.group("a"), range_match.group("b"))
            if expanded is None:
                return Expansion(
                    (Designator(ref=text, printed=text),),
                    True,
                    f"range {part!r} is not an unambiguous numeric run",
                )
            found.extend(expanded)
            continue
        one = parse_one(part)
        if one is None:
            return Expansion(
                (Designator(ref=text, printed=text),),
                True,
                f"grouped reference {text!r} could not be expanded",
            )
        found.append(one)
    refs = [item.ref for item in found]
    if len(refs) != len(set(refs)):
        return Expansion(
            (Designator(ref=text, printed=text),),
            True,
            f"grouped reference {text!r} repeats a designator",
        )
    grouped = len(found) > 1
    return Expansion(tuple(found), grouped=grouped)


def _expand_range(start: str, end: str) -> list[Designator] | None:
    left = _PREFIX_NUM.match(start)
    right = _PREFIX_NUM.match(end)
    if left is None or right is None:
        return None
    if left.group("prefix") != right.group("prefix"):
        return None
    if left.group("suffix") != right.group("suffix"):
        return None
    first = int(left.group("num"))
    last = int(right.group("num"))
    if last < first or (last - first + 1) > MAX_RANGE:
        return None
    width = max(len(left.group("num")), len(right.group("num")))
    pad = left.group("num").startswith("0") or right.group("num").startswith("0")
    suffix = left.group("suffix")
    prefix = left.group("prefix")
    items: list[Designator] = []
    for number in range(first, last + 1):
        digits = f"{number:0{width}d}" if pad else str(number)
        ref = f"{prefix}{digits}{suffix}"
        items.append(Designator(ref=ref, printed=ref))
    return items


def looks_like_terminal_strip(ref: str, description: str) -> bool:
    desc = (description or "").lower()
    return "terminal strip" in desc or "terminal block" in desc
