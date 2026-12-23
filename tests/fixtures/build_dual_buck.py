"""Build a synthetic EasyEDA Pro dual-buck fixture.

The board is generic: a reversed supply connector, an LM2717-ADJ with one
divided output and one direct-FB output, and resistor values written with
Unicode ohm symbols. Nothing here is a customer design.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from openpyxl import Workbook

HERE = Path(__file__).resolve().parent
OUT = HERE / "standin_dual_buck"

# Symbol-space pin connection points, rotation 0, no mirror.
SYMBOLS = {
    "sym-j": [("p1", -20, 10, "1", "1"), ("p2", -20, -10, "2", "2")],
    "sym-r": [("p1", -20, 0, "1", "1"), ("p2", 20, 0, "2", "2")],
    "sym-c": [("p1", 0, 15, "1", "1"), ("p2", 0, -15, "2", "2")],
    "sym-u": [
        ("p1", -40, 30, "1", "VIN"),
        ("p2", -40, 10, "2", "GND"),
        ("p3", -40, -10, "3", "FB1"),
        ("p4", -40, -30, "4", "SW1"),
        ("p5", 40, 30, "5", "FB2"),
        ("p6", 40, 10, "6", "SW2"),
    ],
}

DEVICES = {
    "dev-j": ("sym-j", "CONN-2", "Power connector"),
    "dev-r20k": ("sym-r", "20kΩ", "Feedback top"),
    "dev-r2k": ("sym-r", "2kΩ", "Feedback bottom"),
    "dev-r221k": ("sym-r", "221kΩ", "Bleed"),
    "dev-c": ("sym-c", "100nF", "Capacitor"),
    "dev-u": ("sym-u", "LM2717-ADJ", "Dual buck"),
}

# Designator, device, x, y, pin nets
PLACEMENTS = [
    ("J1", "dev-j", 100, 200, {"1": "GND", "2": "NET_VIN"}),
    ("U1", "dev-u", 300, 200, {"1": "NET_VIN", "2": "GND", "3": "NET_FB1", "4": "NET_SW1", "5": "NET_VOUT2", "6": "NET_SW2"}),
    ("R1", "dev-r20k", 420, 260, {"1": "NET_VOUT1", "2": "NET_FB1"}),
    ("R2", "dev-r2k", 420, 200, {"1": "NET_FB1", "2": "GND"}),
    ("R3", "dev-r221k", 500, 140, {"1": "NET_VOUT2", "2": "GND"}),
    ("C1", "dev-c", 180, 260, {"1": "NET_VIN", "2": "GND"}),
    ("C2", "dev-c", 180, 140, {"1": "NET_VIN", "2": "GND"}),
]


def _row(header: dict, body: dict | None) -> str:
    payload = "" if body is None else json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    return json.dumps(header, separators=(",", ":"), ensure_ascii=False) + "||" + payload + "|"


def _dochead(doc_type: str, uuid: str, ticket: int = 1) -> str:
    return _row({"type": "DOCHEAD", "ticket": ticket}, {"docType": doc_type, "uuid": uuid, "client": "aabbccddeeff0011"})


def _attr(record_id: str, parent: str, key: str, value: str, ticket: int, x: float = 0, y: float = 0) -> str:
    return _row(
        {"type": "ATTR", "ticket": ticket, "id": record_id},
        {"parentId": parent, "key": key, "value": value, "positionX": x, "positionY": y},
    )


def build_epru(*, disagree: bool = False) -> str:
    lines: list[str] = []
    ticket = 2
    for symbol_id, pins in SYMBOLS.items():
        lines.append(_dochead("SYMBOL", symbol_id))
        for pin_id, x, y, number, name in pins:
            lines.append(
                _row(
                    {"type": "PIN", "ticket": ticket, "id": pin_id},
                    {"x": x, "y": y, "length": 10, "rotation": 0, "display": True, "locked": False, "zIndex": 1, "color": None, "pinShape": "NONE"},
                )
            )
            ticket += 1
            lines.append(_attr(f"{pin_id}n", pin_id, "Pin Number", number, ticket, x, y))
            ticket += 1
            lines.append(_attr(f"{pin_id}m", pin_id, "Pin Name", name, ticket, x, y))
            ticket += 1
    for device_id, (symbol_id, name, description) in DEVICES.items():
        lines.append(_dochead("DEVICE", device_id))
        lines.append(_row({"type": "META", "ticket": ticket, "id": "META"}, {"title": name, "description": description}))
        ticket += 1
        lines.append(_attr(f"{device_id}s", "", "Symbol", symbol_id, ticket))
        ticket += 1
        lines.append(_attr(f"{device_id}n", "", "Name", name, ticket))
        ticket += 1
        lines.append(_attr(f"{device_id}v", "", "Value", name, ticket))
        ticket += 1

    lines.append(_dochead("SCH_PAGE", "page-1"))
    for ref, device_id, x, y, nets in PLACEMENTS:
        symbol_id, value, _description = DEVICES[device_id]
        component_id = f"sch-{ref.lower()}"
        lines.append(
            _row(
                {"type": "COMPONENT", "ticket": ticket, "id": component_id},
                {"partId": "", "positionX": x, "positionY": y, "rotation": 0, "isMirror": False},
            )
        )
        ticket += 1
        lines.append(_attr(f"{component_id}d", component_id, "Designator", ref, ticket, x, y))
        ticket += 1
        lines.append(_attr(f"{component_id}v", component_id, "Device", device_id, ticket, x, y))
        ticket += 1
        lines.append(_attr(f"{component_id}s", component_id, "Symbol", symbol_id, ticket, x, y))
        ticket += 1
        lines.append(_attr(f"{component_id}val", component_id, "Value", value, ticket, x, y))
        ticket += 1
        for pin_id, px, py, number, _name in SYMBOLS[symbol_id]:
            net = nets[number]
            if disagree and ref == "R1" and number == "1":
                # Join R1 pin 1 to the feedback island so grouping, not the
                # net name, is what the schematic-vs-PCB check can see.
                net = "NET_FB1"
            wx, wy = x + px, y + py
            wire_id = f"w-{ref}-{number}"
            lines.append(
                _row(
                    {"type": "WIRE", "ticket": ticket, "id": wire_id},
                    {"dots": [[wx, wy, wx + 5, wy]]},
                )
            )
            ticket += 1
            lines.append(_attr(f"{wire_id}n", wire_id, "NET", net, ticket, wx, wy))
            ticket += 1

    lines.append(_dochead("PCB", "pcb-1"))
    for ref, device_id, x, y, nets in PLACEMENTS:
        _symbol_id, value, _description = DEVICES[device_id]
        component_id = f"pcb-{ref.lower()}"
        lines.append(
            _row(
                {"type": "COMPONENT", "ticket": ticket, "id": component_id},
                {
                    "positionX": x,
                    "positionY": y,
                    "layerId": 1,
                    "attrs": {"Value": value, "Unique ID": component_id},
                },
            )
        )
        ticket += 1
        lines.append(_attr(f"{component_id}des", component_id, "Designator", ref, ticket))
        ticket += 1
        lines.append(_attr(f"{component_id}dev", component_id, "Device", device_id, ticket))
        ticket += 1
        lines.append(_attr(f"{component_id}fp", component_id, "Footprint", f"fp-{device_id}", ticket))
        ticket += 1
        lines.append(_attr(f"{component_id}val", component_id, "Value", value, ticket))
        ticket += 1
        for number, net in nets.items():
            pad_id = json.dumps(["PAD_NET", component_id, number, f"e{number}"], separators=(",", ":"))
            lines.append(
                _row(
                    {"type": "PAD_NET", "ticket": ticket, "id": pad_id},
                    {"padNet": net, "padLen": 10},
                )
            )
            ticket += 1
    lines.append(_dochead("CONFIG", "cfg-1"))
    lines.append(_row({"type": "META", "ticket": ticket, "id": "META"}, {"title": "standin_dual_buck"}))
    return "\n".join(lines) + "\n"


def write_bom(path: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "BOM"
    sheet.append(
        [
            "Designator",
            "Comment",
            "Value",
            "Footprint",
            "Manufacturer Part",
            "Manufacturer",
            "Quantity",
            "Supplier Part",
        ]
    )
    sheet.append(["J1", "CONN-2", "CONN-2", "HDR-2", "CONN-2", "Generic", 1, "C0001"])
    sheet.append(["U1", "LM2717-ADJ", "LM2717-ADJ", "TSSOP-20", "LM2717MT-ADJ", "TI", 1, "C0002"])
    sheet.append(["R1", "20kΩ", "20kΩ", "R0603", "RC0603-20K", "Generic", 1, "C0003"])
    sheet.append(["R2", "2kΩ", "2kΩ", "R0603", "RC0603-2K", "Generic", 1, "C0004"])
    sheet.append(["R3", "221kΩ", "221kΩ", "R0603", "RC0603-221K", "Generic", 1, "C0005"])
    sheet.append(["C1,C2", "100nF", "100nF", "C0603", "CL10B104", "Generic", 2, "C0006"])
    book.save(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    epru = build_epru()
    (OUT / "dual_buck.epru").write_text(epru, encoding="utf-8")
    archive = OUT / "dual_buck.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("project2.json", json.dumps({"title": "standin_dual_buck", "editorVersion": "3.2.0"}))
        handle.writestr("dual_buck.epru", epru)
    write_bom(OUT / "bom_dual_buck.xlsx")
    (OUT / "board.yaml").write_text(
        "board_name: Stand-in dual buck\n"
        "revision: A\n"
        "project: standin_dual_buck\n"
        "resistor_tolerance_percent: 1\n"
        "inputs:\n"
        "  - id: vin\n"
        "    connector: J1\n"
        "    nominal_voltage_v: 12.0\n"
        "    tolerance_percent: 2\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
