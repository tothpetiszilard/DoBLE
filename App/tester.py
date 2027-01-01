import argparse
import csv
import json
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from labels import decode_coding, find_label_file, load_labels


IDENTIFICATION = (0x1A, 0x9B)
GATEWAY_CODING = (0x1A, 0x9A)
GATEWAY_INSTALLATION = (0x1A, 0x9F)
HARDWARE_ID = (0x1A, 0x91)
READ_DTCS = (0x18, 0x02, 0xFF, 0x00)
CLEAR_DTCS = (0x14, 0xFF, 0x00)
SECURITY_ACCESS = 0x27
SECURITY_LEVELS = (
    ("03 - Adaptation / readout", 3),
    ("05 - Table 2 (state 0x14)", 5),
    ("01 - Programming", 1),
)
SECURITY_KEY_ADDEND = 13861  # 0x3625, table 1 (03/04)
SECURITY_KEY_ADDEND_TABLE2 = 53646  # 0xD18E, table 2 (05/06)
SECURITY_ALGORITHMS = ("Addition (seed + addend)", "SA2 (dashFbl)")
# Active SA2 array from tools/dashFbl.c (DashDiag_FblKey).
SA2_DEFAULT = bytes.fromhex(
    "814a256803814a0e87489cc5a38184a2a371e8824a0a87560a4b9c931a38d24749932849ac5d4a20"
    "680c9303f6459a4a0d9391f2fa3f8703f941784a078287b83f11978149824a058736e40b3c680c824a07"
    "87995013d46b0c81814a0893027a3d564a0182841268cd14814a0b9338e941a682875aa7855384099e70a"
    "082494c"
)
CSV_HEADER = ["timestamp_utc", "ecu_hex", "did", "field_1", "field_2", "field_3", "field_4", "payload_hex"]
APP_DIR = Path(__file__).resolve().parent
LABEL_DIRS = (APP_DIR.parent, APP_DIR.parent / "LBL", APP_DIR / "profiles")
UNKNOWN_REPLY_LOG = Path.home() / ".doble" / "unknown-replies.jsonl"
ECUS = {
    "01 - Engine": (0x01, (1, 7, 29, 62, 67, 74)),
    "07 - Instrument cluster": (0x07, (1, 3, 26)),
}
WORKSHOP_NAMES = {
    0x01: "Engine", 0x02: "Auto Trans", 0x03: "ABS Brakes", 0x04: "Steering Angle",
    0x06: "Seat Mem. Pass.", 0x08: "Auto HVAC", 0x09: "Central Elect.",
    0x0F: "Digital Radio", 0x10: "Park/Steer Assist", 0x11: "Engine II",
    0x13: "Auto Dist. Reg.", 0x14: "Susp. Elect.", 0x15: "Airbags",
    0x16: "Steering wheel", 0x17: "Instrument cluster", 0x18: "Aux. Heat",
    0x19: "CAN Gateway", 0x22: "AWD", 0x25: "Immobilizer", 0x26: "Auto Roof",
    0x36: "Seat Mem. Drvr", 0x37: "Navigation", 0x3C: "Lane Change",
    0x42: "Door Elect, Driver", 0x44: "Steering Assist", 0x46: "Central Conv.",
    0x47: "Sound System", 0x52: "Door Elect, Pass.", 0x53: "Parking Brake",
    0x55: "Headlight Range", 0x56: "Radio", 0x57: "TV Tuner",
    0x61: "Battery Regul.", 0x65: "Tire Pressure", 0x69: "Trailer",
    0x75: "Telematics", 0x76: "Park Assist", 0x77: "Telephone",
}
# Default TP2/workshop mappings observed in the A3 gateway capture.
DEFAULT_MODULES = (
    (0x01, 0x01), (0x15, 0x11), (0x02, 0x02), (0x03, 0x03), (0x19, 0x53),
    (0x13, 0x04), (0x09, 0x44), (0x05, 0x15), (0x06, 0x55), (0x0A, 0x22),
    (0x0B, 0x13), (0x0C, 0x14), (0x08, 0x4C), (0x1D, 0x10), (0x18, 0x32),
    (0x07, 0x17), (0x14, 0x25), (0x20, 0x09), (0x21, 0x46), (0x22, 0x42),
    (0x23, 0x52), (0x24, 0x62), (0x25, 0x72), (0x26, 0x36), (0x29, 0x65),
    (0x2A, 0x16), (0x2C, 0x08), (0x2D, 0x76), (0x2E, 0x7D), (0x30, 0x26),
    (0x43, 0x69), (0x35, 0x06), (0x3A, 0x3D), (0x34, 0x6D), (0x46, 0x63),
    (0x47, 0x73), (0x53, 0x47), (0x55, 0x75), (0x5B, 0x37), (0x57, 0x57),
    (0x4F, 0x0F), (0x52, 0x56), (0x5A, 0x77), (0x2F, 0x18), (0x40, 0x1C),
    (0x4B, 0x5D), (0x49, 0x6C), (0x41, 0x59), (0x28, 0x4F), (0x1F, 0x19),
    (0x1C, 0x3C), (0x1A, 0x5C), (0x54, 0x2E), (0x4E, 0x7F), (0x16, 0x20),
)
STATUSES = {
    1: "Invalid request",
    2: "Diagnostic stack busy",
    3: "CAN setup failed",
    4: "KWP setup or ECU communication failed",
    5: "ECU timed out",
    6: "Diagnostic stack initialization failed",
}


def positive_data(payload, service):
    if len(payload) >= 3 and payload[:2] == bytes((0x7F, service)):
        raise ValueError(f"ECU negative response: NRC 0x{payload[2]:02X}")
    if payload[:1] != bytes((service + 0x40,)):
        raise ValueError("Unexpected ECU reply")
    return payload[1:]


def reply_data(payload, service, parameter):
    data = positive_data(payload, service)
    if len(data) < 2 or data[0] != parameter:
        raise ValueError("Unexpected ECU reply")
    return data[1:]


def security_addend_for(level):
    return SECURITY_KEY_ADDEND_TABLE2 if level == 5 else SECURITY_KEY_ADDEND


def security_key(seed, addend=SECURITY_KEY_ADDEND):
    # VAG adaptation/readout level: 32-bit big-endian seed plus the login constant.
    if not 1 <= len(seed) <= 4:
        raise ValueError("Unexpected security seed length")
    return ((int.from_bytes(seed, "big") + addend) & 0xFFFFFFFF).to_bytes(4, "big")


def parse_sa2(value):
    if not isinstance(value, (bytes, bytearray)):
        try:
            value = bytes.fromhex(str(value).replace(" ", ""))
        except ValueError:
            raise ValueError("The SA2 program is not valid hexadecimal.") from None
    if not value:
        raise ValueError("The SA2 program is empty.")
    return bytes(value)


def sa2_key(seed, sa2):
    # Port of DashDiag_FblKey() from tools/dashFbl.c.
    if not 1 <= len(seed) <= 4:
        raise ValueError("Unexpected security seed length")
    sa2 = parse_sa2(sa2)
    value = int.from_bytes(seed, "big")
    carry = 0
    stack = []  # (count, return_position)
    pc = 0
    for _ in range(10000):
        if pc >= len(sa2):
            raise ValueError("The SA2 program ended before 0x4C (READY).")
        opcode = sa2[pc]
        if opcode == 0x81:  # RSL: rotate left through carry
            top = value >> 31
            value = ((value << 1) & 0xFFFFFFFF) | top
            carry = 1 if top else 0
            pc += 1
        elif opcode == 0x82:  # RSR: rotate right through carry
            bottom = value & 1
            value = (value >> 1) | (bottom << 31)
            carry = 1 if bottom else 0
            pc += 1
        elif opcode in (0x93, 0x84, 0x87):  # ADD / SUB / XOR: 32-bit BE operand
            if pc + 4 >= len(sa2):
                raise ValueError("Truncated SA2 operand.")
            operand = int.from_bytes(sa2[pc + 1:pc + 5], "big")
            if opcode == 0x93:
                carry = 1 if value + operand > 0xFFFFFFFF else 0
                value = (value + operand) & 0xFFFFFFFF
            elif opcode == 0x84:
                carry = 1 if value < operand else 0
                value = (value - operand) & 0xFFFFFFFF
            else:
                value ^= operand
                carry = 0
            pc += 5
        elif opcode == 0x68:  # LOOP
            if pc + 1 >= len(sa2):
                raise ValueError("Truncated SA2 loop count.")
            stack.append((sa2[pc + 1], pc + 2))
            pc += 2
        elif opcode == 0x49:  # NEXT
            if not stack:
                raise ValueError("SA2 NEXT without a matching LOOP.")
            count, return_position = stack[-1]
            if count <= 1:
                stack.pop()
                pc += 1
            else:
                stack[-1] = (count - 1, return_position)
                pc = return_position
        elif opcode == 0x4A:  # BCC
            if pc + 1 >= len(sa2):
                raise ValueError("Truncated SA2 branch offset.")
            pc = pc + 2 if carry else pc + 1 + sa2[pc + 1] + 1
        elif opcode == 0x6B:  # BRA
            if pc + 1 >= len(sa2):
                raise ValueError("Truncated SA2 branch offset.")
            pc = pc + 1 + sa2[pc + 1] + 1
        elif opcode == 0x4C:  # READY
            return value.to_bytes(4, "big")
        else:
            raise ValueError(f"Illegal SA2 opcode 0x{opcode:02X} at position {pc}.")
    raise ValueError("The SA2 program did not finish within 10000 steps.")


