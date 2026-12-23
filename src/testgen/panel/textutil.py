"""Header and cell text normalisation."""

from __future__ import annotations

import re

_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[.:]+")


def collapse(text: str | None) -> str:
    return _SPACE.sub(" ", (text or "").replace("\n", " ")).strip()


def header_key(text: str | None) -> str:
    token = collapse(text).upper()
    token = token.replace("&", " AND ")
    token = _PUNCT.sub(" ", token)
    token = token.replace("/", " ")
    token = token.replace(",", " ")
    token = token.replace("-", " ")
    return _SPACE.sub(" ", token).strip()


def is_blank_marker(text: str | None) -> bool:
    token = collapse(text)
    return token == "" or token == "." or set(token) <= {",", " "}


CONFIRM = "to be confirmed"
