"""Reject technician prose that invents designators or numbers.

Used only when LLM_BASE_URL is set. A failed check falls back to the
template text. Tests inject a fake client and do not open a socket.
"""

from __future__ import annotations

import os
import re

from testgen.ir.models import SolverIR

_REF = re.compile(r"\b(?:TP|U|R|C|D|Q|L|F|J)\d+\b")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _allowed_numbers(ir: SolverIR) -> set[str]:
    allowed: set[str] = set()
    for node in ir.nodes:
        if node.expected is None:
            continue
        for value in (node.expected.min, node.expected.typ, node.expected.max):
            allowed.add(f"{value:.4f}".rstrip("0").rstrip("."))
            allowed.add(f"{value:.3f}".rstrip("0").rstrip("."))
            allowed.add(f"{value:.2f}".rstrip("0").rstrip("."))
            allowed.add(f"{value:.1f}".rstrip("0").rstrip("."))
            allowed.add(str(int(value)) if float(value) == int(value) else "")
    allowed.discard("")
    return allowed


def _allowed_refs(ir: SolverIR) -> set[str]:
    refs = set()
    for node in ir.nodes:
        match = _REF.search(node.test_point)
        if match:
            refs.add(match.group(0))
        for part in node.contributing_parts:
            refs.add(part.refdes)
        for signature in node.fault_signatures:
            refs.update(signature.suspect_parts)
    return refs


def is_grounded(text: str, ir: SolverIR) -> bool:
    refs = _allowed_refs(ir)
    for ref in _REF.findall(text):
        if ref not in refs:
            return False
    allowed = _allowed_numbers(ir)
    without_refs = _REF.sub(" ", text)
    for raw in _NUMBER.findall(without_refs):
        if raw in allowed:
            continue
        try:
            value = float(raw)
        except ValueError:
            return False
        if not any(abs(value - float(item)) <= 0.051 for item in allowed):
            return False
    return True


def maybe_reword(template: str, ir: SolverIR, client=None) -> str:
    """Return template text unless a grounded LLM rewrite is available."""

    if client is None and not os.environ.get("LLM_BASE_URL"):
        return template
    if client is None:
        from testgen.llm import llm_settings, make_llm_client

        settings = llm_settings()
        client = make_llm_client()
        model = settings["model"]
    else:
        model = os.environ.get("LLM_MODEL", "local")
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Rewrite this technician step in plain English. "
                        "Do not add designators or numbers that are not already in it.\n"
                        + template
                    ),
                }
            ],
        )
        text = response.choices[0].message.content or ""
    except Exception:
        return template
    if text and is_grounded(text, ir):
        return text
    return template