def module_choices(modules):
    return {
        f"{tp2:02X} - {WORKSHOP_NAMES.get(address, f'Address {address:02X}')}": tp2
        for tp2, address in sorted(modules)
    }


def installation_modules(data):
    # The first length includes itself; remaining fields are length-prefixed and end in FF.
    if not data or data[0] < 1 or (data[0] - 1) % 4 or data[0] >= len(data):
        raise ValueError("Invalid gateway installation-list length")
    end = data[0]
    offset = end
    while offset < len(data) and data[offset] != 0xFF:
        size = data[offset]
        if size < 1 or offset + size >= len(data):
            raise ValueError("Invalid gateway installation-list trailer")
        offset += size
    if offset != len(data) - 1 or data[offset] != 0xFF:
        raise ValueError("Invalid gateway installation-list terminator")
    modules = []
    for offset in range(1, end, 4):
        address, tp2, _bus, status = data[offset:offset + 4]
        if status & 1:
            modules.append((tp2, address))
    return modules


def ascii_id(data):
    return "".join(chr(byte) if 32 <= byte <= 126 else "." for byte in data.rstrip(b"\0 "))


def vw_software_id(data):
    if len(data) < 16:
        return None
    part = data[:12].strip()
    revision = data[12:16]
    if 0xB0 <= revision[0] <= 0xB9:
        # VAG modules can set the high bit on the first revision digit.
        revision = bytes((revision[0] & 0x7F,)) + revision[1:]
    if len(part) >= 9 and part.isalnum() and revision.isdigit():
        return part.decode("ascii").upper(), revision.decode("ascii")
    return None


def workshop_id(data):
    shop = int.from_bytes(data, "big")
    return f"WSC: {shop & 0x1FFFF:05d} {(shop >> 17) & 0x3FF:03d} {shop >> 27:05d}"


def gateway_coding(data, revision):
    # 1K0 907 530 P: workshop ID, revision, coding type, length including itself, coding, terminator.
    if len(data) != 22 or data[10:12] != b"\x10\x0a" or data[-1] != 0xFF:
        raise ValueError("Unexpected gateway long-coding record")
    if data[6:10] != revision.encode("ascii"):
        raise ValueError("Gateway coding revision does not match ECU ID")
    return workshop_id(data[:6]), data[12:-1].hex().upper()


@dataclass(frozen=True)
class CodingDetails:
    recognized: bool
    coding: str = ""
    workshop: str = ""


def vw_coding_details(data):
    if len(data) < 26:
        return CodingDetails(False)
    marker = data[16]
    if marker == 0 or marker == 0x10:
        if data[17:20] != b"\x00\x00\x00":
            return CodingDetails(False)
        workshop = "" if data[20:26] == b"\x00\x00\x00\x00\x00\x00" else workshop_id(data[20:26])[5:]
        return CodingDetails(True, "", workshop)
    if marker == 3 or 0x21 <= marker <= 0x2F:
        return CodingDetails(
            True, f"{int.from_bytes(data[17:20], 'big'):07d}", workshop_id(data[20:26])[5:],
        )
    return CodingDetails(False)


def vw_identity_details(data):
    software = vw_software_id(data)
    if software is None:
        return "Part number, coding and WSC format not recognized; see ASCII ID.", ""
    part, revision = software
    identity = f"SW: {part}  Rev: {revision}"
    details = vw_coding_details(data)
    if not details.recognized:
        return f"{identity}  (coding and WSC format not recognized)", ""
    if details.workshop:
        identity += f"  WSC: {details.workshop}"
    return identity, details.coding


@dataclass(frozen=True)
class SubmoduleIdentification:
    number: int
    part: str
    revision: str
    component: str
    coding: str
    workshop: str
    raw: bytes


def merge_identification_records(payloads):
    if not payloads:
        raise ValueError("Invalid ECU identification sequence")
    merged = []
    for index, record in enumerate(payloads):
        if index > 0 and record[:1] == b"\x5a" and record[1:2] != b"\x9b" and len(record) >= 2:
            combined = merged[-1] + record[1:]
            if len(combined) > 254:
                raise ValueError("Invalid ECU identification record length")
            merged[-1] = combined
            continue
        if len(record) < 18 or len(record) > 254:
            raise ValueError("Invalid ECU identification record length")
        reply_data(record, *IDENTIFICATION)
        merged.append(record)
    return merged


def submodule_identification(payload, number):
    data = reply_data(payload, *IDENTIFICATION)
    software = vw_software_id(data)
    if software is None or len(data) < 27:
        raise ValueError("Unrecognized submodule identification record")
    marker = data[16]
    details = vw_coding_details(data)
    if not details.recognized or marker == 0x10:
        raise ValueError("Unrecognized submodule identification record")
    return SubmoduleIdentification(
        number, *software, ascii_id(data[26:]), details.coding, details.workshop, payload,
    )


def hardware_part_number(data):
    # Each length includes its own byte. The cluster adds fields before the terminator.
    if not data or data[-1] != 0xFF:
        raise ValueError("Unexpected hardware identification length")
    offset = 0
    while offset < len(data) - 1:
        size = data[offset]
        if size < 1 or offset + size > len(data) - 1:
            raise ValueError("Unexpected hardware identification length")
        offset += size
    part = data[1:data[0]].rstrip(b"\0 ")
    if not part or not all(32 <= byte <= 126 for byte in part):
        raise ValueError("Unrecognized hardware part number")
    return part.decode("ascii")


def dtc_records(data):
    if not data:
        raise ValueError("Unexpected or incomplete DTC list")

    if len(data) == 1 + 3 * data[0]:
        records = [(int.from_bytes(data[i:i + 2], "big"), data[i + 2])
                   for i in range(1, len(data), 3)]
    elif len(data) % 3 == 0:
        # Older ISO 14230-3 replies can omit the count byte.
        records = [(int.from_bytes(data[i:i + 2], "big"), data[i + 2])
                   for i in range(0, len(data), 3)]
    else:
        raise ValueError("Unexpected or incomplete DTC list")

    return [(code, status) for code, status in records
            if not (code == 0xFFFF and status == 0x88)]


def vag_dtc_code(code):
    return f"{code:05d}"


def vag_p_code(code):
    if not 16384 <= code <= 20479:
        return ""
    block, number = divmod(code - 16384, 1024)
    if block < 4 and number <= 999:
        return f"P{block}{number:03d}"
    return ""


def dtc_status_details(status):
    names = (
        ("Test failed", 0x01),
        ("Failed this cycle", 0x02),
        ("Pending", 0x04),
        ("Confirmed", 0x08),
        ("Not completed since clear", 0x10),
        ("Failed since clear", 0x20),
        ("Not completed this cycle", 0x40),
        ("Warning indicator requested", 0x80),
    )
    flags = [name for name, bit in names if status & bit]
    fault_type = status & 0x7F
    intermittent = bool(status & 0x80)

    if flags:
        text = ", ".join(flags)
        if fault_type:
            text += f"; KWP fault type {fault_type:02d}"
    else:
        text = f"KWP fault type {fault_type:02d}"
    if intermittent:
        text += "; intermittent"
    return text


