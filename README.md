# schematic-testgen

Schematic test-case generator for industrial control boards. It reads a KiCad schematic, a netlist, and a CSV BOM, derives the expected electrical value at every test point from the upstream nodes, and writes plain-English steps a technician can run with a bench power supply and a multimeter.

Phase 1 is the skeleton and the reference board. The solver limits in `reference_board/expected_ir.json` are a hand-written answer key. The Excel sheet is filled from that key with fixed template text. The language model is not called yet.

Target users are Siemens-style industrial OEMs. The same tree has to run on a Windows 10/11 laptop and on Ubuntu.

## Pipeline

1. **Parser.** Read the KiCad schematic, the exported netlist, and the CSV BOM.
2. **Graph builder.** Connect each node to the upstream nodes it depends on (`networkx`).
3. **Node solver.** Deterministic ngspice/PySpice for devices that have a model, plus parametric block rules for regulators and switches, with tolerance propagation.
4. **LLM writer.** An OpenAI-compatible API (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) turns the solver output into technician steps. Production is on-prem Ollama or vLLM.
5. **Grounding validator.** Every designator and every number in the prose has to appear in the solver output.
6. **UI / exporter.** The technician workbook (Excel now). PDF is optional and uses fpdf2.

## Layout

```
src/testgen/          library (IR models, KiCad helpers, exporter, tool location)
reference_board/      KiCad 10 project, netlist, BOM, answer key
schemas/              solver_ir.schema.json
templates/            blank technician workbook and a filled sample
tests/                pytest
```

Console entry points, installed with the package:

| Command | What it does |
| --- | --- |
| `python -m testgen.reference.generate_board` | Rewrite the schematic, netlist, and BOM from the part list |
| `python -m testgen.exporter.template` | Rewrite the blank workbook |
| `python -m testgen.exporter.fill_sheet` | Fill the workbook from `expected_ir.json` |
| `python -m testgen.tools.locate` | Print the kicad-cli and ngspice paths that were found |

Paths inside the code go through `pathlib`. There is no shell-only script.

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
```

## Windows 10 and 11

Install Python 3.11, 3.12, 3.13, or 3.14 from python.org and check "Add python.exe to PATH". Install KiCad 10.0 with the official installer. `kicad-cli.exe` is at:

```
C:\Program Files\KiCad\10.0\bin\kicad-cli.exe
```

The locator also searches `PATH` and `KICAD_CLI`.

PySpice loads `ngspice.dll`. From the activated venv, install the DLL the PySpice helper knows about:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e ".[dev]"
pyspice-post-installation --install-ngspice-dll
python -m pytest
python -m testgen.tools.locate
```

`pyspice-post-installation` is installed into `.venv\Scripts` and is on `PATH` after activation. It downloads the ngspice shared DLL into the PySpice package (`Spice64_dll\dll-vs\ngspice.dll`). That DLL is older than ngspice 45.

To use a current official Windows build instead, install ngspice, then set `NGSPICE_LIBRARY_PATH` to the full path of `ngspice.dll` and `NGSPICE_BIN` to `ngspice.exe` before importing PySpice. Historical layouts also include `C:\Spice64\bin`.

PowerShell execution policy can block `Activate.ps1`. `.\.venv\Scripts\activate.bat` from `cmd.exe` is the fallback. Both are produced by the stdlib `venv` module; this repo does not ship its own `.bat` or `.ps1`.

## Environment

Copy `.env.example` to `.env` when the writer stage is wired up. Phase 1 does not read it at import time. The client factory uses:

| Variable | Example | Meaning |
| --- | --- | --- |
| `LLM_BASE_URL` | `http://127.0.0.1:11434/v1` | OpenAI-compatible base URL (Ollama or vLLM) |
| `LLM_API_KEY` | `ollama` | Key. Ollama ignores the value but the client requires one |
| `LLM_MODEL` | `llama3.1` | Model name served by that endpoint |
| `KICAD_CLI` | full path to `kicad-cli` | Optional override |
| `NGSPICE_BIN` | full path to `ngspice` | Optional override |
| `NGSPICE_LIBRARY_PATH` | full path to `libngspice.so.0` or `ngspice.dll` | Read by PySpice at import. Set it before importing PySpice |

Call `testgen.tools.locate.prepare_ngspice_environment()` before `import PySpice` if you want the locator to fill `NGSPICE_LIBRARY_PATH`.

## PDF

WeasyPrint is not a dependency. It needs GTK, which is a poor install on Windows. PDF uses **fpdf2**, which is pure Python and installs with pip on both operating systems. The technician deliverable in this phase is the Excel workbook. `testgen.pdfdoc.write_text_pdf` is the small helper the tests exercise.

## Dependencies and Python 3.14

Declared in `pyproject.toml`: sexpdata, pandas, networkx, PySpice, pydantic, openpyxl, fastapi, openai, fpdf2, jsonschema. Dev extras add pytest and httpx.

PySpice 1.5 is a universal wheel (`py3-none-any`, `Requires-Python >=3.6`), so it does not need its own 3.14 wheel. It pulls in numpy, scipy, and matplotlib, which do publish 3.14 wheels. If pip tries to compile those from source, upgrade pip first (`python -m pip install -U pip`) so it can see the wheels.

PySpice 1.5's author tested the shared-library binding through ngspice 34. Ubuntu 26.04 ships ngspice 45, and the Windows helper DLL is older still. This phase only locates the binary and the library. Do not assume a full PySpice simulation runs on ngspice 45 until the solver stage checks it. `import PySpice` itself does not load the library.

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

CI does not install KiCad, so this repository does not prove the sheet opens in KiCad 10.0.9. Opening it on a machine that has KiCad 10 is the check.

### Regenerate

The committed schematic, netlist, and BOM are produced by one part list (`src/testgen/reference/board_spec.py`). From the venv:

```bash
python -m testgen.reference.generate_board
```

That command is the same on Windows and Ubuntu. It rewrites:

- `reference_board/reference_board.kicad_sch`
- `reference_board/reference_board.kicad_pro`
- `reference_board/reference_board.net`
- `reference_board/reference_board_bom.csv`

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

`schemas/solver_ir.schema.json` is the frozen intermediate representation. `src/testgen/ir/models.py` is the matching pydantic model (frozen, extra fields forbidden). `reference_board/expected_ir.json` is the answer key and is validated against both.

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

GitHub Actions (`.github/workflows/ci.yml`) runs that on Ubuntu and Windows for Python 3.11 and 3.14. The workflow does not install KiCad or ngspice. Tests that need a tool use a temporary directory.

`.gitattributes` stores text as LF, marks `.xlsx` as binary, and would store `.bat` / `.ps1` as CRLF if one is added later.

## What phase 1 does not do

- No live ngspice solve. The answer key is hand-written, with a derivation note on each node.
- No LLM call. Sheet text is a fixed template.
- No grounding pass over model prose, because there is no model prose yet.
- No PCB, no GUI beyond the workbook, and no PDF of the test sheet.
