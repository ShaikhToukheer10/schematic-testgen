"""Read text and vector geometry from a PDF with pdfplumber (MIT)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

from testgen.panel.errors import PanelError
from testgen.panel.textutil import collapse


@dataclass
class PageGeometry:
    number: int
    width: float
    height: float
    chars: list[dict] = field(default_factory=list)
    words: list[dict] = field(default_factory=list)
    lines: list[dict] = field(default_factory=list)
    rects: list[dict] = field(default_factory=list)
    curves: list[dict] = field(default_factory=list)
    tables: list = field(default_factory=list)

    @property
    def upright_chars(self) -> list[dict]:
        return [char for char in self.chars if char.get("upright", True)]

    def upright_text(self) -> str:
        chars = sorted(self.upright_chars, key=lambda item: (round(item["top"], 1), item["x0"]))
        if not chars:
            return ""
        lines: list[list[dict]] = [[chars[0]]]
        for char in chars[1:]:
            if abs(char["top"] - lines[-1][0]["top"]) <= 2.0:
                lines[-1].append(char)
            else:
                lines.append([char])
        rendered = []
        for line in lines:
            line.sort(key=lambda item: item["x0"])
            rendered.append("".join(item["text"] for item in line))
        return "\n".join(rendered)

    def has_readable_text(self) -> bool:
        text = collapse(self.upright_text())
        letters = sum(1 for char in text if char.isalnum())
        return letters >= 8


TABLE_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 4,
    "join_tolerance": 4,
    "intersection_tolerance": 5,
    "edge_min_length": 8,
}


def read_pdf(path: Path) -> list[PageGeometry]:
    file = Path(path)
    if not file.is_file():
        raise PanelError(f"Drawing PDF not found: {file}")
    pages: list[PageGeometry] = []
    try:
        with pdfplumber.open(file) as document:
            if not document.pages:
                raise PanelError(f"PDF has no pages: {file}")
            for index, page in enumerate(document.pages, start=1):
                geometry = PageGeometry(
                    number=index,
                    width=float(page.width),
                    height=float(page.height),
                    chars=list(page.chars),
                    words=list(page.extract_words() or []),
                    lines=list(page.lines),
                    rects=list(page.rects),
                    curves=list(page.curves),
                )
                try:
                    geometry.tables = list(page.find_tables(TABLE_SETTINGS) or [])
                except Exception:
                    geometry.tables = []
                pages.append(geometry)
    except PanelError:
        raise
    except Exception as exc:
        raise PanelError(f"Could not read PDF {file}: {exc}") from exc
    return pages
