"""Single source for the 24 V industrial control interface reference board.

Schematic, netlist, and BOM are all generated from PARTS. Pin numbers follow
the usual manufacturer pinouts (LM2596, AMS1117, LM358, PC817, IRF9540).

Coordinates are integer multiples of 1.27 mm. Y increases upward.
"""

from __future__ import annotations

from dataclasses import dataclass

FP_R0805 = "Resistor_SMD:R_0805_2012Metric"
FP_R2W = "Resistor_THT:R_Axial_DIN0617_L17.0mm_D6.0mm_P25.40mm_Horizontal"
FP_R1W = "Resistor_THT:R_Axial_DIN0411_L9.9mm_D3.6mm_P14.48mm_Horizontal"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_CP = "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm"
FP_CTANT = "Capacitor_Tantalum_SMD:CP_EIA-7343-31_Kemet-D"
FP_SMB = "Diode_SMD:D_SMB"
FP_SMA = "Diode_SMD:D_SMA"
FP_DO201 = "Diode_THT:D_DO-201AD_P15.24mm_Horizontal"
FP_DO35 = "Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal"
FP_L = "Inductor_SMD:L_Bourns_SRR1260"
FP_BUCK = "Package_TO_SOT_SMD:TO-263-5_TabPin3"
FP_LDO = "Package_TO_SOT_SMD:SOT-223-3_TabPin2"
FP_DIP8 = "Package_DIP:DIP-8_W7.62mm"
FP_DIP4 = "Package_DIP:DIP-4_W7.62mm"
FP_TO220 = "Package_TO_SOT_THT:TO-220-3_Vertical"
FP_FUSE = "Fuse:Fuseholder_Cylinder-5x20mm"
FP_PIN = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
FP_TP = "TestPoint:TestPoint_Pad_D1.5mm"

DS_LM2596 = "https://www.ti.com/lit/ds/symlink/lm2596.pdf"
DS_AMS = "https://www.advanced-monolithic.com/pdf/ds1117.pdf"
DS_LM358 = "https://www.ti.com/lit/ds/symlink/lm358.pdf"
DS_PC817 = "https://global.sharp/products/device/lineup/data/pdf/datasheet/PC817XxNSZ1B_e.pdf"
DS_IRF = "https://www.vishay.com/docs/91078/91078.pdf"


@dataclass(frozen=True)
class Part:
    ref: str
    symbol: str
    value: str
    x: int
    y: int
    angle: int
    unit: int
    footprint: str
    tolerance: str
    mpn: str
    description: str
    pins: tuple[tuple[str, str], ...]
    datasheet: str = "~"
    in_bom: bool = True


def _tp(ref: str, x: int, y: int, net: str) -> Part:
    return Part(
        ref=ref,
        symbol="TP",
        value="TestPoint",
        x=x,
        y=y,
        angle=0,
        unit=1,
        footprint=FP_TP,
        tolerance="n/a",
        mpn="n/a",
        description=f"Test point on {net}",
        pins=(("1", net),),
    )