NUMERIC_FORMATS = {
    1: (lambda a, b: int(a * b / 5), 0, "rpm"),
    2: (lambda a, b: a * b * 0.002, 1, "%"),
    3: (lambda a, b: a * b * 0.002, 1, "deg"),
    4: (lambda a, b: int(abs(b - 127) * a / 100), 0, ""),
    5: (lambda a, b: int(a * (b - 100) / 10), 0, "\N{DEGREE SIGN}C"),
    6: (lambda a, b: a * b * 0.001, 2, "V"),
    7: (lambda a, b: int(a * b / 100), 0, "km/h"),
    8: (lambda a, b: a * b * 0.1, 1, ""),
    9: (lambda a, b: (b - 127) * 0.02 * a, 1, "deg"),
    11: (lambda a, b: 1 + a * (b - 128) * 0.0001, 1, ""),
    12: (lambda a, b: a * b * 0.001, 2, "ohm"),
    13: (lambda a, b: (b - 127) * 0.001 * a, 1, "mm"),
    14: (lambda a, b: a * b * 0.005, 1, "bar"),
    15: (lambda a, b: a * b * 0.01, 2, "ms"),
    18: (lambda a, b: int(a * b / 25), 0, "mbar"),
    19: (lambda a, b: a * b * 0.01, 2, "l"),
    20: (lambda a, b: a * (b - 128) / 128, 2, "%"),
    21: (lambda a, b: a * b * 0.001, 2, "V"),
    22: (lambda a, b: a * b * 0.001, 2, "ms"),
    23: (lambda a, b: b / 256 * a, 1, "%"),
    24: (lambda a, b: a * b * 0.001, 2, "A"),
    25: (lambda a, b: a / 182 + 1.421 * b, 2, "g/s"),
    26: (lambda a, b: b - a, 0, "\N{DEGREE SIGN}C"),
    27: (lambda a, b: abs(b - 128) * 0.01 * a, 1, ""),
    28: (lambda a, b: b - a, 0, ""),
    30: (lambda a, b: b / 12 * a, 1, "deg k/w"),
    31: (lambda a, b: b / 2560 * a, 1, "\N{DEGREE SIGN}C"),
    33: (lambda a, b: 100 * b if a == 0 else int(100 * b / a), 0, "%"),
    34: (lambda a, b: (b - 128) * 0.01 * a, 1, "kW"),
    35: (lambda a, b: a * b * 0.01, 1, "l/h"),
    36: (lambda a, b: (a * 256 + b) * 10, 0, "km"),
    38: (lambda a, b: (b - 128) * 0.001 * a, 1, "deg k/w"),
    39: (lambda a, b: b / 256 * a, 1, "mg/h"),
    43: (lambda a, b: b * 0.1 + 25.5 * a, 2, "V"),
    45: (lambda a, b: a * b / 1000, 3, ""),
    46: (lambda a, b: (a * b - 3200) * 0.0027, 1, "deg k/w"),
    47: (lambda a, b: (b - 128) * a, 0, "ms"),
    48: (lambda a, b: a * 256 + b, 0, ""),
    49: (lambda a, b: b / 4 * a * 0.1, 1, "mg/h"),
    50: (lambda a, b: (b - 128) / (0.01 * a) if a else (b - 128) / 0.01, 1, "mbar"),
    51: (lambda a, b: (b - 128) / 255 * a, 1, "mg/h"),
    52: (lambda a, b: int(a * b / 50 - a), 0, "Nm"),
    53: (lambda a, b: (b - 128) * 1.4222 + a * 0.006, 1, "g/s"),
    54: (lambda a, b: a * 256 + b, 0, "count"),
    55: (lambda a, b: a * b / 200, 1, "s"),
    56: (lambda a, b: a * 256 + b, 0, "WSC"),
    59: (lambda a, b: (a * 256 + b) / 32768, 2, ""),
    60: (lambda a, b: (a * 256 + b) * 0.01, 1, "sec"),
    61: (lambda a, b: (b - 128) / a if a else b - 128, 2, ""),
    62: (lambda a, b: a * b * 0.256, 1, "S"),
    64: (lambda a, b: a + b, 0, "ohm"),
    65: (lambda a, b: 0.01 * a * (b - 127), 2, "mm"),
    66: (lambda a, b: a * b / 511.12, 2, "V"),
    67: (lambda a, b: 640 * a + 2.5 * b, 1, "deg"),
    68: (lambda a, b: (256 * a + b) / 7.365, 2, "deg/s"),
    69: (lambda a, b: (256 * a + b) * 0.3254, 2, "bar"),
    70: (lambda a, b: (256 * a + b) * 0.192, 2, "m/s^2"),
}
STATE_VALUES = {
    0x00: "-",
    0x02: "ADP OK",
    0x05: "Idle",
    0x06: "Partial thr",
    0x07: "WOT",
    0x08: "Enrichment",
    0x09: "Deceleration",
    0x0E: "A/C low",
    0x10: "Compr. OFF",
    0xD6: "Htg. S1 0xD6",
    0xD7: "Htg. S1 0xD7",
    0xD9: "Htg. S2 0xD9",
    0xEB: "Test OFF",
}


def decode_field(kind, a, b):
    if kind == 10:
        return "COLD" if b == 0 else "WARM"
    if kind == 16:
        return "".join("1" if b & mask else "0" if a & mask else "X"
                       for mask in (128, 64, 32, 16, 8, 4, 2, 1))
    if kind == 17:
        return bytes((a, b)).decode("latin-1")
    if kind == 37:
        return STATE_VALUES.get(b, f"0x{b:02x}")
    if kind == 44:
        return f"{a}:{b:02d}"
    if kind == 63:
        return bytes((a, b)).decode("latin-1") + "?"
    if kind in NUMERIC_FORMATS:
        formula, precision, unit = NUMERIC_FORMATS[kind]
        value = f"{formula(a, b):.{precision}f}"
        return f"{value} {unit}" if unit else value
    return f"Hex {kind:02X} {a:02X} {b:02X}"


def block_fields(data):
    data = data[:12]
    fields = [
        decode_field(kind, a, b)
        for kind, a, b in zip(data[::3], data[1::3], data[2::3])
    ]
    return tuple(fields + [""] * (4 - len(fields)))


class ProcessBridge:
    def __init__(self, command):
        self.events = queue.SimpleQueue()
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            self.events.put(line.rstrip())
        self.process.stdout.close()
        self.events.put(f"CLOSED BLE helper exited ({self.process.wait()}).")

    def send(self, ecu, *request):
        self.process.stdin.write(bytes((ecu, *request)).hex(" ") + "\n")
        self.process.stdin.flush()

    def select_device(self, index):
        self.process.stdin.write(f"SELECT {index}\n")
        self.process.stdin.flush()

    def close(self):
        try:
            self.process.terminate()
        except ProcessLookupError:
            pass
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass


class MacBridge(ProcessBridge):
    def __init__(self):
        super().__init__([str(APP_DIR / "build" / "doble-ble-bridge")])


class LinuxBridge(ProcessBridge):
    def __init__(self):
        super().__init__([sys.executable, str(APP_DIR / "linux" / "ble_bridge.py")])


class DemoBridge:
    def __init__(self):
        self.events = queue.SimpleQueue()
        self.events.put("READY")
        self.tick = 0
        self.cleared = set()

    def send(self, ecu, *request):
        self.tick += 1
        if request == READ_DTCS:
            response = "58 00" if ecu in self.cleared else "58 01 04 25 20"
        elif request == CLEAR_DTCS:
            self.cleared.add(ecu)
            response = "54 FF 00"
        elif ecu == 0x1F and request == HARDWARE_ID:
            response = "5A910E7F00501A1E5003F007FD05DD03FF"
        elif request == HARDWARE_ID:
            response = "5A 91 08 44 45 4D 4F 2D 48 57 FF"
        elif ecu == 0x1F and request == IDENTIFICATION:
            response = "5A9B314B3039303735333050202030313932100000000181C8F630394A3533335F5F476174657761792020207F005020"
        elif ecu == 0x1F and request == GATEWAY_CODING:
            response = "5A9A0181C8F6303930313932100AE9827F46500602F102FF"
        elif ecu == 0x1F and request == GATEWAY_INSTALLATION:
            response = "5A9F11010100110303000517070601191F1A05FF"
        elif request[0] == SECURITY_ACCESS:
            if request[1] % 2:
                response = f"67 {request[1]:02X} 12 34 56 78"
            else:
                response = f"67 {request[1]:02X}"
        else:
            service, parameter = request
            if request == IDENTIFICATION:
                data = f"DEMO ECU {ecu:02X}".encode("ascii")
            else:
                data = bytes((1, 50, 80 + self.tick % 8, 5, 10, 185, 7, 20, 200, 19, 50, 90))
            response = (bytes((service + 0x40, parameter)) + data).hex()
        self.events.put("OK " + response)

    def close(self):
        pass


