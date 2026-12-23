# schematic-testgen

Schematic test-case generator for industrial control boards. It reads a KiCad 10, EasyEDA, or Altium schematic (or netlist) plus a CSV BOM, derives the expected electrical value at every test point from the upstream nodes, and writes plain-English steps a technician can run with a bench power supply and a multimeter.

A second command, `testgen panel`, reads an industrial control or protection panel drawing set supplied as a vector PDF and writes a technician pack from the equipment list and the terminal connection tables. That path is fully offline: no LLM, no OCR, and no network call.

The same tree runs on a Windows 10/11 laptop and on Ubuntu. Paths inside the code go through `pathlib`.

## Pipeline

1. **EDA adapter.** Auto-detect KiCad 10 (`.kicad_sch` / `.kicad_pro`), EasyEDA Standard JSON, EasyEDA Pro `.epro` / `.epru` / `.zip` (project2.json + `.epru`) / JSON netlist, or Altium Protel `.NET` / `.SchDoc` / `.PrjPcb`. `--eda auto|kicad|easyeda|altium` overrides detection.
2. **Parser.** Normalize components, pin names, pin-to-net connectivity, and the CSV or XLSX BOM into one board graph.
3. **Rule derivation.** Match regulators, module rails, LED drivers, and high-side switches. A block with no rule is emitted as `needs_rule`. The solver does not invent a voltage.
4. **Worst-case limits.** Propagate resistor, Vref, and supply tolerances into min/typ/max windows.
5. **ngspice DC cross-check.** When the shared library is available, divider feedback and LED branch current are checked against the hand calculation.
6. **Solver IR.** Write `solver_ir.json` (schema version 1.2).
7. **Optional LLM wording.** If `LLM_BASE_URL` is set, an OpenAI-compatible endpoint (local Ollama or vLLM) may rewrite each step.
8. **Grounding validation.** Every designator and every number in model prose has to appear in the solver output. Ungrounded wording falls back to the template.
9. **Export.** Write the technician workbook (`.xlsx`) and PDF (`.pdf`).

## Layout

```
src/testgen/          library (adapters, IR models, solver, exporter, tool location)
src/testgen/adapters/ KiCad, EasyEDA, and Altium loaders
src/testgen/panel/    Vector-PDF panel drawing reader and technician pack
reference_board/      KiCad 10 project, netlist, BOM, answer key
schemas/              solver_ir.schema.json and panel_pack.schema.json
templates/            blank technician workbook and a filled sample
tests/                pytest, including synthetic EasyEDA, Altium, and panel stand-ins
```

Console entry points, installed with the package:

| Command | What it does |
| --- | --- |
| `python -m testgen.reference.generate_board` | Rewrite the schematic, netlist, and BOM from the part list |
| `python -m testgen.exporter.template` | Rewrite the blank workbook |
| `python -m testgen.exporter.fill_sheet` | Fill the workbook from `expected_ir.json` |
| `testgen doctor` | Locate KiCad and ngspice, then check a 22 kΩ / 10 kΩ divider at 5 V |
| `testgen run` | Solve a board and write `solver_ir.json`, Excel, and PDF |
| `testgen panel` | Read a panel drawing PDF and write the panel technician pack |
| `python -m testgen.tools.locate` | Print the kicad-cli and ngspice paths that were found |

## Python

`requires-python` is `>=3.11`. CI runs pytest on Python 3.11 and 3.14, on `ubuntu-latest` and `windows-latest`.

The Ubuntu 26.04 developer laptop has system Python 3.14.4 at `/usr/bin/python3`. Other toolchains, including an ESP-IDF virtualenv, can put a different `python3` first on `PATH`. Create the venv from the system interpreter:

```bash
/usr/bin/python3 -m venv .venv
```

Do that on Ubuntu even if `python3 --version` already looks right.

## Ubuntu 26.04