# Placements are spaced so pin stubs (5 grid steps beyond the pin) do not meet.
# Test-point coordinates are overwritten: each TP is parked on an existing stub.
PARTS: tuple[Part, ...] = (
    # Stage 1 — input protection
    Part("J1", "J", "24V_IN", 16, 170, 0, 1, FP_PIN, "n/a", "61300211121",
         "2-pin 24 V input. Pin 1 positive, pin 2 ground.",
         (("1", "NET_24V_IN"), ("2", "GND")), "https://www.we-online.com/components/products/datasheet/61300211121.pdf"),
    Part("F1", "F", "2A", 36, 174, 0, 1, FP_FUSE, "n/a", "0218002.MXP",
         "Littelfuse 5x20 mm 2 A slow-blow fuse",
         (("1", "NET_24V_IN"), ("2", "NET_24V_FUSED"))),
    Part("D1", "D", "SMBJ24A", 52, 150, 270, 1, FP_SMB, "n/a", "SMBJ24A",
         "Littelfuse 24 V standoff TVS, cathode on the fused rail",
         (("1", "NET_24V_FUSED"), ("2", "GND"))),
    Part("D2", "D", "SS34", 70, 174, 180, 1, FP_SMA, "n/a", "SS34-E3/57T",
         "Vishay 40 V 3 A Schottky, series reverse-polarity diode",
         (("2", "NET_24V_FUSED"), ("1", "NET_24V_PROT"))),
    Part("C1", "CP", "100uF", 90, 150, 270, 1, FP_CP, "20%", "EEU-FR1H101",
         "Panasonic 100 uF 50 V bulk capacitor on the protected rail",
         (("1", "NET_24V_PROT"), ("2", "GND"))),
    Part("C2", "C", "100nF", 108, 150, 270, 1, FP_C0805, "10%", "CL21B104KBFNNNE",
         "100 nF 50 V X7R bypass on the protected rail",
         (("1", "NET_24V_PROT"), ("2", "GND"))),
    # Stage 2 — LM2596 buck
    Part("U1", "BUCK", "LM2596S-5.0", 140, 165, 0, 1, FP_BUCK, "n/a", "LM2596S-5.0/NOPB",
         "TI LM2596S-5.0 150 kHz buck, fixed 5 V",
         (("1", "NET_24V_PROT"), ("2", "NET_SW"), ("3", "GND"), ("4", "NET_5V_RAIL"), ("5", "GND")),
         DS_LM2596),
    Part("D3", "D", "1N5822", 168, 145, 270, 1, FP_DO201, "n/a", "1N5822G",
         "ON Semi 40 V 3 A Schottky catch diode, cathode on the switch node",
         (("1", "NET_SW"), ("2", "GND"))),
    Part("L1", "L", "33uH", 190, 174, 0, 1, FP_L, "20%", "SRR1260-330M",
         "Bourns 33 uH 3 A buck inductor",
         (("1", "NET_SW"), ("2", "NET_5V_RAIL"))),
    Part("C5", "CP", "220uF", 214, 150, 270, 1, FP_CP, "20%", "EEU-FR1E221",
         "Panasonic 220 uF 25 V low-ESR buck output capacitor",
         (("1", "NET_5V_RAIL"), ("2", "GND"))),
    Part("C6", "C", "100nF", 232, 150, 270, 1, FP_C0805, "10%", "CL21B104KBFNNNE",
         "100 nF bypass on the 5 V rail",
         (("1", "NET_5V_RAIL"), ("2", "GND"))),
    Part("R7", "R", "47", 250, 150, 270, 1, FP_R2W, "5%", "RSF200JB-73-47R",
         "47 ohm 2 W preload on the 5 V rail, about 100 mA",
         (("1", "NET_5V_RAIL"), ("2", "GND"))),
    # Stage 3 — 3.3 V LDO
    Part("U2", "LDO", "AMS1117-3.3", 200, 110, 0, 1, FP_LDO, "n/a", "AMS1117-3.3",
         "AMS1117-3.3 LDO. Tab is VOUT.",
         (("3", "NET_5V_RAIL"), ("1", "GND"), ("2", "NET_3V3_RAIL"), ("4", "NET_3V3_RAIL")),
         DS_AMS),
    Part("C7", "CP", "10uF", 176, 96, 270, 1, FP_CP, "20%", "EEU-FR1H100",
         "10 uF 50 V capacitor on the LDO input",
         (("1", "NET_5V_RAIL"), ("2", "GND"))),
    Part("C8", "CP", "22uF", 228, 96, 270, 1, FP_CTANT, "20%", "T491D226K016AT",
         "Kemet 22 uF 16 V tantalum on the LDO output, for stability",
         (("1", "NET_3V3_RAIL"), ("2", "GND"))),
    Part("R8", "R", "330", 248, 96, 270, 1, FP_R0805, "1%", "RC0805FR-07330RL",
         "330 ohm 1% load on the 3.3 V rail, about 10 mA",
         (("1", "NET_3V3_RAIL"), ("2", "GND"))),
    # Stage 4 — sensor divider and buffer
    Part("J3", "J", "SENSOR_IN", 16, 90, 0, 1, FP_PIN, "n/a", "61300211121",
         "2-pin 0 to 10 V sensor input. Pin 1 signal, pin 2 ground.",
         (("1", "NET_SENSOR_IN"), ("2", "GND"))),
    Part("R4", "R", "22k", 40, 94, 0, 1, FP_R0805, "1%", "RC0805FR-0722KL",
         "Divider top resistor, 22 kilohm 1%",
         (("1", "NET_SENSOR_IN"), ("2", "NET_DIV_MID"))),
    Part("R5", "R", "10k", 58, 74, 270, 1, FP_R0805, "1%", "RC0805FR-0710KL",
         "Divider bottom resistor, 10 kilohm 1%",
         (("1", "NET_DIV_MID"), ("2", "GND"))),
    Part("U3", "OA", "LM358", 90, 90, 0, 1, FP_DIP8, "n/a", "LM358N",
         "TI LM358N dual op-amp. Unit A buffers the divider. Unit B is tied as a grounded follower.",
         (("3", "NET_DIV_MID"), ("2", "NET_ADC_CH0"), ("1", "NET_ADC_CH0")),
         DS_LM358),
    Part("U3", "OA", "LM358", 90, 58, 0, 3, FP_DIP8, "n/a", "LM358N",
         "TI LM358N dual op-amp. Unit A buffers the divider. Unit B is tied as a grounded follower.",
         (("8", "NET_5V_RAIL"), ("4", "GND")),
         DS_LM358),
    Part("U3", "OA", "LM358", 124, 58, 0, 2, FP_DIP8, "n/a", "LM358N",
         "TI LM358N dual op-amp. Unit A buffers the divider. Unit B is tied as a grounded follower.",
         (("5", "GND"), ("6", "NET_U3B_OUT"), ("7", "NET_U3B_OUT")),
         DS_LM358),
    # Stage 5 — opto-isolated high-side output
    Part("J4", "J", "MCU_DO", 150, 70, 0, 1, FP_PIN, "n/a", "61300211121",
         "2-pin MCU logic input. Pin 1 is NET_MCU_DO1, pin 2 ground.",
         (("1", "NET_MCU_DO1"), ("2", "GND"))),
    Part("R6", "R", "220", 172, 74, 0, 1, FP_R0805, "1%", "RC0805FR-07220RL",
         "220 ohm 1% series resistor for the PC817 LED, about 9 mA at 3.3 V",
         (("1", "NET_MCU_DO1"), ("2", "NET_OPTO_A"))),
    Part("U4", "OPTO", "PC817", 200, 70, 0, 1, FP_DIP4, "n/a", "PC817X1NSZ1B",
         "Sharp PC817 optocoupler between the MCU pin and the MOSFET gate",
         (("1", "NET_OPTO_A"), ("2", "GND"), ("4", "NET_OPTO_C"), ("3", "GND")),
         DS_PC817),
    Part("R12", "R", "10k", 228, 74, 0, 1, FP_R0805, "1%", "RC0805FR-0710KL",
         "10 kilohm between the optocoupler collector and the MOSFET gate",
         (("1", "NET_OPTO_C"), ("2", "NET_Q1_GATE"))),
    Part("Q1", "PMOS", "IRF9540", 258, 78, 180, 1, FP_TO220, "n/a", "IRF9540PBF",
         "Vishay IRF9540 P-channel MOSFET, high-side switch",
         (("1", "NET_Q1_GATE"), ("2", "NET_OUT_24V"), ("3", "NET_24V_PROT")),
         DS_IRF),
    Part("R11", "R", "100k", 286, 100, 270, 1, FP_R0805, "1%", "RC0805FR-07100KL",
         "100 kilohm gate-source resistor, holds Q1 off",
         (("1", "NET_24V_PROT"), ("2", "NET_Q1_GATE"))),
    Part("D4", "Z", "12V", 286, 74, 270, 1, FP_DO35, "5%", "BZX55C12",
         "12 V zener from source to gate, clamps Vgs near -12 V",
         (("1", "NET_24V_PROT"), ("2", "NET_Q1_GATE"))),
    Part("R13", "R", "2.2k", 258, 48, 270, 1, FP_R1W, "5%", "FMP100JR-52-2K2",
         "2.2 kilohm 1 W load from the switched output to ground, about 10 mA",
         (("1", "NET_OUT_24V"), ("2", "GND"))),
    Part("J2", "J", "OUT_24V", 310, 60, 0, 1, FP_PIN, "n/a", "61300211121",
         "2-pin switched 24 V output. Pin 1 is NET_OUT_24V, pin 2 ground.",
         (("1", "NET_OUT_24V"), ("2", "GND"))),
    # Test points. Coordinates are placeholders; the generator parks each one
    # on a stub of the same net.
    _tp("TP1", 10, 210, "NET_24V_IN"),
    _tp("TP2", 12, 210, "NET_24V_PROT"),
    _tp("TP3", 14, 210, "NET_5V_RAIL"),
    _tp("TP4", 16, 210, "NET_3V3_RAIL"),
    _tp("TP5", 18, 210, "NET_SENSOR_IN"),
    _tp("TP6", 20, 210, "NET_DIV_MID"),
    _tp("TP7", 22, 210, "NET_ADC_CH0"),
    _tp("TP8", 24, 210, "NET_MCU_DO1"),
    _tp("TP9", 26, 210, "NET_OUT_24V"),
    _tp("TP10", 28, 210, "GND"),
    _tp("TP11", 30, 210, "NET_SW"),
    _tp("TP12", 32, 210, "NET_24V_FUSED"),
)