class Tester:
    def __init__(self, root, demo):
        self.root, self.demo = root, demo
        self.bridge = None
        self.ready = self.polling = False
        self.verifying_clear = False
        self.pending = None
        self.poll_timer = None
        self.log_file = None
        self.log_status = tk.StringVar()
        self.capture_status = tk.StringVar()
        self.captured_replies = set()
        self.last_ecu = None
        self.payloads = {}
        self.labels = {}
        self.coding_labels = []
        self.security_labels = []
        self.manual_profiles = {}
        self.cursor = 0
        self.status = tk.StringVar(value="Disconnected")
        self.identity = tk.StringVar(value="Not read")
        self.id_details = tk.StringVar()
        self.software_id = tk.StringVar()
        self.revision_id = tk.StringVar()
        self.workshop = tk.StringVar()
        self.id_note = tk.StringVar()
        self.coding = self.coding_ecu = ""
        self.gateway_revision = None
        self.gateway_coding_error = ""
        self.hardware_id = tk.StringVar()
        self.security_level = tk.StringVar(value=SECURITY_LEVELS[0][0])
        self.security_algorithm = tk.StringVar(value=SECURITY_ALGORITHMS[0])
        self.security_sa2 = tk.StringVar(value=SA2_DEFAULT.hex(" ").upper())
        self.security_seed = tk.StringVar()
        self.security_key = tk.StringVar()
        self.ecu = tk.StringVar(value="07 - Instrument cluster")
        self.ecu_choices = module_choices(DEFAULT_MODULES)
        self.gateway_list_loaded = False
        root.title("DoBLE Diagnostic Tester" + (" - DEMO" if demo else ""))
        root.minsize(820, 500)
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        top = ttk.Frame(frame)
        top.pack(fill="x")
        self.connect_button = ttk.Button(top, text="Connect", command=self.toggle_connection)
        self.connect_button.pack(side="left")
        ttk.Label(top, text="ECU (preset or hex address):").pack(side="left", padx=(12, 4))
        self.ecu_box = ttk.Combobox(top, textvariable=self.ecu, values=list(self.ecu_choices), width=23)
        self.ecu_box.pack(side="left")
        self.ecu_box.bind("<<ComboboxSelected>>", self.reset_blocks)
        self.ecu_box.bind("<Return>", self.reset_blocks)
        self.id_button = ttk.Button(top, text="Read ECU ID", command=self.read_id)
        self.id_button.pack(side="left", padx=8)
        identity = ttk.LabelFrame(frame, text="ECU information", padding=8)
        identity.pack(fill="x", pady=(10, 0))
        for column in (1, 3, 5):
            identity.columnconfigure(column, weight=1)
        for column, (title, variable) in enumerate((
            ("Software", self.software_id), ("Revision", self.revision_id), ("WSC", self.workshop),
        )):
            ttk.Label(identity, text=title + ":").grid(row=0, column=column * 2, sticky="w", padx=(0, 4))
            ttk.Label(identity, textvariable=variable).grid(row=0, column=column * 2 + 1, sticky="w", padx=(0, 12))
        ttk.Label(identity, text="ASCII ID:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(identity, textvariable=self.identity, state="readonly").grid(
            row=1, column=1, columnspan=5, sticky="ew", pady=(6, 0))
        self.hw_button = ttk.Button(identity, text="Read HW part number", command=self.read_hardware_id)
        self.hw_button.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(identity, textvariable=self.hardware_id).grid(row=2, column=2, columnspan=4, sticky="w")
        ttk.Label(identity, textvariable=self.id_note).grid(row=3, column=0, columnspan=6, sticky="w")

        self.tabs = ttk.Notebook(frame)
        self.tabs.pack(fill="both", expand=True, pady=(8, 0))
        measurements = ttk.Frame(self.tabs, padding=8)
        errors = ttk.Frame(self.tabs, padding=8)
        coding = ttk.Frame(self.tabs, padding=8)
        submodules = ttk.Frame(self.tabs, padding=8)
        security = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(measurements, text="Measurement blocks")
        self.tabs.add(errors, text="Error codes")
        self.tabs.add(coding, text="Coding")
        self.tabs.add(submodules, text="Submodules")
        self.tabs.add(security, text="Security access")

        security_bar = ttk.Frame(security)
        security_bar.pack(fill="x")
        ttk.Label(security_bar, text="Security level:").pack(side="left")
        self.security_box = ttk.Combobox(
            security_bar, textvariable=self.security_level, state="readonly", width=26,
            values=[name for name, _ in SECURITY_LEVELS],
        )
        self.security_box.pack(side="left", padx=(6, 0))
        self.security_box.bind("<<ComboboxSelected>>", self.security_level_changed)
        self.unlock_button = ttk.Button(security_bar, text="Unlock (27 03/04)", command=self.unlock)
        self.unlock_button.pack(side="left", padx=8)
        security_grid = ttk.Frame(security, padding=(0, 10, 0, 0))
        security_grid.pack(fill="x")
        for row, (title, variable) in enumerate((
            ("Seed (hex):", self.security_seed), ("Key (hex):", self.security_key),
        )):
            ttk.Label(security_grid, text=title).grid(row=row, column=0, sticky="w", padx=(0, 6))
            ttk.Entry(security_grid, textvariable=variable, state="readonly", width=40).grid(
                row=row, column=1, sticky="w")
        ttk.Label(security_grid, text="Key algorithm:").grid(row=2, column=0, sticky="w", padx=(0, 6))
        self.security_algorithm_box = ttk.Combobox(
            security_grid, textvariable=self.security_algorithm, state="readonly", width=40,
            values=list(SECURITY_ALGORITHMS),
        )
        self.security_algorithm_box.grid(row=2, column=1, sticky="w")
        self.security_algorithm_box.bind("<<ComboboxSelected>>", self.security_algorithm_changed)
        ttk.Label(security_grid, text="Addend (decimal):").grid(row=3, column=0, sticky="w", padx=(0, 6))
        self.security_addend = tk.StringVar(value=str(SECURITY_KEY_ADDEND))
        self.security_addend_entry = ttk.Entry(security_grid, textvariable=self.security_addend, width=40)
        self.security_addend_entry.grid(row=3, column=1, sticky="w")
        self.security_addend_entry.bind("<Return>", lambda _event: self.apply_security_addend())
        ttk.Label(security_grid, text="SA2 (hex):").grid(row=4, column=0, sticky="w", padx=(0, 6))
        self.security_sa2_entry = ttk.Entry(security_grid, textvariable=self.security_sa2, width=40)
        self.security_sa2_entry.grid(row=4, column=1, sticky="w")
        self.update_security_buttons()
        self.security_constants = tk.StringVar()
        ttk.Label(security, textvariable=self.security_constants, wraplength=680, justify="left").pack(
            anchor="w", pady=(10, 0))
        security_grid.columnconfigure(1, weight=1)
        self.security_auto_key = False
        self.security_status = tk.StringVar(value="Security access not requested.")
        ttk.Label(security, textvariable=self.security_status, wraplength=680).pack(
            anchor="w", pady=(10, 0))
        self.security_algorithm_changed()
        ttk.Label(security, wraplength=680, justify="left", text=(
            "VW KWP2000 SecurityAccess (0x27). Unlock requests the seed and immediately "
            "sends the computed key (seed + addend, or the SA2 algorithm "
            "calculated with the entered SA2 hex-string), so the seed cannot time "
            "out waiting for a second button press. An all-zero seed means the level is "
            "already unlocked and no key is sent."
        )).pack(anchor="w", pady=(10, 0))

        self.submodule_status = tk.StringVar(value="Submodules not read.")
        ttk.Label(submodules, textvariable=self.submodule_status).pack(anchor="w", pady=(0, 6))
        submodule_table = ttk.Frame(submodules)
        submodule_table.pack(fill="both", expand=True)
        self.submodule_list = ttk.Treeview(
            submodule_table, columns=("part", "revision", "component", "coding", "wsc"),
            show="tree headings", height=5,
        )
        self.submodule_list.heading("#0", text="Submodule")
        self.submodule_list.column("#0", width=85, stretch=False)
        for column, title, width in (
            ("part", "Software", 120), ("revision", "Revision", 70),
            ("component", "Component", 190), ("coding", "Short coding", 95),
            ("wsc", "WSC / Importer / Equipment", 180),
        ):
            self.submodule_list.heading(column, text=title)
            self.submodule_list.column(column, width=width, minwidth=60)
        submodule_scroll = ttk.Scrollbar(submodule_table, orient="horizontal", command=self.submodule_list.xview)
        submodule_vertical = ttk.Scrollbar(submodule_table, orient="vertical", command=self.submodule_list.yview)
        self.submodule_list.configure(xscrollcommand=submodule_scroll.set, yscrollcommand=submodule_vertical.set)
        submodule_scroll.pack(side="bottom", fill="x")
        submodule_vertical.pack(side="right", fill="y")
        self.submodule_list.pack(fill="both", expand=True)
        self.submodule_raw = tk.StringVar()
        ttk.Label(submodules, text="Selected record (hex):").pack(anchor="w", pady=(6, 0))
        ttk.Entry(submodules, textvariable=self.submodule_raw, state="readonly").pack(fill="x")
        self.submodule_records = {}
        self.submodule_list.bind("<<TreeviewSelect>>", self.select_submodule)

        diagnostics = ttk.Frame(errors)
        diagnostics.pack(fill="x")
        self.dtc_button = ttk.Button(diagnostics, text="Read DTCs", command=lambda: self.send(*READ_DTCS))
        self.dtc_button.pack(side="left")
        self.clear_button = ttk.Button(diagnostics, text="Clear DTCs...", command=self.clear_dtcs)
        self.clear_button.pack(side="left", padx=6)
        self.dtc_status = tk.StringVar(value="DTCs not read.")
        ttk.Label(errors, textvariable=self.dtc_status).pack(anchor="w", pady=(8, 4))
        dtc_table = ttk.Frame(errors)
        dtc_table.pack(fill="both", expand=True)
        self.dtc_list = ttk.Treeview(
            dtc_table,
            columns=("code", "vag", "pcode", "status", "raw_status"),
            show="headings",
        )
        self.dtc_list.heading("code", text="Code")
        self.dtc_list.heading("vag", text="VAG")
        self.dtc_list.heading("pcode", text="P-code")
        self.dtc_list.heading("status", text="Status")
        self.dtc_list.heading("raw_status", text="Status byte")
        self.dtc_list.column("code", width=100)
        self.dtc_list.column("vag", width=90)
        self.dtc_list.column("pcode", width=90)
        self.dtc_list.column("status", width=300)
        self.dtc_list.column("raw_status", width=90)
        dtc_scroll = ttk.Scrollbar(dtc_table, orient="vertical", command=self.dtc_list.yview)
        self.dtc_list.configure(yscrollcommand=dtc_scroll.set)
        dtc_scroll.pack(side="right", fill="y")
        self.dtc_list.pack(side="left", fill="both", expand=True)
        self.dtc_detail = tk.StringVar(value="")
        ttk.Label(errors, textvariable=self.dtc_detail, wraplength=760, justify="left").pack(
            anchor="w", pady=(6, 0)
        )
        self.dtc_list.bind("<<TreeviewSelect>>", self.select_dtc)

        self.coding_title = tk.StringVar()
        ttk.Label(coding, textvariable=self.coding_title).pack(anchor="w", pady=(0, 6))
        self.coding_report = ScrolledText(coding, width=76, height=10, padx=8, pady=8, wrap="word")
        self.coding_report.pack(fill="both", expand=True)

        label_bar = ttk.Frame(measurements)
        label_bar.pack(fill="x", pady=(8, 0))
        self.label_button = ttk.Button(label_bar, text="Load LBL...", command=self.choose_label)
        self.label_button.pack(side="left")
        self.label_status = tk.StringVar(value="No measurement labels loaded")
        ttk.Label(label_bar, textvariable=self.label_status).pack(side="left", padx=8)
        ttk.Label(measurements, text="Select measurement blocks (Ctrl/Cmd-click for multiple)").pack(anchor="w", pady=(10, 0))
        workspace = ttk.Panedwindow(measurements, orient="horizontal")
        workspace.pack(fill="both", expand=True)
        table = ttk.Frame(workspace)
        workspace.add(table, weight=1)
        self.blocks = ttk.Treeview(table, columns=("label", "status"), height=8)
        self.blocks.heading("#0", text="Block")
        self.blocks.column("#0", width=62, minwidth=56, stretch=False)
        self.blocks.heading("label", text="Group")
        self.blocks.column("label", width=160, minwidth=90)
        self.blocks.heading("status", text="Result")
        self.blocks.column("status", width=85, minwidth=65)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.blocks.yview)
        self.blocks.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.blocks.pack(side="left", fill="both", expand=True)
        self.blocks.bind("<<TreeviewSelect>>", self.show_selection)

        live = ttk.Frame(workspace)
        workspace.add(live, weight=4)
        readings = tk.Canvas(live, highlightthickness=0, width=520, height=235,
                             background=root.cget("background"))
        live_scroll = ttk.Scrollbar(live, orient="vertical", command=readings.yview)
        readings.configure(yscrollcommand=live_scroll.set)
        live_scroll.pack(side="right", fill="y")
        readings.pack(side="left", fill="both", expand=True)
        self.live_rows = ttk.Frame(readings)
        window = readings.create_window(0, 0, window=self.live_rows, anchor="nw")
        self.live_cards = {}
        self.live_width = 520

        def resize_readings(_event=None):
            self.live_width = readings.winfo_width()
            readings.itemconfigure(window, width=self.live_width)
            readings.configure(scrollregion=readings.bbox(window))
            for _, captions in self.live_cards.values():
                for caption in captions:
                    caption.configure(wraplength=max(70, (self.live_width - 64) // 4))

        readings.bind("<Configure>", resize_readings)
        self.live_rows.bind("<Configure>", resize_readings)
        bottom = ttk.Frame(measurements)
        bottom.pack(fill="x", pady=6)
        self.block_input = ttk.Entry(bottom, width=6)
        self.block_input.pack(side="left")
        ttk.Button(bottom, text="Add block (0-255)", command=self.add_block).pack(side="left", padx=4)
        self.poll_button = ttk.Button(bottom, text="Start live polling", command=self.toggle_polling)
        self.poll_button.pack(side="right")
        self.log_button = ttk.Button(bottom, text="Start CSV logging...", command=self.toggle_logging)
        self.log_button.pack(side="left", padx=8)
        ttk.Label(measurements, textvariable=self.log_status, wraplength=680).pack(anchor="w")
        ttk.Label(frame, textvariable=self.status, wraplength=680).pack(anchor="w")
        ttk.Label(frame, textvariable=self.capture_status, wraplength=680).pack(anchor="w")
        self.reset_blocks()
        self.ecu.trace_add("write", self.ecu_changed)
        self.update_controls()
        root.protocol("WM_DELETE_WINDOW", self.exit)
        root.after(40, self.read_events)

    def reset_blocks(self, _event=None):
        self.reset_identity()
        self.last_ecu = None
        self.payloads.clear()
        self.blocks.delete(*self.blocks.get_children())
        self.select_profile()
        self.populate_blocks()

    def ecu_changed(self, *_args):
        if self.ecu.get().strip() != self.label_ecu:
            self.reset_identity()

    def reset_identity(self):
        self.gateway_revision = None
        self.gateway_coding_error = ""
        self.identity.set("Not read")
        self.id_details.set("")
        self.software_id.set("")
        self.revision_id.set("")
        self.workshop.set("")
        self.id_note.set("")
        self.hardware_id.set("")
        self.reset_security()
        self.show_submodules([], "Submodules not read.")
        self.set_coding("")
        self.clear_dtc_results()

    def show_submodules(self, records, message=None):
        self.submodule_list.delete(*self.submodule_list.get_children())
        self.submodule_records.clear()
        self.submodule_raw.set("")
        for record in records:
            row = self.submodule_list.insert("", "end", text=str(record.number), values=(
                record.part, record.revision, record.component, record.coding, record.workshop,
            ))
            self.submodule_records[row] = record
        self.submodule_status.set(message or f"{len(records)} submodule(s) reported.")

    def select_submodule(self, _event=None):
        selected = self.submodule_list.selection()
        record = self.submodule_records.get(selected[0]) if selected else None
        self.submodule_raw.set(record.raw.hex(" ").upper() if record else "")

    def capture_unknown_reply(self, request, kind, value, reason):
        if self.demo:
            return
        key = (self.last_ecu, request, kind, value, reason)
        if key in self.captured_replies:
            self.capture_status.set(f"Unknown reply already saved: {UNKNOWN_REPLY_LOG}")
            return
        record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "ecu_hex": f"{self.last_ecu:02X}" if self.last_ecu is not None else None,
            "ecu_selection": self.ecu.get(),
            "request_hex": bytes(request).hex(" ").upper(),
            "response_kind": kind,
            "response": value,
            "reason": reason,
        }
        try:
            UNKNOWN_REPLY_LOG.parent.mkdir(parents=True, exist_ok=True)
            with UNKNOWN_REPLY_LOG.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record) + "\n")
        except OSError as error:
            self.capture_status.set(f"Could not save unknown reply to {UNKNOWN_REPLY_LOG}: {error}")
        else:
            self.captured_replies.add(key)
            self.capture_status.set(f"Unknown reply saved: {UNKNOWN_REPLY_LOG}")

    def set_coding(self, coding):
        self.coding = coding
        self.coding_ecu = self.ecu.get().strip() if coding else ""
        self.show_coding()

    def show_coding(self):
        if not self.coding or not self.coding_ecu == self.ecu.get().strip() == self.label_ecu:
            self.coding_title.set("Coding not available")
            text = "Read ECU ID for the selected ECU to view its coding."
        elif self.gateway_revision:
            self.coding_title.set(f"Long coding: {self.coding}")
            rows = [f"Byte {index}:  {byte:02X}    {byte:08b}"
                    for index, byte in enumerate(bytes.fromhex(self.coding))]
            text = f"Long coding: {self.coding}\n\nHex and binary (bits 7 to 0)\n" + "\n".join(rows)
        elif self.coding_labels:
            self.coding_title.set(f"Short coding: {self.coding}")
            decoded = decode_coding(self.coding, self.coding_labels)
            summary = "\n".join(decoded) or "No supported short-coding masks found in this LBL."
            text = f"{self.label_path.name}\n\n{summary}\n\nLBL reference:\n" + "\n".join(self.coding_labels)
        else:
            self.coding_title.set(f"Short coding: {self.coding}")
            text = "No short-coding definitions loaded. Use Load LBL... with the matching ECU label file."
        self.coding_report.configure(state="normal")
        self.coding_report.delete("1.0", "end")
        self.coding_report.insert("1.0", text)
        self.coding_report.configure(state="disabled")

    def select_profile(self, part=None):
        self.label_ecu = self.ecu.get().strip()
        self.label_part = part
        key = (self.label_ecu, part)
        if part is not None:
            unassigned = self.manual_profiles.pop((self.label_ecu, None), None)
            if unassigned is not None:
                self.manual_profiles[key] = unassigned
        profile = self.manual_profiles.get(key)
        if profile is not None:
            self.apply_profile(*profile, manual=True)
            return

        self.apply_profile(None, {}, [])
        if part is not None:
            try:
                path = find_label_file(part, LABEL_DIRS)
            except OSError as error:
                self.label_status.set(f"LBL lookup failed: {error}")
                return
            if path is None:
                self.label_status.set(f"No matching LBL for {part}. Use Load LBL...")
            else:
                self.load_profile(path, manual=False)

    def apply_profile(self, path, labels, coding, security=None, *, manual=False):
        self.label_path, self.labels, self.coding_labels = path, labels, coding
        self.security_labels = security or []
        if path is None:
            self.label_status.set("Read ECU ID to match an LBL")
        else:
            self.label_status.set(f"{'Manual' if manual else 'Matched'}: {path.name}")
        self.show_coding()
        self.show_security_constants()

    def populate_blocks(self, *, clear_results=False):
        selected = self.blocks.selection()
        rows = {
            iid: () if clear_results else self.blocks.item(iid, "values")[1:]
            for iid in self.blocks.get_children()
        }
        self.blocks.delete(*self.blocks.get_children())
        defaults = ECUS.get(self.ecu.get(), (None, (1,)))[1]
        for number in sorted(set(defaults) | self.labels.keys() | {int(iid) for iid in rows}):
            iid = self.insert_block(number)
            self.set_block_values(iid, *rows.get(iid, ()))
        self.blocks.selection_set(selected or (str(defaults[0]),))
        self.rebuild_live_rows(self.blocks.selection())

    def show_selection(self, _event=None):
        selected = self.blocks.selection()
        if selected != tuple(self.live_cards):
            self.rebuild_live_rows(selected)

    def rebuild_live_rows(self, selected):
        for child in self.live_rows.winfo_children():
            child.destroy()
        self.live_cards.clear()
        if not selected:
            ttk.Label(self.live_rows, text="Select a block to see its readings.", padding=12).pack(anchor="w")
        for iid in selected:
            block = self.labels.get(int(iid))
            title = f"Group {int(iid):03d}"
            if block and block.title:
                title += f"  |  {block.title}"
            row = ttk.Labelframe(self.live_rows, text=title, padding=(6, 8))
            row.pack(fill="x", padx=8, pady=(4, 8))
            values, captions = [], []
            for index in range(4):
                row.columnconfigure(index, weight=1, uniform="measurement")
                value = ttk.Label(row, anchor="center", relief="groove", padding=(4, 6),
                                  font=("TkDefaultFont", 14, "bold"))
                value.grid(row=0, column=index, padx=4, sticky="ew")
                name, notes = block.fields.get(index + 1, ("", "")) if block else ("", "")
                text = name or f"Field {index + 1}"
                if notes:
                    text += "\n" + notes
                caption = ttk.Label(row, text=text, anchor="n", justify="center",
                                    wraplength=max(70, (self.live_width - 64) // 4))
                caption.grid(row=1, column=index, padx=4, pady=(5, 0), sticky="new")
                values.append(value)
                captions.append(caption)
            self.live_cards[iid] = (values, captions)
            self.update_live_row(iid)

    def update_live_row(self, iid):
        if iid in self.live_cards:
            data = self.payloads.get(iid)
            fields = block_fields(data) if data is not None else ("",) * 4
            for label, value in zip(self.live_cards[iid][0], fields):
                label.configure(text=value or "\N{EM DASH}")

    def choose_label(self):
        name = filedialog.askopenfilename(parent=self.root, title="Select ECU labels",
                                          filetypes=[("VCDS label files", "*.lbl *.LBL"), ("All files", "*")])
        if name and self.load_profile(Path(name)):
            self.populate_blocks()

    def load_profile(self, path, *, manual=True):
        try:
            labels, coding, security = load_labels(path)
        except (OSError, UnicodeError, ValueError, csv.Error) as error:
            self.label_status.set(f"Could not load {path.name}: {error}")
            return False
        if manual:
            ecu = self.ecu.get().strip()
            if ecu != self.label_ecu:
                self.label_ecu, self.label_part = ecu, None
            self.manual_profiles[(ecu, self.label_part)] = (path, labels, coding, security)
        self.apply_profile(path, labels, coding, security, manual=manual)
        return True

    def insert_block(self, number):
        iid = str(number)
        if not self.blocks.exists(iid):
            self.blocks.insert("", "end", iid=iid, text=f"{number:03d}")
            self.set_block_values(iid)
        return iid

    def set_block_values(self, iid, *values):
        block = self.labels.get(int(iid))
        self.blocks.item(iid, values=(block.title if block else "", *values))
        self.update_live_row(iid)

    def add_block(self):
        text = self.block_input.get().strip()
        if not (text.isascii() and text.isdecimal() and len(text) <= 3 and int(text) <= 255):
            self.status.set("Enter a decimal measurement block number from 0 to 255.")
            return
        self.blocks.selection_add(self.insert_block(int(text)))

    def update_controls(self):
        self.connect_button.configure(text="Disconnect" if self.bridge else "Connect")
        idle = self.pending is None and not self.polling
        self.ecu_box.configure(state="normal" if idle else "disabled")
        self.label_button.configure(state="normal" if idle else "disabled")
        for button in (self.id_button, self.hw_button, self.dtc_button,
                       self.unlock_button):
            button.configure(state="normal" if self.ready and idle else "disabled")
        self.clear_button.configure(state="normal" if self.ready and idle else "disabled")
        self.poll_button.configure(text="Stop live polling" if self.polling else "Start live polling",
                                   state="normal" if self.ready and (idle or self.polling) else "disabled")
        self.log_button.configure(text="Stop CSV logging" if self.log_file else "Start CSV logging...",
                                  state="normal" if self.ready else "disabled")

    def toggle_logging(self):
        if self.log_file:
            self.stop_logging("CSV logging stopped.")
            return
        name = filedialog.asksaveasfilename(
            parent=self.root, title="Append measurements to CSV", defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")], confirmoverwrite=False,
        )
        if not name or not self.ready:
            return
        try:
            self.log_file = open(name, "a+", encoding="utf-8", newline="")
            self.log_file.seek(0)
            header = next(csv.reader(self.log_file, strict=True), None)
            if header is None:
                csv.writer(self.log_file).writerow(CSV_HEADER)
            elif header != CSV_HEADER:
                raise ValueError("the existing file has a different CSV header")
            else:
                self.log_file.seek(0, 2)
                self.log_file.buffer.seek(-1, 2)
                last_byte = self.log_file.buffer.read(1)
                self.log_file.seek(0, 2)
                if last_byte not in (b"\n", b"\r"):
                    self.log_file.write("\n")
            self.log_file.flush()
        except (OSError, ValueError, csv.Error) as error:
            self.stop_logging(f"Could not open CSV log: {error}")
        else:
            self.log_status.set(f"CSV log: {name} (while polling)")
            self.update_controls()

    def stop_logging(self, message):
        log_file, self.log_file = self.log_file, None
        if log_file:
            try:
                log_file.close()
            except OSError as error:
                message += f" Could not close CSV log: {error}"
        self.log_status.set(message)
        self.update_controls()

    def log_measurement(self, did, data):
        if not self.log_file or not self.polling or str(did) not in self.blocks.selection():
            return
        try:
            timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            csv.writer(self.log_file).writerow(
                (timestamp, f"{self.last_ecu:02X}", did, *block_fields(data), data.hex(" ").upper())
            )
            self.log_file.flush()
        except OSError as error:
            self.stop_logging(f"CSV logging stopped: {error}")

    def toggle_connection(self):
        if self.bridge:
            self.disconnect("Disconnected", reset_ecus=True)
            return
        if not self.demo and sys.platform not in ("darwin", "linux"):
            self.status.set("Live BLE is supported on macOS and Linux. Relaunch with --demo on this platform.")
            return
        try:
            self.bridge = (DemoBridge() if self.demo else
                           (MacBridge() if sys.platform == "darwin" else LinuxBridge()))
        except FileNotFoundError:
            self.status.set("BLE helper missing. Run: sh App/macos/build.sh")
        except OSError as error:
            self.status.set(f"Could not launch BLE helper: {error}")
        else:
            self.status.set("Searching for DoBLE testers..." if not self.demo else "Starting demo...")
        self.update_controls()

    def disconnect(self, message, *, reset_ecus=False):
        self.cancel_poll_timer()
        if self.verifying_clear:
            message = f"Clear acknowledged; readback failed: {message}"
        elif self.pending == CLEAR_DTCS:
            message = f"Clear not confirmed: {message}"
        self.verifying_clear = False
        if self.bridge:
            self.bridge.close()
        self.bridge = self.pending = None
        self.ready = self.polling = False
        if reset_ecus:
            self.set_ecu_choices(DEFAULT_MODULES)
            self.gateway_list_loaded = False
        elif self.gateway_list_loaded:
            message += " Gateway ECU list retained; reconnect to the same vehicle."
        if self.log_file:
            self.stop_logging("CSV logging stopped on disconnect.")
        self.reset_identity()
        self.select_profile()
        self.payloads.clear()
        self.populate_blocks(clear_results=True)
        self.status.set(message)
        self.update_controls()

    def read_id(self):
        if self.send(*IDENTIFICATION):
            self.show_submodules([], "Reading submodules...")
            self.gateway_revision = None
            self.gateway_coding_error = ""
            self.identity.set("Reading...")
            self.id_details.set("")
            self.software_id.set("")
            self.revision_id.set("")
            self.workshop.set("")
            self.id_note.set("")
            self.set_coding("")

    def read_hardware_id(self):
        if self.send(*HARDWARE_ID):
            self.hardware_id.set("Reading hardware part number...")

    def clear_dtcs(self):
        if messagebox.askyesno(
            "Clear DTCs",
            f"Clear fault history and associated records on ECU {self.ecu.get().strip()}?\n"
            "Save the current faults first if you need them.",
            default=messagebox.NO,
            parent=self.root,
        ):
            self.send(*CLEAR_DTCS)

    def security_level_value(self):
        for name, level in SECURITY_LEVELS:
            if name == self.security_level.get():
                return level
        return SECURITY_LEVELS[0][1]

    def update_security_buttons(self):
        level = self.security_level_value()
        self.unlock_button.configure(text=f"Unlock (27 {level:02X}/{level + 1:02X})")

    def security_level_changed(self, _event=None):
        level = self.security_level_value()
        self.security_addend.set(str(security_addend_for(level)))
        self.security_seed.set("")
        self.security_key.set("")
        self.update_security_buttons()
        self.security_status.set(
            f"Security level {level:02X} selected. Addend defaults to "
            f"{security_addend_for(level)}. Press Unlock to request the seed and send the key."
        )

    def security_algorithm_value(self):
        return self.security_algorithm.get() if self.security_algorithm.get() in SECURITY_ALGORITHMS else SECURITY_ALGORITHMS[0]

    def security_algorithm_changed(self, _event=None):
        is_sa2 = self.security_algorithm_value() == SECURITY_ALGORITHMS[1]
        self.security_addend_entry.configure(state="disabled" if is_sa2 else "normal")
        self.security_sa2_entry.configure(state="normal" if is_sa2 else "disabled")
        self.security_seed.set("")
        self.security_key.set("")
        self.security_status.set(
            f"Key algorithm: {self.security_algorithm_value()}. "
            + ("Enter the SA2 hex-string, then press Unlock."
               if is_sa2 else "Press Unlock to request the seed and send the key.")
        )

    def security_sa2_value(self):
        return parse_sa2(self.security_sa2.get())

    def compute_security_key(self, seed):
        if self.security_algorithm_value() == SECURITY_ALGORITHMS[1]:
            return sa2_key(seed, self.security_sa2_value())
        return security_key(seed, self.security_addend_value())

    def security_addend_value(self):
        text = self.security_addend.get().strip()
        if not text.isascii() or not text.isdecimal():
            raise ValueError("Enter the login addend as a decimal number.")
        return int(text)

    def apply_security_addend(self):
        try:
            addend = self.security_addend_value()
        except ValueError as error:
            self.security_status.set(str(error))
            return
        self.security_seed.set("")
        self.security_key.set("")
        self.security_status.set(
            f"Login addend set to {addend}. Request a seed "
            f"(27 {self.security_level_value():02X}) to continue."
        )

    def show_security_constants(self):
        entries = []
        for entry in self.security_labels:
            match = re.fullmatch(r"([0-9]{1,10})\s*=\s*(.*)", entry)
            if match:
                value, description = match.groups()
                entries.append((int(value), description.strip()))
        if not entries:
            self.security_constants.set("")
            return
        rendered = [f"{value} ({description})" if description else f"{value}" for value, description in entries]
        if len(entries) == 1:
            self.security_constants.set(f"LBL login constant: {rendered[0]}")
        else:
            self.security_constants.set("LBL login constants: " + "; ".join(rendered))

    def unlock(self):
        # Single press: seed request, then send_key() immediately on reply.
        # Set the flag after request_seed(): send() may reset_identity() first.
        self.request_seed()
        self.security_auto_key = bool(self.pending) and self.pending[0] == SECURITY_ACCESS

    def request_seed(self):
        level = self.security_level_value()
        self.security_seed.set("")
        self.security_key.set("")
        if self.send(SECURITY_ACCESS, level):
            self.security_status.set(f"Requesting security seed for level {level:02X}...")
            self.status.set(f"Requesting security seed for level {level:02X}...")

    def send_key(self):
        level = self.security_level_value()
        seed_text = self.security_seed.get().strip().replace(" ", "")
        if not seed_text:
            self.security_status.set(f"Request a seed first (27 {level:02X}).")
            return
        try:
            seed = bytes.fromhex(seed_text)
        except ValueError:
            self.security_status.set("The security seed is not valid hexadecimal.")
            return
        try:
            key = self.compute_security_key(seed)
        except ValueError as error:
            self.security_status.set(str(error))
            return
        self.security_key.set(key.hex(" ").upper())
        if self.send(SECURITY_ACCESS, level + 1, *key):
            self.security_status.set(f"Sending key for level {level:02X}: 27 {level + 1:02X} {key.hex(' ').upper()}")
            self.status.set(f"Sending security key for level {level:02X}...")

    def send(self, service, *parameters):
        if not self.ready or self.pending is not None:
            self.status.set("The tester is not ready for a new request.")
            return False
        text = self.ecu.get().strip()
        try:
            address, separator, label = text.partition(" - ")
            ecu = int(address if separator and label and len(address) == 2 else text, 16)
            if not 0 <= ecu <= 255:
                raise ValueError
        except ValueError:
            self.status.set("Enter an ECU address in hexadecimal (00-FF).")
            return False
        try:
            self.bridge.send(ecu, service, *parameters)
        except OSError as error:
            self.disconnect(f"BLE send failed: {error}")
            return False
        if self.last_ecu != ecu or self.label_ecu != text:
            self.reset_identity()
            self.payloads.clear()
            if self.label_ecu != text:
                self.select_profile()
                self.populate_blocks()
            for iid in self.blocks.get_children():
                self.set_block_values(iid)
            self.last_ecu = ecu
        self.pending = (service, *parameters)
        if self.pending == READ_DTCS:
            self.clear_dtc_results("Reading DTCs...")
        if service == 0x21:
            self.status.set(f"Reading block {parameters[0]:03d}...")
        elif service == SECURITY_ACCESS:
            if parameters[0] % 2:
                self.status.set("Requesting security seed...")
            else:
                self.status.set("Sending security key...")
        else:
            self.status.set({
                0x1A: "Reading ECU identification...",
                0x18: "Reading DTCs...",
                0x14: "Clearing DTCs...",
            }[service])
        self.update_controls()
        return True

    def set_ecu_choices(self, modules):
        self.ecu_choices = module_choices(modules)
        self.ecu_box.configure(values=list(self.ecu_choices))

    def read_gateway_installation(self):
        if self.send(*GATEWAY_INSTALLATION):
            self.status.set("Reading gateway installation list...")

    def toggle_polling(self):
        self.polling = not self.polling
        if self.polling:
            self.cursor = 0
            self.poll_next()
        else:
            self.cancel_poll_timer()
            self.status.set("Polling stopped.")
        self.update_controls()

    def cancel_poll_timer(self):
        if self.poll_timer is not None:
            self.root.after_cancel(self.poll_timer)
            self.poll_timer = None

    def poll_next(self):
        self.poll_timer = None
        if not self.polling or self.pending is not None:
            return
        selected = self.blocks.selection()
        if not selected:
            self.status.set("Select at least one measurement block.")
        else:
            block = int(selected[self.cursor % len(selected)])
            self.cursor += 1
            if self.send(0x21, block):
                return
        self.polling = False
        self.update_controls()

    def read_events(self):
        while self.bridge:
            try:
                line = self.bridge.events.get_nowait()
            except queue.Empty:
                break
            kind, _, value = line.partition(" ")
            if kind == "DEVICES":
                try:
                    devices = json.loads(value)
                    if (not isinstance(devices, list) or len(devices) < 2 or
                            any(not isinstance(device, list) or len(device) != 2 or
                                not all(isinstance(part, str) for part in device) for device in devices)):
                        raise ValueError("Invalid device list")
                    choices = "\n".join(f"{i + 1}. {name} ({identifier})"
                                        for i, (name, identifier) in enumerate(devices))
                    selected = simpledialog.askinteger(
                        "Select tester", f"Select a DoBLE tester:\n\n{choices}",
                        parent=self.root, minvalue=1, maxvalue=len(devices),
                    )
                    if selected is None:
                        self.disconnect("Connection cancelled.")
                    elif self.bridge:
                        self.bridge.select_device(selected - 1)
                        self.status.set(f"Connecting to {devices[selected - 1][0]}...")
                except (ValueError, OSError) as error:
                    self.disconnect(f"BLE device selection failed: {error}")
            elif kind == "READY":
                self.ready = True
                message = "Demo mode (simulated data)" if self.demo else f"{value or 'DoBLE tester'} connected."
                if self.gateway_list_loaded:
                    message += " Gateway ECU list retained from previous connection."
                self.status.set(message)
            elif kind in ("ERR", "CLOSED"):
                self.disconnect(value)
            elif kind in ("OK", "IDS", "STATUS") and self.pending:
                self.finish_read(kind, value)
            else:
                self.disconnect(f"Unexpected BLE helper output: {line}")
            self.update_controls()
        self.root.after(40, self.read_events)

    def finish_read(self, kind, value):
        request = self.pending
        service, parameter, *_ = request
        self.pending = None
        verifying = self.verifying_clear
        self.verifying_clear = False
        payload = None
        try:
            if kind == "STATUS":
                raise ValueError(STATUSES.get(int(value), f"DoBLE status {value}"))
            submodules = []
            unknown_submodules = []
            if kind == "IDS":
                records = json.loads(value)
                if (request != IDENTIFICATION or not isinstance(records, list) or not 2 <= len(records) <= 64
                        or any(not isinstance(record, str) for record in records)):
                    raise ValueError("Invalid ECU identification sequence")
                payloads = merge_identification_records([bytes.fromhex(record) for record in records])
                payload = payloads[0]
                for number, record in enumerate(payloads[1:], 1):
                    try:
                        submodules.append(submodule_identification(record, number))
                    except ValueError as error:
                        unknown_submodules.append(f"Submodule {number}: {error}")
                        software = vw_software_id(record[2:])
                        submodules.append(SubmoduleIdentification(
                            number, software[0] if software else "Unrecognized",
                            software[1] if software else "", "Unrecognized layout", "", "", record,
                        ))
            else:
                payload = bytes.fromhex(value)
            if request == CLEAR_DTCS:
                if positive_data(payload, service) != bytes(request[1:]):
                    raise ValueError("Unexpected clear acknowledgment")
                self.verifying_clear = True
                if self.send(*READ_DTCS):
                    self.status.set("Clear acknowledged; reading DTCs again...")
            elif request == READ_DTCS:
                records = dtc_records(positive_data(payload, service))
                self.show_dtcs(records)
                prefix = "Clear acknowledged. " if verifying else ""
                self.status.set(f"{prefix}ECU {self.last_ecu:02X} reported {len(records)} DTC(s).")
            elif service == SECURITY_ACCESS and parameter % 2:
                data = reply_data(payload, service, parameter)
                self.security_seed.set(data.hex(" ").upper())
                if not data or not any(data):
                    self.security_auto_key = False
                    self.security_key.set("00 00 00 00")
                    self.security_status.set(f"Level {parameter:02X} already unlocked (all-zero seed).")
                    self.status.set(f"Security level {parameter:02X} already unlocked.")
                else:
                    if self.security_algorithm_value() == SECURITY_ALGORITHMS[1]:
                        formula = "Key = SA2(seed)"
                    else:
                        try:
                            addend = self.security_addend_value()
                        except ValueError:
                            addend = security_addend_for(parameter)
                        formula = f"Key = seed + {addend}."
                    self.security_status.set(
                        f"Seed received for level {parameter:02X}: {data.hex(' ').upper()}. "
                        f"{formula}")
                    self.status.set(f"Security seed received for level {parameter:02X}.")
                    if self.security_auto_key:
                        self.security_auto_key = False
                        self.send_key()
            elif service == SECURITY_ACCESS:
                self.security_auto_key = False
                data = positive_data(payload, service)
                if len(data) > 2 or (data and data[0] != parameter):
                    raise ValueError("Unexpected ECU reply")
                self.security_status.set(
                    f"Security access granted for level {parameter:02X}."
                    + (f" Additional status byte 0x{data[1]:02X}." if len(data) == 2 else ""))
                self.status.set(f"Security level {parameter:02X} unlocked.")
            elif request == HARDWARE_ID:
                self.hardware_id.set("HW: " + hardware_part_number(reply_data(payload, service, parameter)))
                self.status.set("Hardware part number received.")
            elif request == GATEWAY_CODING:
                shop, coding = gateway_coding(reply_data(payload, service, parameter), self.gateway_revision)
                self.id_details.set(f"{self.id_details.get()}  {shop}")
                self.workshop.set(shop[5:])
                self.id_note.set("")
                self.set_coding(coding)
                self.read_gateway_installation()
            elif request == GATEWAY_INSTALLATION:
                modules = installation_modules(reply_data(payload, service, parameter))
                self.set_ecu_choices(modules)
                self.gateway_list_loaded = True
                self.status.set(f"Gateway installation list received: {len(modules)} coded ECU(s)."
                                + (f" Long coding and WSC unavailable: {self.gateway_coding_error}"
                                   if self.gateway_coding_error else ""))
            elif request == IDENTIFICATION:
                data = reply_data(payload, service, parameter)
                self.identity.set(ascii_id(data))
                summary, coding = vw_identity_details(data)
                coding_details = vw_coding_details(data)
                self.id_details.set(summary)
                self.id_note.set("")
                self.set_coding(coding)
                warning = (f"{len(submodules)} submodule(s) reported; "
                           f"{len(unknown_submodules)} unrecognized (raw data retained)."
                           if unknown_submodules else None)
                self.show_submodules(submodules, warning)
                if unknown_submodules:
                    self.status.set("ECU ID received with unrecognized submodule data; see Submodules tab.")
                else:
                    self.status.set("ECU ID received." + (
                        f" {len(submodules)} submodule(s); see Submodules tab." if submodules else ""))
                software = vw_software_id(data)
                part = software[0] if software else None
                if software:
                    self.software_id.set(part)
                    self.revision_id.set(software[1])
                    if coding_details.recognized:
                        self.workshop.set(coding_details.workshop)
                    else:
                        self.id_note.set("Coding and WSC format not recognized.")
                else:
                    self.id_note.set("Part number, coding and WSC format not recognized; see ASCII ID.")
                known_gateway = self.last_ecu == 0x1F and part == "1K0907530P" and data[16:17] == b"\x10"
                reasons = list(unknown_submodules)
                if self.id_note.get() and not known_gateway:
                    reasons.append(self.id_note.get())
                if reasons:
                    self.capture_unknown_reply(request, kind, value, "; ".join(reasons))
                changed = self.label_part is not None and self.label_part != part
                if changed:
                    self.payloads.clear()
                self.select_profile(part)
                if part is None and self.label_path is None:
                    self.label_status.set("ECU ID has no recognized part number. Use Load LBL...")
                self.populate_blocks(clear_results=changed)
                if known_gateway:
                    self.gateway_revision = software[1]
                    self.id_details.set(f"SW: {part}  Rev: {self.gateway_revision}")
                    self.id_note.set("Reading gateway coding and WSC...")
                    if self.send(*GATEWAY_CODING):
                        self.status.set("Reading gateway long coding and WSC...")
                elif self.last_ecu == 0x1F:
                    self.read_gateway_installation()
            else:
                data = reply_data(payload, service, parameter)
                self.payloads[str(parameter)] = data
                self.log_measurement(parameter, data)
                self.set_block_values(str(parameter), "OK")
                self.status.set(f"Block {parameter:03d} updated.")
        except ValueError as error:
            if kind in ("OK", "IDS") and not (
                payload is not None and len(payload) == 3 and payload[:2] == bytes((0x7F, service))
            ):
                self.capture_unknown_reply(request, kind, value, str(error))
            if request == IDENTIFICATION:
                self.show_submodules([], f"Submodule read failed: {error}")
                self.identity.set("Read failed")
                self.id_details.set("")
                self.set_coding("")
                if self.label_part is not None:
                    self.payloads.clear()
                    self.select_profile()
                    self.populate_blocks(clear_results=True)
            elif request == HARDWARE_ID:
                self.hardware_id.set("Hardware part number unavailable")
            elif request == GATEWAY_CODING:
                self.set_coding("")
                self.id_details.set(f"{self.id_details.get()}  (long coding and WSC unavailable)")
                self.id_note.set("Long coding and WSC unavailable.")
                self.gateway_coding_error = str(error)
            elif request == READ_DTCS:
                self.clear_dtc_results(f"DTC read failed: {error}")
            elif service == SECURITY_ACCESS:
                self.security_auto_key = False
                self.security_status.set(f"Security access failed: {error}")
            elif service == 0x21:
                self.payloads.pop(str(parameter), None)
                self.set_block_values(str(parameter), str(error))
            if verifying:
                self.status.set(f"Clear acknowledged; readback failed: {error}")
            elif request == CLEAR_DTCS:
                self.status.set(f"Clear not confirmed: {error}")
            elif request == GATEWAY_INSTALLATION:
                choices = "previous list retained" if self.gateway_list_loaded else "using default list"
                self.status.set(f"Gateway installation list unavailable: {error} ({choices}).")
            else:
                self.status.set(str(error))
            if request == GATEWAY_CODING:
                self.read_gateway_installation()
        if self.polling:
            self.poll_timer = self.root.after(350, self.poll_next)

    def clear_dtc_results(self, message="DTCs not read."):
        self.dtc_list.delete(*self.dtc_list.get_children())
        self.dtc_detail.set("")
        self.dtc_status.set(message)

    def reset_security(self):
        self.security_auto_key = False
        self.security_seed.set("")
        self.security_key.set("")
        self.security_status.set("Security access not requested.")

    def show_dtcs(self, records):
        self.clear_dtc_results(
            f"ECU {self.last_ecu:02X}: {len(records)} DTC(s)." if records else
            f"ECU {self.last_ecu:02X}: No DTCs reported."
        )
        for code, status in records:
            self.dtc_list.insert(
                "",
                "end",
                values=(
                    f"0x{code:04X}",
                    vag_dtc_code(code),
                    vag_p_code(code) or "-",
                    dtc_status_details(status),
                    f"0x{status:02X}",
                ),
            )

    def select_dtc(self, _event=None):
        selected = self.dtc_list.selection()
        if not selected:
            self.dtc_detail.set("")
            return
        values = self.dtc_list.item(selected[0], "values")
        if len(values) >= 5:
            self.dtc_detail.set(
                f"{values[0]} / VAG {values[1]} / P-code {values[2]} / "
                f"Status {values[4]}: {values[3]}"
            )

    def exit(self):
        self.disconnect("Disconnected")
        self.root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DoBLE diagnostic tester")
    parser.add_argument("--demo", action="store_true", help="use simulated ECU replies instead of BLE")
    args = parser.parse_args()
    root = tk.Tk()
    Tester(root, args.demo)
    root.mainloop()