KiCad 10.0.9 from the official 10.0 PPA, ngspice 45 and `libngspice0` from apt:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip ngspice libngspice0
sudo add-apt-repository ppa:kicad/kicad-10.0-releases
sudo apt update
sudo apt install -y kicad
```

`kicad-cli` lands on `/usr/bin/kicad-cli`. `ngspice` lands on `/usr/bin/ngspice`. The shared library from `libngspice0` is `libngspice.so.0` (usually under `/usr/lib/x86_64-linux-gnu/`). PySpice asks for `libngspice.so`. Either install the dev package, which adds that symlink, or point at the versioned file:

```bash
sudo apt install -y libngspice-dev
# or, without the dev package:
export NGSPICE_LIBRARY_PATH=/usr/lib/x86_64-linux-gnu/libngspice.so.0
```

Then the project venv, from the system Python:

```bash
cd schematic-testgen
/usr/bin/python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[dev]"
python -m pytest
python -m testgen.tools.locate
testgen doctor
```

`testgen doctor` is the smoke check: it prints the KiCad prefix, `kicad-cli` and its version, the ngspice library, and the DC midpoint of a 22 kΩ / 10 kΩ divider biased at 5 V. That midpoint is 1.5625 V.

## Solve a board

The input voltage has to be in the board config. If it is missing, the command exits with an error and does not guess. Nothing is sent to an LLM unless `LLM_BASE_URL` is set, and ungrounded wording falls back to the template.

`LM2717` and `LM2717-ADJ` are different parts. The solver tells them apart from the part value and the manufacturer part number. The fixed `LM2717` datasheet gives only typical voltages, so `board.yaml` must set `regulator_tolerance_percent` before those rails get pass limits. If that field is missing, the rails stay unsolved and the sheet says what to add. `vref_tolerance_percent` is still the override for parts whose datasheet already has a reference band.

KiCad 10 stand-in (the committed `.net` is used when `kicad-cli` is not available):

```bash
testgen run tests/fixtures/standin_lte_breakout \
  --bom tests/fixtures/standin_lte_breakout/bom_kicad.csv \
  --board-config tests/fixtures/standin_lte_breakout/board.yaml \
  --out /tmp/standin-out
```

EasyEDA Standard JSON, or an EasyEDA Pro `.epro` archive / JSON netlist:

```bash
testgen run tests/fixtures/standin_easyeda \
  --bom tests/fixtures/standin_easyeda/bom_easyeda.csv \
  --board-config tests/fixtures/standin_easyeda/board.yaml \
  --eda easyeda \
  --out /tmp/standin-easyeda
```

EasyEDA Pro `.epru` (standalone or inside a `.zip` with `project2.json`) plus an `.xlsx` BOM:

```bash
testgen run tests/fixtures/standin_dual_buck/dual_buck.epru \
  --bom tests/fixtures/standin_dual_buck/bom_dual_buck.xlsx \
  --board-config tests/fixtures/standin_dual_buck/board.yaml \
  --eda easyeda \
  --out /tmp/standin-dual-buck
```

Altium Protel netlist, optionally with `.SchDoc` for pin names and component metadata:

```bash
testgen run tests/fixtures/standin_altium \
  --bom tests/fixtures/standin_altium/bom_altium.csv \
  --board-config tests/fixtures/standin_altium/board.yaml \
  --eda altium \
  --out /tmp/standin-altium
```

`--eda auto` is the default. A folder that contains both an Altium `.NET` and a `.SchDoc` uses the netlist for connectivity and reads pin names from the schematic. EasyEDA Pro `.epru` files are line-oriented `header||body|` records. When both PCB `PAD_NET` connectivity and schematic wiring are present, the PCB map is authoritative and a warning is emitted if a pin disagrees. EasyEDA BOM columns such as `Designator`, `Name`/`Value`/`Comment`, `Footprint`, `Manufacturer Part`, and `Supplier Part`/`LCSC Part` are accepted from `.csv` or `.xlsx`, including UTF-8, UTF-8-SIG, and UTF-16. Altium BOM columns such as `Designator`, `Comment`, `Description`, `Footprint`, and `LibRef` are accepted with comma or semicolon separators.

## Panel drawing set

`testgen panel` reads a multi-sheet vector PDF. It classifies every page as an equipment list, a terminal connection table, a name plate list, other, or no readable text. Pages without a text layer are listed as needing OCR or manual reading. Every unreadable equipment list or connection table is reported in one run, and the command exits non-zero without writing a pack. An unreadable name plate list is supporting data only: the run continues and lists that page as not read.

Phase 1 is a parts check: one row per physical designator, with Ok / Missing / Mismatch, as-mounted, and remarks. Missing drawing values are printed as `to be confirmed`. Phase 2 is a power-off continuity check for each tabulated wire and each graphic link. Destinations on another panel are listed separately. The continuity limit comes from `--panel-config`; without it the sheet says `Record reading; limit to be confirmed`. No supply voltage is assumed. Wires that run directly between devices do not appear in terminal tables and are not covered.

```bash
python tests/fixtures/build_panel_pdfs.py --out /tmp/standin-panel
testgen panel /tmp/standin-panel/example_panel.pdf \
  --panel-config /tmp/standin-panel/panel.yaml \
  --out /tmp/standin-panel-out
