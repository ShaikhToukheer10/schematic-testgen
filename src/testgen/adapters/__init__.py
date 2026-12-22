"""EDA adapters that normalize KiCad, EasyEDA, and Altium boards."""

from testgen.adapters.base import EDAAdapter, assemble_graph
from testgen.adapters.registry import detect_eda, load_graph

__all__ = ["EDAAdapter", "assemble_graph", "detect_eda", "load_graph"]
