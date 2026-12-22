"""Build synthetic EasyEDA and Altium stand-ins of the LTE breakout."""

from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path

from testgen.adapters.olewrite import write_ole_stream
from testgen.reference.board_spec import Part

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_standin import SYMBOLS_LOCAL, _parts

HERE = Path(__file__).resolve().parent
EASY = HERE / "standin_easyeda"
ALTIUM = HERE / "standin_altium"

BOARD_YAML = """board_name: Stand-in LTE breakout
revision: A
project: standin_lte_breakout
resistor_tolerance_percent: 1
vref_tolerance_percent: 1
inputs:
  - id: vin
    connector: J1
    nominal_voltage_v: 5.0
    tolerance_percent: 2
  - id: v3v3
    connector: J3
    nominal_voltage_v: 3.3
    tolerance_percent: 2
led:
  forward_voltage_v: 2.0
  forward_tolerance_v: 0.2
  vce_sat_v: 0.2
"""

TP_NETS = {
    "TP1": "NET_VIN",
    "TP2": "NET_VBAT",
    "TP3": "NET_FB",
    "TP4": "NET_VDD_EXT",
    "TP5": "NET_3V3",
    "TP8": "NET_LED0_A",
    "TP9": "NET_MYSTERY",
    "TP10": "GND",
}


def _placed():
    parts = list(_parts())
    placed = []
    for part in parts:
        pins = {pin.number: pin.name for pin in SYMBOLS_LOCAL[part.symbol].units[part.unit]}
        placed.append((part, pins))
    for ref, net in TP_NETS.items():
        placed.append(
            (
                Part(
                    ref=ref,
                    symbol="TP",
                    value="TestPoint",
                    x=0,
                    y=0,
                    angle=0,
                    unit=1,
                    footprint="standin:ref",
                    tolerance="n/a",
                    mpn="n/a",
                    description=f"Test point on {net}",
                    pins=(("1", net),),
                ),
                {"1": "1"},
            )
        )
    return placed


def _easyeda_pin(number: str, name: str, x: int, y: int, gid: str) -> str:
    return (
        f"P~show~0~{number}~{x}~{y}~0~{gid}~0^^{x}~{y}^^M {x} {y} h -10~#880000"
        f"^^1~{x}~{y}~0~{name}~start~~~^^1~{x}~{y}~0~{number}~start~~~^^0~{x}~{y}^^0~"
    )


def _easyeda_json(placed) -> dict:
    shapes: list[str] = []
    gid = 1
    cursor_y = 40
    for part, pin_names in placed:
        origin_x, origin_y = 80, cursor_y
        children = [
            f"T~P~{origin_x}~{origin_y - 16}~0~#000080~Arial~~~~~comment~{part.ref}~1~start~gge{gid}",
        ]
        gid += 1
        children.append(
            f"T~N~{origin_x}~{origin_y - 8}~0~#000080~Arial~~~~~comment~{part.value}~1~start~gge{gid}"
        )
        gid += 1
        for offset, (number, net) in enumerate(part.pins):
            px, py = origin_x + 40, origin_y + offset * 20
            children.append(_easyeda_pin(number, pin_names.get(number, number), px, py, f"gge{gid}"))
            gid += 1
            lx, ly = px + 30, py
            shapes.append(f"W~{px} {py} {lx} {ly}~#008800~1~0~none~gge{gid}~0")
            gid += 1
            if net == "GND":
                shapes.append(
                    f"F~part_netLabel_gnD~{lx}~{ly}~0~gge{gid}~0^^{lx}~{ly}^^GND~#000080~{lx}~{ly}~0~start~1~Arial~"
                )
            else:
                shapes.append(f"N~{lx}~{ly}~0~#0000FF~{net}~gge{gid}~start~{lx}~{ly}~Arial~")
            gid += 1
            shapes.append(f"J~{px}~{py}~2.5~#CC0000~gge{gid}~0")
            gid += 1
        params = (
            f"package`{part.footprint}`name`{part.value}`Designator`{part.ref}"
            f"`Value`{part.value}`Tolerance`{part.tolerance}"
        )
        lib = f"LIB~{origin_x}~{origin_y}~{params}~0~0~gge{gid}~0#@$" + "#@$".join(children)
        gid += 1
        shapes.append(lib)
        cursor_y += 20 * max(1, len(part.pins)) + 40
    return {
        "head": {"docType": "1", "editorVersion": "6.5.0", "title": "standin_lte_breakout"},
        "canvas": "CA~2000~4000~#FFFFFF~yes~#CCCCCC~10~2000~4000~line~10~pixel~5~0~0",
        "shape": shapes,
        "BBox": {"x": 0, "y": 0, "width": 400, "height": cursor_y},
    }


