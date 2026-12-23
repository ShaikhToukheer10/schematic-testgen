"""Vector edges and word boxes. Orientation comes from geometry, not the PDF library."""

from __future__ import annotations

from dataclasses import dataclass

from testgen.panel.pdfread import PageGeometry
from testgen.panel.textutil import collapse, header_key


@dataclass(frozen=True)
class Edge:
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def width(self) -> float:
        return abs(self.x1 - self.x0)

    @property
    def height(self) -> float:
        return abs(self.bottom - self.top)

    @property
    def horizontal(self) -> bool:
        return self.width >= max(self.height * 3.0, 2.0)

    @property
    def vertical(self) -> bool:
        return self.height >= max(self.width * 3.0, 2.0)

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2


def collect_edges(page: PageGeometry) -> list[Edge]:
    edges: list[Edge] = []
    for line in page.lines:
        edges.append(
            Edge(
                x0=min(line["x0"], line["x1"]),
                x1=max(line["x0"], line["x1"]),
                top=min(line["top"], line["bottom"]),
                bottom=max(line["top"], line["bottom"]),
            )
        )
    for rect in page.rects:
        x0, x1 = min(rect["x0"], rect["x1"]), max(rect["x0"], rect["x1"])
        top, bottom = min(rect["top"], rect["bottom"]), max(rect["top"], rect["bottom"])
        width, height = x1 - x0, bottom - top
        if height <= 1.6 and width > height:
            edges.append(Edge(x0, x1, top, bottom))
        elif width <= 1.6 and height > width:
            edges.append(Edge(x0, x1, top, bottom))
        else:
            edges.extend(
                [
                    Edge(x0, x1, top, top),
                    Edge(x0, x1, bottom, bottom),
                    Edge(x0, x0, top, bottom),
                    Edge(x1, x1, top, bottom),
                ]
            )
    return edges


def merge_horizontals(edges: list[Edge], y_tol: float = 1.4) -> list[Edge]:
    horizontals = [edge for edge in edges if edge.horizontal]
    horizontals.sort(key=lambda item: (item.cy, item.x0))
    merged: list[Edge] = []
    for edge in horizontals:
        if merged and abs(edge.cy - merged[-1].cy) <= y_tol and edge.x0 <= merged[-1].x1 + 3:
            prev = merged[-1]
            merged[-1] = Edge(min(prev.x0, edge.x0), max(prev.x1, edge.x1), min(prev.top, edge.top), max(prev.bottom, edge.bottom))
        else:
            merged.append(edge)
    return merged


def merge_verticals(edges: list[Edge], x_tol: float = 1.4) -> list[Edge]:
    verticals = [edge for edge in edges if edge.vertical]
    verticals.sort(key=lambda item: (item.cx, item.top))
    merged: list[Edge] = []
    for edge in verticals:
        if merged and abs(edge.cx - merged[-1].cx) <= x_tol and edge.top <= merged[-1].bottom + 3:
            prev = merged[-1]
            merged[-1] = Edge(min(prev.x0, edge.x0), max(prev.x1, edge.x1), min(prev.top, edge.top), max(prev.bottom, edge.bottom))
        else:
            merged.append(edge)
    return merged


def cluster_values(values: list[float], tol: float) -> list[float]:
    if not values:
        return []
    ordered = sorted(values)
    groups = [[ordered[0]]]
    for value in ordered[1:]:
        if value - groups[-1][-1] <= tol:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(group) / len(group) for group in groups]


def words_in_box(page: PageGeometry, x0: float, x1: float, top: float, bottom: float) -> str:
    found = []
    for word in page.words:
        cx = (word["x0"] + word["x1"]) / 2
        cy = (word["top"] + word["bottom"]) / 2
        if x0 - 0.6 <= cx <= x1 + 0.6 and top - 0.4 <= cy <= bottom + 0.4:
            found.append(word)
    found.sort(key=lambda item: (round(item["top"], 1), item["x0"]))
    return collapse(" ".join(item["text"] for item in found))


def header_words(page: PageGeometry) -> list[dict]:
    return [word for word in page.words if word.get("upright", True)]


def nearby_keys(page: PageGeometry) -> str:
    return header_key(" ".join(word["text"] for word in header_words(page)))
