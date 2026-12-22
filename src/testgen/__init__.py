"""Schematic test-case generator.

Six stages, wired up as this package grows:

1. parser — KiCad, EasyEDA, or Altium schematic/netlist, and CSV BOM
2. graph builder — directed net/part graph
3. node solver — ngspice/PySpice plus block rules, with tolerances
4. LLM writer — plain-English steps from an OpenAI-compatible API
5. grounding validator — every designator and number must match the solver
6. UI / exporter — technician sheet (Excel now, PDF later)
"""

__version__ = "0.1.0"