def _pro_netlist(placed) -> dict:
    components = {}
    for index, (part, pin_names) in enumerate(placed, start=1):
        pins = {}
        for number, net in part.pins:
            pins[number] = {
                "name": pin_names.get(number, number),
                "number": number,
                "net": net,
                "props": {"Pin Number": number},
            }
        components[f"gge{index}"] = {
            "props": {
                "Designator": part.ref,
                "Value": part.value,
                "Name": part.value,
                "FootprintName": part.footprint,
                "Description": part.description,
                "Tolerance": part.tolerance,
            },
            "pinInfoMap": pins,
        }
    return {"version": "2.0.0", "components": components, "designRule": {}, "differentialPair": {}, "netClass": {}}


def _write_easyeda_bom(placed, path: Path) -> None:
    grouped: dict[tuple[str, str, str], list[str]] = {}
    for part, _pins in placed:
        grouped.setdefault((part.value, part.footprint, part.tolerance), []).append(part.ref)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "Designator",
                "Name",
                "Footprint",
                "Quantity",
                "Manufacturer Part",
                "Supplier Part",
                "Tolerance",
            ],
            lineterminator="\n",
        )
        writer.writeheader()
        for (value, footprint, tolerance), refs in grouped.items():
            writer.writerow(
                {
                    "Designator": ", ".join(refs),
                    "Name": value,
                    "Footprint": footprint,
                    "Quantity": str(len(refs)),
                    "Manufacturer Part": "STANDIN",
                    "Supplier Part": "C0000",
                    "Tolerance": tolerance,
                }
            )


def _write_altium_bom(placed, path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["Designator", "Comment", "Description", "Footprint", "LibRef", "Tolerance"],
            lineterminator="\n",
        )
        writer.writeheader()
        for part, _pins in placed:
            writer.writerow(
                {
                    "Designator": part.ref,
                    "Comment": part.value,
                    "Description": part.description,
                    "Footprint": part.footprint,
                    "LibRef": part.value or part.ref,
                    "Tolerance": part.tolerance,
                }
            )


def _protel_netlist(placed) -> str:
    lines: list[str] = []
    nets: dict[str, list[str]] = {}
    for part, _pins in placed:
        lines.extend(["[", part.ref, part.footprint, part.value, "", "", "", "]"])
        for number, net in part.pins:
            nets.setdefault(net, []).append(f"{part.ref}-{number}")
    for name, nodes in nets.items():
        lines.append("(")
        lines.append(name)
        lines.extend(nodes)
        lines.append(")")
    return "\n".join(lines) + "\n"


def _schdoc_record(fields: list[tuple[str, str]]) -> bytes:
    payload = "|" + "|".join(f"{key}={value}" for key, value in fields) + "\x00"
    raw = payload.encode("latin-1")
    return len(raw).to_bytes(4, "little") + raw