```

The command writes `panel_pack.json` (schema `schemas/panel_pack.schema.json`), `panel_technician_sheet.xlsx`, and `panel_technician_sheet.pdf`. PDF reading uses pdfplumber, which installs with pip on Windows and Ubuntu. Poppler is not required.

## Windows 10 and 11

Install Python 3.11 through 3.14 from python.org (3.13 is fine) and check "Add python.exe to PATH". Install KiCad 10.0. Do not assume it lives in `C:\Program Files\KiCad`. A normal install on another drive looks like `T:\KiCad` (KiCad 10.0.8), with `kicad-cli.exe` and KiCad's own `ngspice.dll` (ngspice 46) both in `T:\KiCad\bin`.

The locator checks environment variables first, then `PATH`, then default directories (`C:\Program Files\KiCad\10.0\bin` is only that last fallback):

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[dev]"
python -m pytest
testgen doctor
```

Set the user environment variables to the real install, then open a new shell so the venv sees them:

```
KICAD_CLI=T:\KiCad\bin\kicad-cli.exe
NGSPICE_LIBRARY_PATH=T:\KiCad\bin\ngspice.dll
```

`testgen doctor` loads that DLL. Before the load it sets `NgSpiceShared.LIBRARY_PATH` and `NgSpiceShared.NGSPICE_PATH`, and it calls `os.add_dll_directory` on `T:\KiCad\bin`. PySpice 1.5 crashes with `TypeError: Path(None)` in `NgSpiceShared._load_library` if `NGSPICE_PATH` is left unset, because it derives `SPICE_LIB_DIR` from that attribute.