STAGE_NOTES: tuple[tuple[int, int, str], ...] = (
    (16, 200, "1  Input protection. J1 is 24 V. F1, TVS D1, then Schottky D2. NET_24V_PROT is 23.2 to 23.7 V."),
    (140, 200, "2  Primary buck. LM2596S-5.0. NET_5V_RAIL is 4.85 to 5.15 V. Ripple under 50 mVpp."),
    (176, 130, "3  Logic LDO. AMS1117-3.3. NET_3V3_RAIL is 3.20 to 3.40 V."),
    (16, 116, "4  Sensor conditioning. R4 22k over R5 10k, LM358 follower. 5 V in gives about 1.53 to 1.60 V at NET_ADC_CH0."),
    (150, 116, "5  Opto-isolated output. PC817 and IRF9540. Off is 0 V. On is about 23.4 V."),
    (16, 30, "TP10 is circuit ground. Clip the black meter lead here. Logic ground and field ground are tied on this board, so one meter reference works. The optocoupler still isolates the MCU pin from the MOSFET gate. TP11 is the buck switch node; do not measure it with a DC voltmeter."),
)

BOARD_TITLE = "24V Industrial Control Interface"
BOARD_REVISION = "A"
PROJECT_NAME = "reference_board"
ROOT_UUID_NAME = "reference-board-root-sheet"