def write_schdoc(path: Path, placed) -> None:
    records = [
        _schdoc_record(
            [
                ("HEADER", "Protel for Windows - Schematic Capture Binary File Version 5.0"),
                ("WEIGHT", str(2 + 6 * len(placed))),
            ]
        ),
        _schdoc_record([("RECORD", "31"), ("FONTIDCOUNT", "1"), ("SIZE1", "10"), ("FONTNAME1", "Times New Roman")]),
    ]
    object_index = 1
    cursor_y = 100
    for part, pin_names in placed:
        component_index = object_index
        records.append(
            _schdoc_record(
                [
                    ("RECORD", "1"),
                    ("LIBREFERENCE", part.value or part.ref),
                    ("COMMENT", part.value),
                    ("LOCATION.X", "100"),
                    ("LOCATION.Y", str(cursor_y)),
                    ("PARTCOUNT", "2"),
                    ("INDEXINSHEET", str(component_index)),
                ]
            )
        )
        object_index += 1
        records.append(
            _schdoc_record(
                [
                    ("RECORD", "34"),
                    ("OWNERINDEX", str(component_index)),
                    ("TEXT", part.ref),
                    ("LOCATION.X", "100"),
                    ("LOCATION.Y", str(cursor_y + 20)),
                ]
            )
        )
        object_index += 1
        records.append(
            _schdoc_record(
                [
                    ("RECORD", "41"),
                    ("OWNERINDEX", str(component_index)),
                    ("NAME", "Value"),
                    ("TEXT", part.value),
                ]
            )
        )
        object_index += 1
        records.append(
            _schdoc_record(
                [
                    ("RECORD", "41"),
                    ("OWNERINDEX", str(component_index)),
                    ("NAME", "Tolerance"),
                    ("TEXT", part.tolerance),
                ]
            )
        )
        object_index += 1
        for offset, (number, net) in enumerate(part.pins):
            hot_x, hot_y = 200, cursor_y + offset * 20
            records.append(
                _schdoc_record(
                    [
                        ("RECORD", "2"),
                        ("OWNERINDEX", str(component_index)),
                        ("NAME", pin_names.get(number, number)),
                        ("DESIGNATOR", number),
                        ("LOCATION.X", str(hot_x - 10)),
                        ("LOCATION.Y", str(hot_y)),
                        ("PINLENGTH", "10"),
                        ("PINCONGLOMERATE", "0"),
                    ]
                )
            )
            object_index += 1
            label_x = hot_x + 30
            records.append(
                _schdoc_record(
                    [
                        ("RECORD", "27"),
                        ("LOCATIONCOUNT", "2"),
                        ("X1", str(hot_x)),
                        ("Y1", str(hot_y)),
                        ("X2", str(label_x)),
                        ("Y2", str(hot_y)),
                    ]
                )
            )
            object_index += 1
            if net == "GND":
                records.append(
                    _schdoc_record(
                        [
                            ("RECORD", "17"),
                            ("TEXT", "GND"),
                            ("LOCATION.X", str(label_x)),
                            ("LOCATION.Y", str(hot_y)),
                            ("STYLE", "4"),
                        ]
                    )
                )
            else:
                records.append(
                    _schdoc_record(
                        [
                            ("RECORD", "25"),
                            ("TEXT", net),
                            ("LOCATION.X", str(label_x)),
                            ("LOCATION.Y", str(hot_y)),
                        ]
                    )
                )
            object_index += 1
        cursor_y += 20 * max(1, len(part.pins)) + 40
    write_ole_stream(path, "FileHeader", b"".join(records))


def build() -> None:
    placed = _placed()
    EASY.mkdir(parents=True, exist_ok=True)
    ALTIUM.mkdir(parents=True, exist_ok=True)
    schematic = _easyeda_json(placed)
    (EASY / "standin.json").write_text(json.dumps(schematic, indent=2) + "\n", encoding="utf-8")
    (EASY / "standin.enet").write_text(json.dumps(_pro_netlist(placed), indent=2) + "\n", encoding="utf-8")
    with zipfile.ZipFile(EASY / "standin.epro", "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project.json", json.dumps({"title": "standin_lte_breakout", "schematics": {"1": "standin.json"}}))
        archive.writestr("standin.json", json.dumps(schematic))
        archive.writestr("netlist.enet", json.dumps(_pro_netlist(placed)))
    _write_easyeda_bom(placed, EASY / "bom_easyeda.csv")
    (EASY / "board.yaml").write_text(BOARD_YAML, encoding="utf-8")

    (ALTIUM / "standin.NET").write_text(_protel_netlist(placed), encoding="utf-8")
    write_schdoc(ALTIUM / "standin.SchDoc", placed)
    (ALTIUM / "standin.PrjPcb").write_text(
        "[Design]\nDocumentPath=standin.SchDoc\nOutputPath=standin.NET\n",
        encoding="utf-8",
    )
    _write_altium_bom(placed, ALTIUM / "bom_altium.csv")
    (ALTIUM / "board.yaml").write_text(BOARD_YAML, encoding="utf-8")
    print(f"Wrote {EASY} and {ALTIUM}")


if __name__ == "__main__":
    build()