Two messages from this setup are harmless. Doctor silences them (PySpice's logger is raised to ERROR, and the process stderr handle is pointed at the null device while ngspice loads):

* `can't find the initialization file spinit` — ngspice did not find `share\ngspice\scripts\spinit`. DC operating point does not need it.
* `Unsupported Ngspice version 46` — PySpice 1.5's version table stops before the ngspice shipped with KiCad 10. The operating-point call still returns the divider voltage.

`pyspice-post-installation --install-ngspice-dll` is an older fallback DLL inside the PySpice package. Prefer KiCad's `ngspice.dll`. PowerShell execution policy can block `Activate.ps1`. `.\.venv\Scripts\activate.bat` from `cmd.exe` is the fallback. This repo does not ship its own `.bat` or `.ps1`.

EasyEDA and Altium parsing is pure Python. Altium `.SchDoc` files are OLE2 compound documents and are read with `olefile`.

## Environment

Copy `.env.example` to `.env` when a local model endpoint is available. The client factory uses:

| Variable | Example | Meaning |
| --- | --- | --- |
| `LLM_BASE_URL` | `http://127.0.0.1:11434/v1` | OpenAI-compatible base URL (Ollama or vLLM) |
| `LLM_API_KEY` | `ollama` | Key. Ollama ignores the value but the client requires one |
| `LLM_MODEL` | `llama3.1` | Model name served by that endpoint |
| `KICAD_CLI` | `T:\KiCad\bin\kicad-cli.exe` | Checked first, before `PATH` and default install directories |
| `NGSPICE_BIN` | `/usr/bin/ngspice` | Same order for the ngspice executable |
| `NGSPICE_LIBRARY_PATH` | `T:\KiCad\bin\ngspice.dll` | Same order for the shared library. On Ubuntu this is often `libngspice.so.0` |

`testgen doctor` calls `configure_pyspice`, which sets `NGSPICE_LIBRARY_PATH`, `NgSpiceShared.LIBRARY_PATH`, and `NgSpiceShared.NGSPICE_PATH` before the simulator starts. On Windows it also calls `os.add_dll_directory` on the DLL directory.

## PDF

WeasyPrint is not a dependency. It needs GTK, which is a poor install on Windows. PDF uses **fpdf2**, which is pure Python and installs with pip on both operating systems. `testgen run` writes `technician_sheet.pdf` next to the Excel workbook.

## Dependencies and Python 3.14

Declared in `pyproject.toml`: sexpdata, pandas, networkx, PySpice, pydantic, openpyxl, fastapi, openai, fpdf2, jsonschema, PyYAML, olefile, pdfplumber. Dev extras add pytest and httpx. pdfplumber is MIT-licensed and pulls pdfminer.six (MIT).

PySpice 1.5 is a universal wheel (`py3-none-any`, `Requires-Python >=3.6`), so it does not need its own 3.14 wheel. It pulls in numpy, scipy, and matplotlib, which do publish 3.14 wheels. If pip tries to compile those from source, upgrade pip first (`python -m pip install -U pip`) so it can see the wheels.

PySpice 1.5's author tested the shared-library binding through ngspice 34. Ubuntu 26.04 ships ngspice 45, and KiCad 10 on Windows ships ngspice 46 in `<KiCad>\bin\ngspice.dll`. `import PySpice` does not load the library. `testgen doctor` does, for one DC operating point: 5 V across 22 kΩ over 10 kΩ must read 1.5625 V. That check has been run against KiCad's ngspice 46 DLL. The "unsupported version" warning and a missing `spinit` file do not fail the operating point; doctor silences both, and the divider node is named `vin` so PySpice does not warn that `in` is a Python keyword.

## Reference board

`reference_board/` is a 5-stage 24 V industrial control interface, revision A. One sheet, A3, KiCad file format version `20260306` (what KiCad 10.0 writes). Symbols are embedded in the schematic, so the sheet does not depend on a global symbol library. There is no PCB yet.

| Stage | What it does | Test limit |
| --- | --- | --- |
| Input protection | J1, fuse F1, TVS D1 (SMBJ24A), series Schottky D2 (SS34) | `NET_24V_PROT` 23.20 to 23.70 V, typical 23.45 V |
| Primary buck | U1 LM2596S-5.0, 33 µH, 1N5822 catch diode, 220 µF | `NET_5V_RAIL` 4.85 to 5.15 V, ripple under 50 mVpp |
| Logic LDO | U2 AMS1117-3.3, 22 µF output cap, 330 Ω load | `NET_3V3_RAIL` 3.20 to 3.40 V |
| Sensor conditioning | J3 is 0 to 10 V. R4 = 22 kΩ 1%, R5 = 10 kΩ 1%, LM358 U3A follower | `NET_ADC_CH0` 0.00 to 3.13 V nominal. At 5 V in, 1.53 to 1.60 V |
| Opto-isolated output | J4 (`NET_MCU_DO1`) through PC817 U4 and IRF9540 Q1 | J2 / `NET_OUT_24V` is 0 V off and about 23.40 V on |

Logic ground and power ground are tied together on this board so a technician can use one meter reference (black lead on TP10). The optocoupler still sits between the MCU pin and the MOSFET gate. A later fully isolated board would split the grounds; the numbers in the answer key assume the common ground.

R7 (47 Ω, 2 W) is a preload on the 5 V rail so the buck is not unloaded. A power-off ohms check of that rail should read about 47 Ω. That is the resistor, not a short. R8 (330 Ω) and R13 (2.2 kΩ) are the same kind of deliberate load on the 3.3 V rail and the switched output.

Test points TP1–TP12 are on the key nets. TP11 is the buck switch node. It is on the schematic for a scope, and it is **not** on the technician sheet. Do not measure it with a DC voltmeter.

Each node in the answer key has a short worst-case note: Schottky drop for the protected rail, the LM2596 +/-4% datasheet band versus the tighter 4.85–5.15 V bench window, the AMS1117 band and dropout headroom, the 1% divider stack plus LM358 offset inside the +/-2.5% ADC window, and the MOSFET drop once the 12 V zener has clamped Vgs.

### Open it in KiCad 10

1. Install KiCad 10.0 (10.0.9 on the Ubuntu laptop).
2. File → Open Project → `reference_board/reference_board.kicad_pro`.
3. If KiCad offers to upgrade or rewrite the project file, accept it and save. The committed `.kicad_pro` is a small version-3 project file. KiCad 10 fills in the rest on first save.
4. The schematic should show five stage notes on one A3 sheet. Parts are connected by net labels on short pin stubs, not by long wires across the page. The labels are the nets.
5. Run Inspect → Electrical Rules Checker. Power flags are on `NET_24V_PROT` and on GND. Report anything ERC marks as an error.
6. Footprint names point at the KiCad 10 libraries (`Resistor_SMD:R_0805_2012Metric`, `Package_TO_SOT_SMD:TO-263-5_TabPin3`, and so on). Confirm each one in the footprint library before a PCB is started. A missing footprint does not stop the schematic from opening. There is no `.kicad_pcb` in this phase.
7. Hover `NET_24V_PROT`, `NET_5V_RAIL`, `NET_3V3_RAIL`, `NET_ADC_CH0`, and `NET_OUT_24V` and check that the highlighted pins match the BOM.

The Ubuntu CI job installs ngspice, `libngspice0`, and KiCad 10 from the 10.0 PPA, then checks that `kicad-cli` netlist export of the stand-in matches the committed `.net`. On an Ubuntu 26.04 amd64v3 runner the PPA source is pinned to `amd64`, because that PPA publishes the `kicad` binary only in the amd64 index. Opening the sheet in the KiCad 10 GUI is still a local check.

### Regenerate

The committed schematic, netlist, and BOM are produced by one part list (`src/testgen/reference/board_spec.py`). From the venv:

```bash
python -m testgen.reference.generate_board
python tests/fixtures/build_standin.py
python tests/fixtures/build_cross_eda.py
python tests/fixtures/build_dual_buck.py
python tests/fixtures/build_panel_pdfs.py --out /tmp/standin-panel
```

That command is the same on Windows and Ubuntu. The KiCad generator rewrites:

- `reference_board/reference_board.kicad_sch`
- `reference_board/reference_board.kicad_pro`
- `reference_board/reference_board.net`
- `reference_board/reference_board_bom.csv`

`build_cross_eda.py` rewrites the synthetic EasyEDA and Altium stand-ins of the LTE breakout. `build_dual_buck.py` rewrites the synthetic EasyEDA Pro dual-buck `.epru`, `.zip`, and `.xlsx` BOM. Those fixtures are stand-ins, not customer boards.

To cross-check with KiCad itself, export a netlist and a BOM. The KiCad netlist's tool line and timestamp will not byte-match the committed file. Compare reference designators, pin numbers, and net names.

Ubuntu, from the repo root, with `kicad-cli` on `PATH`:

```bash
kicad-cli sch export netlist --format kicadsexpr -o reference_board/reference_board.net reference_board/reference_board.kicad_sch
kicad-cli sch export bom --fields "Reference,Value,Tolerance,Footprint,${Manufacturer Part Number},Description" --labels "Reference,Value,Tolerance,Footprint,Manufacturer Part Number,Description" --group-by "Reference" --sort-field "Reference" -o reference_board/reference_board_bom.csv reference_board/reference_board.kicad_sch
```

Windows, from `cmd.exe` or PowerShell, if the installer did not put `kicad-cli` on `PATH`:

```bat
"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe" sch export netlist --format kicadsexpr -o reference_board\reference_board.net reference_board\reference_board.kicad_sch
"C:\Program Files\KiCad\10.0\bin\kicad-cli.exe" sch export bom --fields "Reference,Value,Tolerance,Footprint,${Manufacturer Part Number},Description" --labels "Reference,Value,Tolerance,Footprint,Manufacturer Part Number,Description" --group-by "Reference" --sort-field "Reference" -o reference_board\reference_board_bom.csv reference_board\reference_board.kicad_sch
```

Run `kicad-cli sch export bom --help` on the installed 10.0.9 if a flag is rejected. Field grouping has moved between minor releases. The generator output is the file the tests lock to the schematic.

## Answer key and technician sheet

`schemas/solver_ir.schema.json` is the frozen intermediate representation (schema version 1.2). `src/testgen/ir/models.py` is the matching pydantic model (frozen, extra fields forbidden). `reference_board/expected_ir.json` is the answer key and is validated against both.

The workbook has three sections: Power-Off Safety, Power-On Rails, and Signal & Functional. Columns are step number, test point, instrument setting, stimulus/setup, instruction, expected min, expected max, measured value, pass/fail, and if-fail check. The header has board name, revision, technician, date, and sign-off. Yellow cells are the ones the technician fills in.

```bash
python -m testgen.exporter.template
python -m testgen.exporter.fill_sheet
```

That rewrites `templates/technician_test_sheet.xlsx` and `templates/sample_filled_test_sheet.xlsx`. Board name and revision come from the answer key. Technician, date, sign-off, measured value, and pass/fail stay blank.

## Tests

```bash
python -m pytest
```

GitHub Actions (`.github/workflows/ci.yml`) runs that on Ubuntu and Windows for Python 3.11 and 3.14. The Ubuntu job installs ngspice, `libngspice0`, and KiCad 10 from the 10.0 PPA. Windows jobs use KiCad and ngspice only when those tools are already on the machine.

`.gitattributes` stores text as LF, marks `.xlsx`, `.epro`, and `.SchDoc` as binary, and would store `.bat` / `.ps1` as CRLF if one is added later.

## What this tree does not do

- No full-board ngspice solve of every net. Divider and LED branches are cross-checked when the ngspice library is present.
- No PCB extraction. Connectivity comes from the schematic, the exported netlist, or both.
- No GUI beyond the technician workbook and PDF.
- Panel circuit-diagram tracing, OCR, and vision are out of scope. A panel pack covers equipment-list parts and terminal-table wires only.
