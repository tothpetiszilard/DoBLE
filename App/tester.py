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

from labels import (
    AdaptationLabel, BlockLabel, LabelProfile, decode_coding, decode_long_coding,
    extract_coding_digits, find_label_file, load_label_profile, load_labels,
    parse_coding_sections, replace_coding_digits,
)


START_SESSION = 0x10
STOP_SESSION = 0x20
IDENTIFICATION = (0x1A, 0x9B)
GATEWAY_CODING = (0x1A, 0x9A)
GATEWAY_INSTALLATION = (0x1A, 0x9F)
HARDWARE_ID = (0x1A, 0x91)
READ_DTCS = (0x18, 0x02, 0xFF, 0x00)
CLEAR_DTCS = (0x14, 0xFF, 0x00)
SECURITY_ACCESS = 0x27
START_ROUTINE = 0x31
STOP_ROUTINE = 0x32
WRITE_LOCAL_DATA = 0x3B
CODING_LOCAL_ID = 0x9A
ROUTINE_ENTER = 0xB8
ROUTINE_STEP = 0xB9
ROUTINE_READ = 0xBA
ROUTINE_SAVE = 0xBB
ADAPTATION_SUB = (0x01, 0x03)
OUTPUT_TEST_SUB = (0x01, 0x02)
SELECTIVE_OUTPUT_TEST_SUB = (0x01, 0x07)
OUTPUT_TEST_END = 0x04AB
CODING_REINIT_MS = 3000
DEFAULT_WSC = (12345, 123, 12345)
DIAGNOSTIC_SESSIONS = (
    ("89 - VAG Standard Diagnostic", 0x89),
    ("81 - Standard / OBD-II Default", 0x81),
    ("83 - End-of-Line (Cluster)", 0x83),
    ("84 - Special / Memory Read", 0x84),
    ("85 - Programming (Bootloader)", 0x85),
    ("86 - Extended / Engineering", 0x86),
)
NRC_NAMES = {
    0x10: "General reject",
    0x11: "Service not supported",
    0x12: "Subfunction not supported / invalid format",
    0x13: "Incorrect message length / invalid format",
    0x21: "Busy - repeat request",
    0x22: "Conditions not correct / sequence error",
    0x23: "Routine not complete",
    0x31: "Request out of range",
    0x33: "Security access denied",
    0x35: "Invalid key",
    0x36: "Exceeded number of attempts",
    0x37: "Required time delay not expired",
    0x78: "Response pending",
    0x80: "Service not supported in active session",
}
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
        nrc = payload[2]
        detail = NRC_NAMES.get(nrc)
        suffix = f" ({detail})" if detail else ""
        raise ValueError(f"ECU negative response: NRC 0x{nrc:02X}{suffix}")
    if payload[:1] != bytes((service + 0x40,)):
        raise ValueError("Unexpected ECU reply")
    return payload[1:]


def reply_data(payload, service, parameter):
    data = positive_data(payload, service)
    if len(data) < 2 or data[0] != parameter:
        raise ValueError("Unexpected ECU reply")
    return data[1:]


def parse_session_id(text):
    text = str(text).strip()
    head, separator, label = text.partition(" - ")
    token = head.strip() if separator and label else text
    if token.lower().startswith("0x"):
        token = token[2:]
    if not token or len(token) > 2:
        raise ValueError("Enter a diagnostic session in hexadecimal (00-FF).")
    try:
        session = int(token, 16)
    except ValueError:
        raise ValueError("Enter a diagnostic session in hexadecimal (00-FF).") from None
    if not 0 <= session <= 0xFF:
        raise ValueError("Enter a diagnostic session in hexadecimal (00-FF).")
    return session


def session_reply(payload, session):
    data = positive_data(payload, START_SESSION)
    if data and data[0] != session:
        raise ValueError("Unexpected diagnostic session reply")
    return session, data[1:]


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


def unpack_workshop_id(data):
    if len(data) != 6:
        raise ValueError("Workshop code buffer must be 6 bytes.")
    shop = int.from_bytes(data, "big")
    return shop & 0x1FFFF, (shop >> 17) & 0x3FF, (shop >> 27) & 0xFFFFF


def pack_workshop_id(wsc, importer, equipment):
    if not 0 <= wsc <= 0x1FFFF:
        raise ValueError("WSC must be from 0 to 131071.")
    if not 0 <= importer <= 0x3FF:
        raise ValueError("Importer must be from 0 to 1023.")
    if not 0 <= equipment <= 0xFFFFF:
        raise ValueError("Equipment number must be from 0 to 1048575.")
    packed = ((equipment & 0xFFFFF) << 27) | ((importer & 0x3FF) << 17) | (wsc & 0x1FFFF)
    return packed.to_bytes(6, "big")


def workshop_id(data):
    wsc, importer, equipment = unpack_workshop_id(data)
    return f"WSC: {wsc:05d} {importer:03d} {equipment:05d}"


def short_coding_record(coding_value, sw_bytes, wsc_bytes):
    if len(sw_bytes) != 4:
        raise ValueError("Software version field must be 4 bytes.")
    if len(wsc_bytes) != 6:
        raise ValueError("Packed WSC field must be 6 bytes.")
    if not 0 <= coding_value <= 0xFFFFFF:
        raise ValueError("Short coding must be from 0 to 16777215.")
    return bytes(wsc_bytes) + bytes(sw_bytes) + b"\x03" + coding_value.to_bytes(3, "big")


def long_coding_record(coding_bytes, sw_bytes, wsc_bytes):
    if len(sw_bytes) != 4:
        raise ValueError("Software version field must be 4 bytes.")
    if len(wsc_bytes) != 6:
        raise ValueError("Packed WSC field must be 6 bytes.")
    if not 1 <= len(coding_bytes) <= 238:
        raise ValueError("Long coding length must be from 1 to 238 bytes.")
    return (
        bytes(wsc_bytes) + bytes(sw_bytes)
        + bytes((0x10, len(coding_bytes) + 1)) + bytes(coding_bytes) + b"\xff"
    )


def coding_write_reply(payload):
    data = positive_data(payload, WRITE_LOCAL_DATA)
    if not data or data[0] != CODING_LOCAL_ID:
        raise ValueError("Unexpected coding write acknowledgment")
    return data[1:]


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


def trim_padding_triples(data):
    end = len(data)
    while end >= 3 and data[end - 3:end] == b"\x25\x00\x00":
        end -= 3
    return data[:end]


def parse_optional_routine_cells(data):
    if not data or data == b"\xff":
        return ("",) * 4
    candidates = [data]
    if data[-1] == 0xFF:
        candidates.insert(0, data[:-1])
    for rest in candidates:
        if not rest:
            return ("",) * 4
        if len(rest) % 4 == 0 and all(rest[i] == 0x04 for i in range(0, len(rest), 4)):
            triples = b"".join(rest[i + 1:i + 4] for i in range(0, len(rest), 4))
            return block_fields(trim_padding_triples(triples))
        if (len(rest) - 1) % 3 == 0 and rest[0] in (0x04, len(rest)):
            return block_fields(trim_padding_triples(rest[1:]))
        if rest[0] != 0x04 and len(rest) % 3 == 0:
            return block_fields(trim_padding_triples(rest))
    raise ValueError("Unexpected routine measurement cell format")


def routine_reply(payload, subfunction, selector=None, service=START_ROUTINE):
    data = positive_data(payload, service)
    if not data or data[0] != subfunction:
        raise ValueError("Unexpected routine reply")
    if selector is not None and selector != (0x00, 0x00) and len(data) >= 1 + len(selector):
        if data[1:1 + len(selector)] != bytes(selector):
            raise ValueError("Unexpected routine selector echo")
    return data[1:]


@dataclass(frozen=True)
class AdaptationState:
    status: int
    value: int | None
    fields: tuple[str, str, str, str]


@dataclass(frozen=True)
class BasicSettingState:
    group: int
    status: int
    fields: tuple[str, str, str, str]


@dataclass(frozen=True)
class OutputTestState:
    status: int
    code: int | None
    fields: tuple[str, str, str, str]
    ended: bool = False
    active: bool = False


def adaptation_read_reply(payload):
    body = positive_data(payload, START_ROUTINE)
    if len(body) < 4 or body[:3] != bytes((ROUTINE_READ, *ADAPTATION_SUB)):
        raise ValueError("Unexpected adaptation read reply")
    status = body[3]
    if len(body) == 4 or (len(body) == 5 and body[4] == 0xFF):
        return AdaptationState(status, None, ("",) * 4)
    if len(body) < 7 or body[4] != 0x03:
        raise ValueError("Unexpected adaptation read reply")
    value = int.from_bytes(body[5:7], "big")
    fields = parse_optional_routine_cells(body[7:])
    return AdaptationState(status, value, fields)


def basic_setting_reply(payload, group):
    body = positive_data(payload, START_ROUTINE)
    if len(body) < 4 or body[:3] != bytes((ROUTINE_READ, 0x00, group)):
        raise ValueError("Unexpected basic setting reply")
    raw = body[4:]
    if len(raw) % 3 != 0:
        raise ValueError("Unexpected basic setting reply length")
    return BasicSettingState(group, body[3], block_fields(trim_padding_triples(raw)))


def output_test_reply(payload, selector=None):
    body = positive_data(payload, START_ROUTINE)
    valid_selectors = (
        (bytes(selector),) if selector is not None
        else (bytes(OUTPUT_TEST_SUB), bytes(SELECTIVE_OUTPUT_TEST_SUB))
    )
    if len(body) < 4 or body[0] != ROUTINE_READ or body[1:3] not in valid_selectors:
        raise ValueError("Unexpected output test reply")
    status = body[3]
    if len(body) == 4 or (len(body) == 5 and body[4] == 0xFF):
        return OutputTestState(status, None, ("",) * 4, False, False)
    if len(body) >= 7 and body[4] == 0x03:
        code = int.from_bytes(body[5:7], "big")
        fields = parse_optional_routine_cells(body[7:])
        return OutputTestState(status, code, fields, code == OUTPUT_TEST_END, False)
    try:
        fields = parse_optional_routine_cells(body[4:])
    except ValueError:
        raise ValueError("Unexpected output test reply") from None
    return OutputTestState(status, None, fields, False, True)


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
    DEFAULT_ADAPTATIONS = {
        2: 0, 3: 100, 4: 2, 9: 1234, 18: 0, 19: 10, 20: 111,
        29: 128, 30: 128, 33: 128, 35: 0, 38: 1, 39: 1,
        40: 42, 41: 120, 42: 150, 43: 300, 44: 730, 45: 2, 49: 365,
    }
    DEMO_OUTPUT_SEQ = (666, 694, 798, 1150, 1298, OUTPUT_TEST_END)

    def __init__(self):
        self.events = queue.SimpleQueue()
        self.events.put("READY")
        self.tick = 0
        self.cleared = set()
        self.sessions = {}
        self.short_ident = {
            0x01: bytearray(
                b"03G906021JH 2075" + bytes.fromhex("03 00 00 AC 08 79 71 BD 38 DD") + b"R4 2,0L EDC G000SG  "
            ),
            0x03: bytearray(
                b"1K0907379AC 0101" + bytes.fromhex("03 00 5A C6 00 06 46 22 05 2C") + b"ESP FRONT MK60      "
            ),
        }
        self.gateway_long = bytearray.fromhex("0181C8F6303930313932100AE9827F46500602F102FF")
        self.gateway_id = bytearray.fromhex(
            "314B3039303735333050202030313932100000000181C8F630394A3533335F5F476174657761792020207F005020"
        )
        self.adaptations = {}
        self.adapt_phase = {}
        self.adapt_channel = {}
        self.adapt_test_value = {}
        self.basic_active = {}
        self.output_phase = {}
        self.output_idx = {}
        self.output_code = {}

    def _stored_adaptation(self, ecu, channel):
        return self.adaptations.get((ecu, channel), self.DEFAULT_ADAPTATIONS.get(channel, 0))

    def send(self, ecu, *request):
        self.tick += 1
        service = request[0]
        if service == START_SESSION and len(request) >= 2:
            session = request[1]
            self.sessions[ecu] = session
            extra = " 01" if session == 0x85 else ""
            response = f"50 {session:02X}{extra}"
        elif request == (STOP_SESSION,):
            self.sessions[ecu] = 0x81
            response = "60"
        elif request == READ_DTCS:
            response = "58 00" if ecu in self.cleared else "58 01 04 25 20"
        elif request == CLEAR_DTCS:
            self.cleared.add(ecu)
            response = "54 FF 00"
        elif ecu == 0x1F and request == HARDWARE_ID:
            response = "5A910E7F00501A1E5003F007FD05DD03FF"
        elif request == HARDWARE_ID:
            response = "5A 91 08 44 45 4D 4F 2D 48 57 FF"
        elif ecu == 0x1F and request == IDENTIFICATION:
            response = "5A9B" + self.gateway_id.hex().upper()
        elif ecu == 0x1F and request == GATEWAY_CODING:
            response = "5A9A" + self.gateway_long.hex().upper()
        elif ecu == 0x1F and request == GATEWAY_INSTALLATION:
            response = "5A9F11010100110303000517070601191F1A05FF"
        elif service == WRITE_LOCAL_DATA and len(request) >= 2 and request[1] == CODING_LOCAL_ID:
            record = bytes(request[2:])
            if len(record) == 14 and record[10] == 0x03:
                target = self.short_ident.get(ecu)
                if target is None:
                    target = bytearray(
                        f"8P0920932{ecu:02X} ".encode("ascii")[:12].ljust(12, b" ")
                        + record[6:10] + b"\x03" + record[11:14] + record[:6] + b"DEMO CODED ECU      "
                    )
                    self.short_ident[ecu] = target
                else:
                    target[12:16] = record[6:10]
                    target[17:20] = record[11:14]
                    target[20:26] = record[:6]
                response = "7B 9A"
            elif ecu == 0x1F and len(record) >= 13 and record[10] == 0x10 and record[-1] == 0xFF:
                self.gateway_long = bytearray(record)
                self.gateway_id[20:26] = record[:6]
                response = "7B 9A"
            else:
                response = "7F 3B 13"
        elif service == SECURITY_ACCESS:
            if request[1] % 2:
                response = f"67 {request[1]:02X} 12 34 56 78"
            else:
                response = f"67 {request[1]:02X}"
        elif service == START_ROUTINE and len(request) >= 4:
            sub = request[1]
            selector = request[2:4]
            if sub == ROUTINE_ENTER:
                if selector == (0x00, 0x00):
                    response = "71 B8 01 02 01 03 01 04 01 06 01 07 01 08"
                elif selector == ADAPTATION_SUB:
                    self.adapt_phase[ecu] = 1
                    self.adapt_test_value.pop(ecu, None)
                    response = "71 B8 01 03"
                elif selector == OUTPUT_TEST_SUB:
                    self.output_phase[ecu] = 1
                    self.output_idx[ecu] = 0
                    self.output_code[ecu] = self.DEMO_OUTPUT_SEQ[0]
                    response = "71 B8 01 02"
                elif selector == SELECTIVE_OUTPUT_TEST_SUB and len(request) == 6:
                    self.output_phase[ecu] = 1
                    self.output_code[ecu] = (request[4] << 8) | request[5]
                    response = "71 B8 01 07"
                elif selector[0] == 0x00:
                    self.basic_active[(ecu, selector[1])] = False
                    response = bytes((0x71, sub, *selector)).hex(" ")
                else:
                    response = "7F 31 12"
            elif sub == ROUTINE_STEP:
                if selector == ADAPTATION_SUB and len(request) == 5:
                    ch = request[4]
                    self.adapt_channel[ecu] = ch
                    self.adapt_test_value[ecu] = self._stored_adaptation(ecu, ch)
                    self.adapt_phase[ecu] = 3
                    response = "71 B9 01 03"
                elif selector == ADAPTATION_SUB and len(request) == 6:
                    self.adapt_test_value[ecu] = (request[4] << 8) | request[5]
                    self.adapt_phase[ecu] = 5
                    response = "71 B9 01 03"
                elif selector == OUTPUT_TEST_SUB:
                    phase = self.output_phase.get(ecu, 2)
                    if phase == 2:
                        if self.output_code.get(ecu) == OUTPUT_TEST_END:
                            response = "7F 31 22"
                        else:
                            self.output_phase[ecu] = 3
                            response = "71 B9 01 02"
                    elif phase == 4:
                        idx = min(self.output_idx.get(ecu, 0) + 1, len(self.DEMO_OUTPUT_SEQ) - 1)
                        self.output_idx[ecu] = idx
                        self.output_code[ecu] = self.DEMO_OUTPUT_SEQ[idx]
                        self.output_phase[ecu] = 5
                        response = "71 B9 01 02"
                    else:
                        response = "7F 31 22"
                elif selector == SELECTIVE_OUTPUT_TEST_SUB:
                    phase = self.output_phase.get(ecu, 2)
                    if phase == 2:
                        self.output_phase[ecu] = 3
                        response = "71 B9 01 07"
                    elif phase == 4:
                        self.output_phase[ecu] = 5
                        response = "71 B9 01 07"
                    else:
                        response = "7F 31 22"
                elif selector[0] == 0x00:
                    key = (ecu, selector[1])
                    self.basic_active[key] = not self.basic_active.get(key, False)
                    response = bytes((0x71, sub, *selector)).hex(" ")
                else:
                    response = "7F 31 12"
            elif sub == ROUTINE_READ:
                if selector == ADAPTATION_SUB:
                    phase = self.adapt_phase.get(ecu, 3)
                    if phase in (1, 2):
                        self.adapt_phase[ecu] = 2
                        response = "71 BA 01 03 81"
                    else:
                        ch = self.adapt_channel.get(ecu, 1)
                        val = self.adapt_test_value.get(ecu, self._stored_adaptation(ecu, ch))
                        hi, lo = (val >> 8) & 0xFF, val & 0xFF
                        status = 0x05 if phase in (7, 8) else 0x82
                        self.adapt_phase[ecu] = phase + 1 if phase in (3, 5, 7) else phase
                        response = bytes((0x71, 0xBA, 0x01, 0x03, status, 0x03, hi, lo, 0x04, 54, hi, lo, 0xFF)).hex(" ")
                elif selector in (OUTPUT_TEST_SUB, SELECTIVE_OUTPUT_TEST_SUB):
                    phase = self.output_phase.get(ecu, 1)
                    code = self.output_code.get(ecu, self.DEMO_OUTPUT_SEQ[0])
                    if selector == SELECTIVE_OUTPUT_TEST_SUB and phase == 5:
                        hi, lo = (OUTPUT_TEST_END >> 8) & 0xFF, OUTPUT_TEST_END & 0xFF
                        response = bytes((0x71, 0xBA, *selector, 0x03, 0x03, hi, lo, 0xFF)).hex(" ")
                    elif phase in (1, 2, 5):
                        self.output_phase[ecu] = 2
                        hi, lo = (code >> 8) & 0xFF, code & 0xFF
                        response = bytes((0x71, 0xBA, *selector, 0x09, 0x03, hi, lo, 0xFF)).hex(" ")
                    elif phase in (3, 4):
                        if selector == OUTPUT_TEST_SUB and code == OUTPUT_TEST_END:
                            self.output_phase[ecu] = 2
                            hi, lo = (code >> 8) & 0xFF, code & 0xFF
                            response = bytes((0x71, 0xBA, *selector, 0x09, 0x03, hi, lo, 0xFF)).hex(" ")
                        else:
                            self.output_phase[ecu] = 4
                            response = bytes((0x71, 0xBA, *selector, 0x02, 0x25, 0x00, 0x00)).hex(" ")
                    else:
                        response = "7F 31 22"
                elif selector[0] == 0x00:
                    grp = selector[1]
                    active = self.basic_active.get((ecu, grp), False)
                    state_byte = 0x02 if active else 0xEB
                    status_byte = 0x02 if active else 0x01
                    cells = bytes((
                        1, 50, 80 + self.tick % 8,
                        5, 10, 185,
                        2, 50, 100 if active else 25,
                        37, 0, state_byte,
                        0x25, 0x00, 0x00,
                    ))
                    response = (bytes((0x71, 0xBA, 0x00, grp, status_byte)) + cells).hex(" ")
                else:
                    response = "7F 31 31"
            elif sub == ROUTINE_SAVE:
                if selector == ADAPTATION_SUB and len(request) == 12:
                    wsc_bytes = bytes(request[6:12])
                    val = (request[4] << 8) | request[5]
                    if self.adapt_phase.get(ecu) != 6 or wsc_bytes == b"\x00" * 6 or self.adapt_test_value.get(ecu) != val:
                        response = "7F 31 22"
                    else:
                        ch = self.adapt_channel.get(ecu, 1)
                        self.adaptations[(ecu, ch)] = val
                        self.adapt_phase[ecu] = 7
                        response = "71 BB 01 03"
                elif selector[0] == 0x00:
                    self.basic_active[(ecu, selector[1])] = True
                    response = bytes((0x71, 0xBB, *selector)).hex(" ")
                else:
                    response = "7F 31 13"
            else:
                response = "7F 31 12"
        elif service == STOP_ROUTINE and len(request) >= 4 and request[1] == ROUTINE_ENTER:
            selector = request[2:4]
            if selector[0] == 0x00:
                self.basic_active.pop((ecu, selector[1]), None)
                response = bytes((0x72, 0xB8, *selector)).hex(" ")
            elif selector in (OUTPUT_TEST_SUB, SELECTIVE_OUTPUT_TEST_SUB):
                self.output_phase.pop(ecu, None)
                response = bytes((0x72, 0xB8, *selector, 0x62)).hex(" ")
            else:
                self.adapt_phase.pop(ecu, None)
                response = bytes((0x72, 0xB8, *selector)).hex(" ")
        else:
            service, parameter = request[:2]
            if request == IDENTIFICATION:
                if ecu in self.short_ident:
                    data = bytes(self.short_ident[ecu])
                else:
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
        self.basic_polling = self.output_polling = False
        self.verifying_clear = False
        self.pending = None
        self.pending_allow_nrcs = ()
        self.sequence = []
        self.active_routine = None
        self.adaptation_selected_channel = None
        self.adaptation_tested_value = None
        self.output_active_code = None
        self.poll_timer = self.basic_poll_timer = self.output_poll_timer = self.coding_timer = None
        self.coding_reinit_ms = CODING_REINIT_MS
        self.log_file = None
        self.log_status = tk.StringVar()
        self.capture_status = tk.StringVar()
        self.captured_replies = set()
        self.last_ecu = None
        self.payloads = {}
        self.profile = LabelProfile()
        self.labels = {}
        self.basic_labels = {}
        self.adaptation_labels = {}
        self.coding_labels = []
        self.long_coding_labels = []
        self.security_labels = []
        self.login_labels = []
        self.output_test_labels = {}
        self.label_path = None
        self.label_ecu = ""
        self.label_part = None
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
        self.ecu_sw_bytes = None
        self.ecu_coding_marker = None
        self.gateway_revision = None
        self.gateway_coding_error = ""
        self.hardware_id = tk.StringVar()
        self.session = tk.StringVar(value=DIAGNOSTIC_SESSIONS[0][0])
        self.active_session = tk.StringVar(value="Active: 0x89 (connect default)")
        self.wsc_var = tk.StringVar(value=str(DEFAULT_WSC[0]))
        self.importer_var = tk.StringVar(value=str(DEFAULT_WSC[1]))
        self.equipment_var = tk.StringVar(value=str(DEFAULT_WSC[2]))
        self.new_coding = tk.StringVar()
        self.coding_pdu_preview = tk.StringVar()
        self.coding_status = tk.StringVar(value="Read ECU ID before writing coding.")
        self._syncing_coding = False
        self.coding_section_controls = []
        self.security_level = tk.StringVar(value=SECURITY_LEVELS[0][0])
        self.security_algorithm = tk.StringVar(value=SECURITY_ALGORITHMS[0])
        self.security_sa2 = tk.StringVar(value=SA2_DEFAULT.hex(" ").upper())
        self.security_seed = tk.StringVar()
        self.security_key = tk.StringVar()
        self.ecu = tk.StringVar(value="07 - Instrument cluster")
        self.ecu_choices = module_choices(DEFAULT_MODULES)
        self.gateway_list_loaded = False
        self.live_action_widgets = []

        root.title("DoBLE Diagnostic Tester" + (" - DEMO" if demo else ""))
        root.minsize(980, 650)
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill="both", expand=True)

        self._build_header(frame)

        self.tabs = ttk.Notebook(frame)
        self.tabs.pack(fill="both", expand=True, pady=(8, 4))
        measurements = ttk.Frame(self.tabs, padding=8)
        errors = ttk.Frame(self.tabs, padding=8)
        coding = ttk.Frame(self.tabs, padding=8)
        submodules = ttk.Frame(self.tabs, padding=8)
        security = ttk.Frame(self.tabs, padding=8)
        adaptation = ttk.Frame(self.tabs, padding=8)
        basic_settings = ttk.Frame(self.tabs, padding=8)
        output_tests = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(measurements, text="Measurement blocks")
        self.tabs.add(errors, text="Error codes")
        self.tabs.add(coding, text="Coding")
        self.tabs.add(submodules, text="Submodules")
        self.tabs.add(security, text="Security access")
        self.tabs.add(adaptation, text="Adaptation")
        self.tabs.add(basic_settings, text="Basic settings")
        self.tabs.add(output_tests, text="Output tests")

        self._build_measurements_tab(measurements)
        self._build_errors_tab(errors)
        self._build_coding_tab(coding)
        self._build_submodules_tab(submodules)
        self._build_security_tab(security)
        self._build_adaptation_tab(adaptation)
        self._build_basic_settings_tab(basic_settings)
        self._build_output_tests_tab(output_tests)

        footer = ttk.Frame(frame)
        footer.pack(fill="x", pady=(2, 0))
        ttk.Label(footer, textvariable=self.status, wraplength=920).pack(anchor="w")
        ttk.Label(footer, textvariable=self.capture_status, wraplength=920).pack(anchor="w")

        for var in (self.new_coding, self.wsc_var, self.importer_var, self.equipment_var):
            var.trace_add("write", self._on_coding_inputs_changed)
        self.reset_blocks()
        self.ecu.trace_add("write", self.ecu_changed)
        self.update_controls()
        root.protocol("WM_DELETE_WINDOW", self.exit)
        root.after(40, self.read_events)

    def _build_header(self, parent):
        top = ttk.LabelFrame(parent, text="Connection, Target ECU & Diagnostic Session", padding=(8, 6))
        top.pack(fill="x")
        row0 = ttk.Frame(top)
        row0.pack(fill="x")
        self.connect_button = ttk.Button(row0, text="Connect", command=self.toggle_connection)
        self.connect_button.pack(side="left")
        ttk.Label(row0, text="ECU:").pack(side="left", padx=(10, 4))
        self.ecu_box = ttk.Combobox(row0, textvariable=self.ecu, values=list(self.ecu_choices), width=23)
        self.ecu_box.pack(side="left")
        self.ecu_box.bind("<<ComboboxSelected>>", self.reset_blocks)
        self.ecu_box.bind("<Return>", self.reset_blocks)
        self.id_button = ttk.Button(row0, text="Read ECU ID", command=self.read_id)
        self.id_button.pack(side="left", padx=(6, 12))

        ttk.Separator(row0, orient="vertical").pack(side="left", fill="y", padx=4)
        ttk.Label(row0, text="Diag session (0x10):").pack(side="left", padx=(6, 4))
        self.session_box = ttk.Combobox(
            row0, textvariable=self.session,
            values=[label for label, _ in DIAGNOSTIC_SESSIONS], width=25,
        )
        self.session_box.pack(side="left")
        self.session_box.bind("<Return>", lambda _e: self.change_session())
        self.session_button = ttk.Button(row0, text="Change session", command=self.change_session)
        self.session_button.pack(side="left", padx=(6, 4))
        self.stop_session_button = ttk.Button(row0, text="End (0x20)", command=self.stop_session)
        self.stop_session_button.pack(side="left")
        ttk.Label(row0, textvariable=self.active_session).pack(side="left", padx=(10, 0))

        identity = ttk.LabelFrame(parent, text="ECU Information & LBL Profile", padding=(8, 6))
        identity.pack(fill="x", pady=(6, 0))
        for column in (1, 3, 5):
            identity.columnconfigure(column, weight=1)
        for column, (title, variable) in enumerate((
            ("Software", self.software_id), ("Revision", self.revision_id), ("WSC", self.workshop),
        )):
            ttk.Label(identity, text=title + ":").grid(row=0, column=column * 2, sticky="w", padx=(0, 4))
            ttk.Label(identity, textvariable=variable).grid(row=0, column=column * 2 + 1, sticky="w", padx=(0, 12))
        ttk.Label(identity, text="ASCII ID:").grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Entry(identity, textvariable=self.identity, state="readonly").grid(
            row=1, column=1, columnspan=5, sticky="ew", pady=(4, 0))

        bar = ttk.Frame(identity)
        bar.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(6, 0))
        self.hw_button = ttk.Button(bar, text="Read HW part number", command=self.read_hardware_id)
        self.hw_button.pack(side="left")
        ttk.Label(bar, textvariable=self.hardware_id).pack(side="left", padx=(8, 16))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=4)
        self.label_button = ttk.Button(bar, text="Load LBL...", command=self.choose_label)
        self.label_button.pack(side="left", padx=(6, 6))
        self.label_status = tk.StringVar(value="No measurement labels loaded")
        ttk.Label(bar, textvariable=self.label_status).pack(side="left")
        ttk.Label(identity, textvariable=self.id_note).grid(row=3, column=0, columnspan=6, sticky="w")

        self.live_action_widgets.extend((
            self.id_button, self.hw_button, self.session_button, self.stop_session_button,
        ))

    def _build_measurements_tab(self, measurements):
        ttk.Label(
            measurements, text="Select measurement blocks (Ctrl/Cmd-click for multiple)",
        ).pack(anchor="w", pady=(0, 4))
        workspace = ttk.Panedwindow(measurements, orient="horizontal")
        workspace.pack(fill="both", expand=True)
        table = ttk.Frame(workspace)
        workspace.add(table, weight=1)
        self.blocks = ttk.Treeview(table, columns=("label", "status"), height=8)
        self.blocks.heading("#0", text="Block")
        self.blocks.column("#0", width=62, minwidth=56, stretch=False)
        self.blocks.heading("label", text="Group")
        self.blocks.column("label", width=180, minwidth=90)
        self.blocks.heading("status", text="Result")
        self.blocks.column("status", width=85, minwidth=65)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.blocks.yview)
        self.blocks.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.blocks.pack(side="left", fill="both", expand=True)
        self.blocks.bind("<<TreeviewSelect>>", self.show_selection)

        live = ttk.Frame(workspace)
        workspace.add(live, weight=4)
        readings = tk.Canvas(
            live, highlightthickness=0, width=540, height=240,
            background=self.root.cget("background"),
        )
        live_scroll = ttk.Scrollbar(live, orient="vertical", command=readings.yview)
        readings.configure(yscrollcommand=live_scroll.set)
        live_scroll.pack(side="right", fill="y")
        readings.pack(side="left", fill="both", expand=True)
        self.live_rows = ttk.Frame(readings)
        window = readings.create_window(0, 0, window=self.live_rows, anchor="nw")
        self.live_cards = {}
        self.live_width = 540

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
        self.block_input.bind("<Return>", lambda _e: self.add_block())
        ttk.Button(bottom, text="Add block (0-255)", command=self.add_block).pack(side="left", padx=4)
        self.poll_button = ttk.Button(bottom, text="Start live polling", command=self.toggle_polling)
        self.poll_button.pack(side="right")
        self.log_button = ttk.Button(bottom, text="Start CSV logging...", command=self.toggle_logging)
        self.log_button.pack(side="left", padx=8)
        ttk.Label(measurements, textvariable=self.log_status, wraplength=820).pack(anchor="w")

    def _build_errors_tab(self, errors):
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
        for col, title, width in (
            ("code", "Code", 100), ("vag", "VAG", 90), ("pcode", "P-code", 90),
            ("status", "Status", 360), ("raw_status", "Status byte", 90),
        ):
            self.dtc_list.heading(col, text=title)
            self.dtc_list.column(col, width=width)
        dtc_scroll = ttk.Scrollbar(dtc_table, orient="vertical", command=self.dtc_list.yview)
        self.dtc_list.configure(yscrollcommand=dtc_scroll.set)
        dtc_scroll.pack(side="right", fill="y")
        self.dtc_list.pack(side="left", fill="both", expand=True)
        self.dtc_detail = tk.StringVar(value="")
        ttk.Label(errors, textvariable=self.dtc_detail, wraplength=860, justify="left").pack(
            anchor="w", pady=(6, 0)
        )
        self.dtc_list.bind("<<TreeviewSelect>>", self.select_dtc)
        self.live_action_widgets.extend((self.dtc_button, self.clear_button))

    def _build_coding_tab(self, coding):
        header = ttk.Frame(coding)
        header.pack(fill="x", pady=(0, 6))
        self.coding_title = tk.StringVar()
        ttk.Label(header, textvariable=self.coding_title, font=("TkDefaultFont", 11, "bold")).pack(side="left")
        ttk.Label(header, textvariable=self.coding_status).pack(side="right")

        split = ttk.Panedwindow(coding, orient="horizontal")
        split.pack(fill="both", expand=True)

        editor = ttk.LabelFrame(split, text="Variant Coding Write (0x3B 0x9A)", padding=8)
        split.add(editor, weight=2)
        grid = ttk.Frame(editor)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text="New coding:").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        self.new_coding_entry = ttk.Entry(grid, textvariable=self.new_coding, width=28)
        self.new_coding_entry.grid(row=0, column=1, sticky="ew", pady=2)

        wsc_frame = ttk.Frame(grid)
        wsc_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        for idx, (label_text, var, width) in enumerate((
            ("WSC (0-131071):", self.wsc_var, 8),
            ("Importer (0-1023):", self.importer_var, 6),
            ("Equipment (0-1048575):", self.equipment_var, 9),
        )):
            ttk.Label(wsc_frame, text=label_text).grid(row=0, column=idx * 2, sticky="w", padx=(0 if idx == 0 else 8, 3))
            ttk.Entry(wsc_frame, textvariable=var, width=width).grid(row=0, column=idx * 2 + 1, sticky="w")

        ttk.Label(grid, text="PDU preview:").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(grid, textvariable=self.coding_pdu_preview, state="readonly").grid(
            row=2, column=1, sticky="ew", pady=2,
        )

        btn_bar = ttk.Frame(editor)
        btn_bar.pack(fill="x", pady=(6, 6))
        self.reset_coding_button = ttk.Button(
            btn_bar, text="Reset to ECU value", command=self.reset_coding_inputs,
        )
        self.reset_coding_button.pack(side="left")
        self.write_coding_button = ttk.Button(
            btn_bar, text="Write Coding (3B 9A)...", command=self.write_coding,
        )
        self.write_coding_button.pack(side="right")

        helper_box = ttk.LabelFrame(editor, text="LBL Coding Assistant", padding=6)
        helper_box.pack(fill="both", expand=True)
        helper_canvas = tk.Canvas(
            helper_box, highlightthickness=0, height=150,
            background=self.root.cget("background"),
        )
        helper_scroll = ttk.Scrollbar(helper_box, orient="vertical", command=helper_canvas.yview)
        helper_canvas.configure(yscrollcommand=helper_scroll.set)
        helper_scroll.pack(side="right", fill="y")
        helper_canvas.pack(side="left", fill="both", expand=True)
        self.coding_helper_frame = ttk.Frame(helper_canvas)
        helper_win = helper_canvas.create_window(0, 0, window=self.coding_helper_frame, anchor="nw")
        helper_canvas.bind(
            "<Configure>",
            lambda e: (
                helper_canvas.itemconfigure(helper_win, width=e.width),
                helper_canvas.configure(scrollregion=helper_canvas.bbox(helper_win)),
            ),
        )
        self.coding_helper_frame.bind(
            "<Configure>",
            lambda _e: helper_canvas.configure(scrollregion=helper_canvas.bbox(helper_win)),
        )

        report_pane = ttk.LabelFrame(split, text="Decoded Coding & LBL Reference", padding=6)
        split.add(report_pane, weight=3)
        self.coding_report = ScrolledText(report_pane, width=56, height=12, padx=8, pady=8, wrap="word")
        self.coding_report.pack(fill="both", expand=True)
        self.live_action_widgets.append(self.write_coding_button)

    def _build_submodules_tab(self, submodules):
        self.submodule_status = tk.StringVar(value="Submodules not read.")
        ttk.Label(submodules, textvariable=self.submodule_status).pack(anchor="w", pady=(0, 6))
        submodule_table = ttk.Frame(submodules)
        submodule_table.pack(fill="both", expand=True)
        self.submodule_list = ttk.Treeview(
            submodule_table, columns=("part", "revision", "component", "coding", "wsc"),
            show="tree headings", height=6,
        )
        self.submodule_list.heading("#0", text="Submodule")
        self.submodule_list.column("#0", width=85, stretch=False)
        for column, title, width in (
            ("part", "Software", 120), ("revision", "Revision", 70),
            ("component", "Component", 210), ("coding", "Short coding", 95),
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

    def _build_security_tab(self, security):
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
            ttk.Entry(security_grid, textvariable=variable, state="readonly", width=44).grid(
                row=row, column=1, sticky="w")
        ttk.Label(security_grid, text="Key algorithm:").grid(row=2, column=0, sticky="w", padx=(0, 6))
        self.security_algorithm_box = ttk.Combobox(
            security_grid, textvariable=self.security_algorithm, state="readonly", width=44,
            values=list(SECURITY_ALGORITHMS),
        )
        self.security_algorithm_box.grid(row=2, column=1, sticky="w")
        self.security_algorithm_box.bind("<<ComboboxSelected>>", self.security_algorithm_changed)
        ttk.Label(security_grid, text="Addend (decimal):").grid(row=3, column=0, sticky="w", padx=(0, 6))
        self.security_addend = tk.StringVar(value=str(SECURITY_KEY_ADDEND))
        self.security_addend_entry = ttk.Entry(security_grid, textvariable=self.security_addend, width=44)
        self.security_addend_entry.grid(row=3, column=1, sticky="w")
        self.security_addend_entry.bind("<Return>", lambda _event: self.apply_security_addend())
        ttk.Label(security_grid, text="SA2 (hex):").grid(row=4, column=0, sticky="w", padx=(0, 6))
        self.security_sa2_entry = ttk.Entry(security_grid, textvariable=self.security_sa2, width=44)
        self.security_sa2_entry.grid(row=4, column=1, sticky="w")
        self.update_security_buttons()
        self.security_constants = tk.StringVar()
        ttk.Label(security, textvariable=self.security_constants, wraplength=820, justify="left").pack(
            anchor="w", pady=(8, 0))
        self.security_preset_bar = ttk.Frame(security)
        self.security_preset_bar.pack(fill="x", pady=(4, 0))
        security_grid.columnconfigure(1, weight=1)
        self.security_auto_key = False
        self.security_status = tk.StringVar(value="Security access not requested.")
        ttk.Label(security, textvariable=self.security_status, wraplength=820).pack(
            anchor="w", pady=(8, 0))
        self.security_algorithm_changed()
        ttk.Label(security, wraplength=820, justify="left", text=(
            "VW KWP2000 SecurityAccess (0x27). Unlock requests the seed and immediately "
            "sends the computed key (seed + addend, or the SA2 algorithm "
            "calculated with the entered SA2 hex-string), so the seed cannot time "
            "out waiting for a second button press. An all-zero seed means the level is "
            "already unlocked and no key is sent."
        )).pack(anchor="w", pady=(8, 0))
        self.live_action_widgets.append(self.unlock_button)

    def _build_four_cards(self, parent, title):
        box = ttk.LabelFrame(parent, text=title, padding=(6, 8))
        box.pack(fill="x", pady=(6, 6))
        values, captions = [], []
        for index in range(4):
            box.columnconfigure(index, weight=1, uniform="diag_cells")
            val = ttk.Label(
                box, text="\N{EM DASH}", anchor="center", relief="groove",
                padding=(4, 6), font=("TkDefaultFont", 13, "bold"),
            )
            val.grid(row=0, column=index, padx=4, sticky="ew")
            cap = ttk.Label(box, text=f"Field {index + 1}", anchor="n", justify="center", wraplength=140)
            cap.grid(row=1, column=index, padx=4, pady=(4, 0), sticky="new")
            values.append(val)
            captions.append(cap)
        return values, captions

    def _build_adaptation_tab(self, adaptation):
        split = ttk.Panedwindow(adaptation, orient="horizontal")
        split.pack(fill="both", expand=True)

        left = ttk.Frame(split)
        split.add(left, weight=2)
        ttk.Label(left, text="Adaptation channels (LBL & custom)").pack(anchor="w", pady=(0, 4))
        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        self.adapt_list = ttk.Treeview(
            list_frame, columns=("title", "value"), show="tree headings", height=10,
        )
        self.adapt_list.heading("#0", text="Ch")
        self.adapt_list.column("#0", width=54, stretch=False)
        self.adapt_list.heading("title", text="Description")
        self.adapt_list.column("title", width=190, minwidth=100)
        self.adapt_list.heading("value", text="Value")
        self.adapt_list.column("value", width=72, minwidth=55)
        adapt_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.adapt_list.yview)
        self.adapt_list.configure(yscrollcommand=adapt_scroll.set)
        adapt_scroll.pack(side="right", fill="y")
        self.adapt_list.pack(side="left", fill="both", expand=True)
        self.adapt_list.bind("<<TreeviewSelect>>", self.select_adaptation_row)

        right = ttk.Frame(split, padding=(8, 0, 0, 0))
        split.add(right, weight=4)
        bar = ttk.Frame(right)
        bar.pack(fill="x")
        ttk.Label(bar, text="Channel (0-255):").pack(side="left")
        self.adapt_channel_var = tk.StringVar(value="2")
        self.adapt_spin = ttk.Spinbox(
            bar, from_=0, to=255, textvariable=self.adapt_channel_var, width=6,
            command=self.refresh_adaptation_notes,
        )
        self.adapt_spin.pack(side="left", padx=(4, 6))
        self.adapt_spin.bind("<Return>", lambda _e: self.read_adaptation())
        self.adapt_spin.bind("<FocusOut>", lambda _e: self.refresh_adaptation_notes())
        self.adapt_read_button = ttk.Button(bar, text="Read Channel", command=self.read_adaptation)
        self.adapt_read_button.pack(side="left", padx=(0, 6))
        self.adapt_exit_button = ttk.Button(bar, text="Exit Adaptation (32 B8)", command=self.exit_adaptation)
        self.adapt_exit_button.pack(side="right")

        state_box = ttk.LabelFrame(right, text="Channel Readout (0x31 0xBA 01 03)", padding=8)
        state_box.pack(fill="x", pady=(6, 0))
        self.adapt_stored_var = tk.StringVar(value="\N{EM DASH}")
        self.adapt_status_var = tk.StringVar(
            value="Select or enter an adaptation channel (0-255) and click Read Channel."
        )
        ttk.Label(state_box, text="Current / Tested value:").grid(row=0, column=0, sticky="w")
        ttk.Label(
            state_box, textvariable=self.adapt_stored_var, font=("TkDefaultFont", 13, "bold"),
        ).grid(row=0, column=1, sticky="w", padx=(8, 16))
        ttk.Label(state_box, textvariable=self.adapt_status_var, wraplength=480).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(4, 0),
        )

        self.adapt_cards, self.adapt_captions = self._build_four_cards(
            right, "Channel Live Fields (optional 0x04 measurement triples)",
        )

        write_box = ttk.LabelFrame(right, text="Test & Save Adaptation Value (0x31 B9 / BB 01 03)", padding=8)
        write_box.pack(fill="x")
        ttk.Label(write_box, text="New value (0-65535):").grid(row=0, column=0, sticky="w")
        self.adapt_new_var = tk.StringVar()
        self.adapt_new_entry = ttk.Entry(write_box, textvariable=self.adapt_new_var, width=14)
        self.adapt_new_entry.grid(row=0, column=1, sticky="w", padx=(6, 10))
        self.adapt_test_button = ttk.Button(
            write_box, text="Test Value (31 B9)", command=self.test_adaptation,
        )
        self.adapt_test_button.grid(row=0, column=2, padx=(0, 6))
        self.adapt_save_button = ttk.Button(
            write_box, text="Save Value (31 BB)...", command=self.save_adaptation,
        )
        self.adapt_save_button.grid(row=0, column=3)
        wsc_row = ttk.Frame(write_box)
        wsc_row.grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(wsc_row, text="Save WSC / Importer / Equipment:").pack(side="left")
        ttk.Entry(wsc_row, textvariable=self.wsc_var, width=8).pack(side="left", padx=(6, 4))
        ttk.Entry(wsc_row, textvariable=self.importer_var, width=5).pack(side="left", padx=(0, 4))
        ttk.Entry(wsc_row, textvariable=self.equipment_var, width=8).pack(side="left")

        notes_box = ttk.LabelFrame(right, text="LBL Channel Documentation", padding=4)
        notes_box.pack(fill="both", expand=True, pady=(6, 0))
        self.adapt_notes = ScrolledText(notes_box, height=5, padx=6, pady=4, wrap="word", state="disabled")
        self.adapt_notes.pack(fill="both", expand=True)

        self.live_action_widgets.extend((
            self.adapt_read_button, self.adapt_test_button,
            self.adapt_save_button, self.adapt_exit_button,
        ))

    def _build_basic_settings_tab(self, basic_settings):
        split = ttk.Panedwindow(basic_settings, orient="horizontal")
        split.pack(fill="both", expand=True)

        left = ttk.Frame(split)
        split.add(left, weight=2)
        ttk.Label(left, text="Basic setting groups (LBL Bxxx & custom)").pack(anchor="w", pady=(0, 4))
        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        self.basic_list = ttk.Treeview(
            list_frame, columns=("title", "status"), show="tree headings", height=10,
        )
        self.basic_list.heading("#0", text="Grp")
        self.basic_list.column("#0", width=54, stretch=False)
        self.basic_list.heading("title", text="Basic Setting")
        self.basic_list.column("title", width=190, minwidth=100)
        self.basic_list.heading("status", text="State")
        self.basic_list.column("status", width=72, minwidth=55)
        basic_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.basic_list.yview)
        self.basic_list.configure(yscrollcommand=basic_scroll.set)
        basic_scroll.pack(side="right", fill="y")
        self.basic_list.pack(side="left", fill="both", expand=True)
        self.basic_list.bind("<<TreeviewSelect>>", self.select_basic_row)

        right = ttk.Frame(split, padding=(8, 0, 0, 0))
        split.add(right, weight=4)
        bar = ttk.Frame(right)
        bar.pack(fill="x")
        ttk.Label(bar, text="Group (0-255):").pack(side="left")
        self.basic_group_var = tk.StringVar(value="1")
        self.basic_spin = ttk.Spinbox(
            bar, from_=0, to=255, textvariable=self.basic_group_var, width=6,
            command=self.refresh_basic_notes,
        )
        self.basic_spin.pack(side="left", padx=(4, 6))
        self.basic_spin.bind("<Return>", lambda _e: self.read_basic_setting())
        self.basic_spin.bind("<FocusOut>", lambda _e: self.refresh_basic_notes())
        self.basic_start_button = ttk.Button(
            bar, text="Start / Read (31 B8+BA)", command=self.read_basic_setting,
        )
        self.basic_start_button.pack(side="left", padx=(0, 6))
        self.basic_poll_button = ttk.Button(
            bar, text="Poll live", command=self.toggle_basic_polling,
        )
        self.basic_poll_button.pack(side="left", padx=(0, 6))
        self.basic_stop_button = ttk.Button(
            bar, text="Stop (32 B8)", command=self.stop_basic_setting,
        )
        self.basic_stop_button.pack(side="right")

        step_bar = ttk.LabelFrame(right, text="Activation & Write Controls (0x31 B9 / BB 00 <grp>)", padding=6)
        step_bar.pack(fill="x", pady=(6, 0))
        self.basic_step_button = ttk.Button(
            step_bar, text="ON / OFF / Next (31 B9)", command=self.step_basic_setting,
        )
        self.basic_step_button.pack(side="left")
        ttk.Label(step_bar, text="Optional write bytes (hex):").pack(side="left", padx=(12, 4))
        self.basic_param_var = tk.StringVar()
        ttk.Entry(step_bar, textvariable=self.basic_param_var, width=16).pack(side="left")
        self.basic_write_button = ttk.Button(
            step_bar, text="Write / Save (31 BB)", command=self.write_basic_setting,
        )
        self.basic_write_button.pack(side="left", padx=(6, 0))

        self.basic_status_var = tk.StringVar(
            value="Select or enter a basic setting group (0-255) and click Start / Read."
        )
        ttk.Label(right, textvariable=self.basic_status_var, wraplength=560).pack(anchor="w", pady=(6, 0))

        self.basic_cards, self.basic_captions = self._build_four_cards(
            right, "Basic Setting Readings (0x31 0xBA 00 <grp>)",
        )

        notes_box = ttk.LabelFrame(right, text="LBL Specifications & Notes", padding=4)
        notes_box.pack(fill="both", expand=True)
        self.basic_notes = ScrolledText(notes_box, height=5, padx=6, pady=4, wrap="word", state="disabled")
        self.basic_notes.pack(fill="both", expand=True)

        self.live_action_widgets.extend((
            self.basic_start_button, self.basic_poll_button,
            self.basic_step_button, self.basic_write_button, self.basic_stop_button,
        ))

    def _build_output_tests_tab(self, output_tests):
        split = ttk.Panedwindow(output_tests, orient="horizontal")
        split.add_left = ttk.Frame(split)
        split.pack(fill="both", expand=True)

        left = split.add_left
        split.add(left, weight=2)
        ttk.Label(left, text="LBL output test components (Txxxx)").pack(anchor="w", pady=(0, 4))
        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        self.output_list = ttk.Treeview(
            list_frame, columns=("hex", "name"), show="tree headings", height=10,
        )
        self.output_list.heading("#0", text="Code")
        self.output_list.column("#0", width=64, stretch=False)
        self.output_list.heading("hex", text="Hex")
        self.output_list.column("hex", width=68, stretch=False)
        self.output_list.heading("name", text="Actuator / Component")
        self.output_list.column("name", width=210, minwidth=110)
        out_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.output_list.yview)
        self.output_list.configure(yscrollcommand=out_scroll.set)
        out_scroll.pack(side="right", fill="y")
        self.output_list.pack(side="left", fill="both", expand=True)
        self.output_list.bind("<<TreeviewSelect>>", self.select_output_row)

        right = ttk.Frame(split, padding=(8, 0, 0, 0))
        split.add(right, weight=3)
        seq_box = ttk.LabelFrame(right, text="Sequential Output Test (0x31 B8 / B9 / BA 01 02)", padding=8)
        seq_box.pack(fill="x")
        row0 = ttk.Frame(seq_box)
        row0.pack(fill="x")
        self.output_start_button = ttk.Button(
            row0, text="Start Output Test (31 B8)", command=self.start_output_test,
        )
        self.output_start_button.pack(side="left")
        self.output_activate_button = ttk.Button(
            row0, text="Activate / Next (31 B9)", command=self.activate_output_test,
        )
        self.output_activate_button.pack(side="left", padx=6)
        self.output_read_button = ttk.Button(
            row0, text="Read Status (31 BA)", command=self.read_output_test,
        )
        self.output_read_button.pack(side="left")
        self.output_poll_button = ttk.Button(
            row0, text="Auto-poll", command=self.toggle_output_polling,
        )
        self.output_poll_button.pack(side="left", padx=6)
        self.output_stop_button = ttk.Button(
            row0, text="Stop (32 B8)", command=self.stop_output_test,
        )
        self.output_stop_button.pack(side="right")
        ttk.Label(
            seq_box, wraplength=540, justify="left",
            text="Each actuator uses a 2-press cycle on Activate / Next: 1st press activates, 2nd advances (0x04AB = End).",
        ).pack(anchor="w", pady=(6, 0))

        sel_box = ttk.LabelFrame(right, text="Selective Component Activation (0x31 0xB8 01 07 <code>)", padding=8)
        sel_box.pack(fill="x", pady=(6, 0))
        ttk.Label(sel_box, text="Component code (dec or 0xhex):").pack(side="left")
        self.output_code_var = tk.StringVar()
        ttk.Entry(sel_box, textvariable=self.output_code_var, width=12).pack(side="left", padx=6)
        self.output_selective_button = ttk.Button(
            sel_box, text="Activate Code", command=self.activate_selected_output_test,
        )
        self.output_selective_button.pack(side="left")

        active_box = ttk.LabelFrame(right, text="Current Output Test State", padding=8)
        active_box.pack(fill="x", pady=(6, 0))
        self.output_current_var = tk.StringVar(value="Inactive")
        self.output_detail_var = tk.StringVar(
            value="Click Start Output Test to enter routine 01 02, then Activate / Next to step actuators."
        )
        self.output_raw_var = tk.StringVar()
        ttk.Label(
            active_box, textvariable=self.output_current_var, font=("TkDefaultFont", 13, "bold"),
        ).pack(anchor="w")
        ttk.Label(active_box, textvariable=self.output_detail_var, wraplength=540).pack(
            anchor="w", pady=(4, 4),
        )
        raw_row = ttk.Frame(active_box)
        raw_row.pack(fill="x")
        ttk.Label(raw_row, text="Last reply (hex):").pack(side="left", padx=(0, 6))
        ttk.Entry(raw_row, textvariable=self.output_raw_var, state="readonly").pack(
            side="left", fill="x", expand=True,
        )

        self.output_cards, self.output_captions = self._build_four_cards(
            right, "Actuator Measurement Cells (when reported by ECU)",
        )
        self.live_action_widgets.extend((
            self.output_start_button, self.output_activate_button, self.output_read_button,
            self.output_poll_button, self.output_selective_button, self.output_stop_button,
        ))

    def parse_target_ecu(self):
        text = self.ecu.get().strip()
        try:
            address, separator, label = text.partition(" - ")
            ecu = int(address if separator and label and len(address) == 2 else text, 16)
            if not 0 <= ecu <= 255:
                raise ValueError
        except ValueError:
            raise ValueError("Enter an ECU address in hexadecimal (00-FF).") from None
        return ecu, text

    def target_workshop_address(self, ecu):
        for tp2, workshop in DEFAULT_MODULES:
            if tp2 == ecu:
                return workshop
        return None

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

    def cancel_all_timers(self):
        self.cancel_poll_timer()
        if self.basic_poll_timer is not None:
            self.root.after_cancel(self.basic_poll_timer)
            self.basic_poll_timer = None
        if self.output_poll_timer is not None:
            self.root.after_cancel(self.output_poll_timer)
            self.output_poll_timer = None
        if self.coding_timer is not None:
            self.root.after_cancel(self.coding_timer)
            self.coding_timer = None

    def reset_routine_state(self):
        self.sequence.clear()
        self.pending_allow_nrcs = ()
        self.active_routine = None
        self.adaptation_selected_channel = None
        self.adaptation_tested_value = None
        if self.basic_poll_timer is not None:
            self.root.after_cancel(self.basic_poll_timer)
            self.basic_poll_timer = None
        if self.output_poll_timer is not None:
            self.root.after_cancel(self.output_poll_timer)
            self.output_poll_timer = None
        self.basic_polling = self.output_polling = False

    def reset_identity(self):
        if self.coding_timer is not None:
            self.root.after_cancel(self.coding_timer)
            self.coding_timer = None
        self.reset_routine_state()
        self.gateway_revision = None
        self.gateway_coding_error = ""
        self.ecu_sw_bytes = None
        self.ecu_coding_marker = None
        self.identity.set("Not read")
        self.id_details.set("")
        self.software_id.set("")
        self.revision_id.set("")
        self.workshop.set("")
        self.id_note.set("")
        self.hardware_id.set("")
        self.active_session.set("Active: 0x89 (connect default)")
        self.reset_security()
        self.show_submodules([], "Submodules not read.")
        self.set_coding("")
        self.clear_dtc_results()
        self.reset_adaptation_view()
        self.reset_basic_view()
        self.reset_output_view()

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

    def set_wsc_inputs(self, wsc, importer, equipment):
        self._syncing_coding = True
        try:
            self.wsc_var.set(str(wsc))
            self.importer_var.set(str(importer))
            self.equipment_var.set(str(equipment))
        finally:
            self._syncing_coding = False
        self.update_coding_pdu_preview()

    def packed_wsc_bytes(self):
        fields = (
            ("WSC", self.wsc_var.get().strip()),
            ("Importer", self.importer_var.get().strip()),
            ("Equipment", self.equipment_var.get().strip()),
        )
        parsed = []
        for label, text in fields:
            if not text.isascii() or not text.isdecimal():
                raise ValueError(f"Enter {label} as a decimal integer.")
            parsed.append(int(text))
        return pack_workshop_id(*parsed)

    def coding_writable(self):
        if self.ecu_sw_bytes is None or len(self.ecu_sw_bytes) != 4:
            return False
        if not self.coding or self.coding_ecu != self.ecu.get().strip():
            return False
        return self.ecu_coding_marker == 0x03 or (
            self.ecu_coding_marker == 0x10 and bool(self.gateway_revision)
        )

    def reset_coding_inputs(self):
        self._syncing_coding = True
        try:
            self.new_coding.set(self.coding)
        finally:
            self._syncing_coding = False
        self.sync_coding_helper_from_entry()
        self.update_coding_pdu_preview()
        self.show_coding()

    def parse_coding_record_from_ui(self):
        if not self.coding_writable():
            raise ValueError("Read ECU ID on a supported coding ECU first.")
        wsc_bytes = self.packed_wsc_bytes()
        raw_text = self.new_coding.get().strip().replace(" ", "")
        if not raw_text:
            raise ValueError("Enter the new coding value.")
        if self.ecu_coding_marker == 0x10:
            try:
                coding_bytes = bytes.fromhex(raw_text)
            except ValueError:
                raise ValueError("Enter long coding as even-length hexadecimal bytes.") from None
            expected_len = len(bytes.fromhex(self.coding))
            if len(coding_bytes) != expected_len:
                raise ValueError(f"Long coding must remain {expected_len} bytes ({expected_len * 2} hex digits).")
            return long_coding_record(coding_bytes, self.ecu_sw_bytes, wsc_bytes), coding_bytes.hex().upper()
        if raw_text.lower().startswith("0x"):
            try:
                value = int(raw_text[2:], 16)
            except ValueError:
                raise ValueError("Invalid hexadecimal short coding.") from None
        elif raw_text.isascii() and raw_text.isdecimal():
            value = int(raw_text)
        else:
            raise ValueError("Enter short coding as a decimal number (0 to 16777215) or 0x hex.")
        record = short_coding_record(value, self.ecu_sw_bytes, wsc_bytes)
        return record, f"{value:07d}"

    def update_coding_pdu_preview(self):
        if not self.coding_writable():
            self.coding_pdu_preview.set("")
            return
        try:
            record, _ = self.parse_coding_record_from_ui()
        except ValueError as error:
            self.coding_pdu_preview.set(f"Invalid: {error}")
        else:
            self.coding_pdu_preview.set(bytes((WRITE_LOCAL_DATA, CODING_LOCAL_ID, *record)).hex(" ").upper())

    def _on_coding_inputs_changed(self, *_args):
        if self._syncing_coding:
            return
        self.sync_coding_helper_from_entry()
        self.update_coding_pdu_preview()
        if self.coding:
            self.show_coding()

    def rebuild_coding_helper(self):
        for child in self.coding_helper_frame.winfo_children():
            child.destroy()
        self.coding_section_controls.clear()
        if self.gateway_revision or not self.coding_labels:
            note = (
                "Long-coding bit descriptions (LC) are shown in the reference pane when present."
                if self.gateway_revision else
                "Load an LBL file with Cxx short-coding definitions for interactive option selectors."
            )
            ttk.Label(self.coding_helper_frame, text=note, wraplength=340, justify="left").pack(
                anchor="w", padx=4, pady=4,
            )
            return

        sections = parse_coding_sections(self.coding_labels)
        if not sections:
            ttk.Label(
                self.coding_helper_frame,
                text="No interactive short-coding masks found in this LBL.",
                wraplength=340,
            ).pack(anchor="w", padx=4, pady=4)
            return

        for section in sections:
            box = ttk.LabelFrame(
                self.coding_helper_frame, text=f"{section.mask}: {section.name}", padding=4,
            )
            box.pack(fill="x", padx=2, pady=3)
            if section.choices and not section.flags:
                var = tk.StringVar()
                items = [f"{num} = {desc}" for num, desc in section.choices]
                combo = ttk.Combobox(box, textvariable=var, values=items, state="readonly")
                combo.pack(fill="x")
                combo.bind(
                    "<<ComboboxSelected>>",
                    lambda _e, sec=section, v=var: self._apply_choice_section(sec, v, None),
                )
                self.coding_section_controls.append(("choice", section, var, None))
            elif section.choices and len(section.flags) == 1:
                choice_var = tk.StringVar()
                flag_val, flag_text = section.flags[0]
                flag_var = tk.BooleanVar()
                items = [f"{num} = {desc}" for num, desc in section.choices]
                combo = ttk.Combobox(box, textvariable=choice_var, values=items, state="readonly")
                combo.pack(fill="x")
                chk = ttk.Checkbutton(
                    box, text=f"+{flag_val}: {flag_text}", variable=flag_var,
                    command=lambda sec=section, cv=choice_var, fv=flag_var: self._apply_choice_section(sec, cv, (flag_val, fv)),
                )
                chk.pack(anchor="w", pady=(2, 0))
                combo.bind(
                    "<<ComboboxSelected>>",
                    lambda _e, sec=section, cv=choice_var, fv=flag_var, fval=flag_val: self._apply_choice_section(sec, cv, (fval, fv)),
                )
                self.coding_section_controls.append(("choice_flag", section, choice_var, (flag_val, flag_var)))
            elif not section.choices and section.flags and all(b & (b - 1) == 0 for b, _ in section.flags):
                flag_vars = []
                for bit, desc in section.flags:
                    fvar = tk.BooleanVar()
                    ttk.Checkbutton(
                        box, text=f"+{bit}: {desc}", variable=fvar,
                        command=lambda sec=section, fvs=flag_vars: self._apply_bitflag_section(sec, fvs),
                    ).pack(anchor="w")
                    flag_vars.append((bit, fvar))
                self.coding_section_controls.append(("flags", section, flag_vars, None))
        self.sync_coding_helper_from_entry()

    def _current_draft_coding_digits(self):
        raw = self.new_coding.get().strip() or self.coding
        if raw.isascii() and raw.isdecimal():
            return f"{int(raw):07d}"
        return ""

    def _apply_choice_section(self, section, choice_var, flag_pair):
        if self._syncing_coding:
            return
        digits = self._current_draft_coding_digits()
        if not digits:
            return
        head, _, _ = choice_var.get().partition(" = ")
        if not head.isdecimal():
            return
        value = int(head)
        if flag_pair is not None and flag_pair[1].get():
            value += flag_pair[0]
        try:
            updated = replace_coding_digits(digits, section.mask, value)
        except ValueError:
            return
        self._syncing_coding = True
        try:
            self.new_coding.set(updated)
        finally:
            self._syncing_coding = False
        self.update_coding_pdu_preview()
        self.show_coding()

    def _apply_bitflag_section(self, section, flag_vars):
        if self._syncing_coding:
            return
        digits = self._current_draft_coding_digits()
        if not digits:
            return
        extracted = extract_coding_digits(digits, section.mask)
        current_val = int(extracted) if extracted.isdecimal() else 0
        known_mask = 0
        selected_mask = 0
        for bit, fvar in flag_vars:
            known_mask |= bit
            if fvar.get():
                selected_mask |= bit
        new_val = (current_val & ~known_mask) | selected_mask
        try:
            updated = replace_coding_digits(digits, section.mask, new_val)
        except ValueError:
            return
        self._syncing_coding = True
        try:
            self.new_coding.set(updated)
        finally:
            self._syncing_coding = False
        self.update_coding_pdu_preview()
        self.show_coding()

    def sync_coding_helper_from_entry(self):
        digits = self._current_draft_coding_digits()
        if not digits or not self.coding_section_controls:
            return
        self._syncing_coding = True
        try:
            for kind, section, primary, secondary in self.coding_section_controls:
                part = extract_coding_digits(digits, section.mask)
                if not part.isdecimal():
                    continue
                val = int(part)
                choices = dict(section.choices)
                if kind == "choice":
                    primary.set(f"{val} = {choices[val]}" if val in choices else "")
                elif kind == "choice_flag":
                    flag_val, flag_var = secondary
                    if val in choices:
                        primary.set(f"{val} = {choices[val]}")
                        flag_var.set(False)
                    elif (val - flag_val) in choices:
                        primary.set(f"{val - flag_val} = {choices[val - flag_val]}")
                        flag_var.set(True)
                    else:
                        primary.set("")
                        flag_var.set(False)
                elif kind == "flags":
                    for bit, fvar in primary:
                        fvar.set(bool(val & bit))
        finally:
            self._syncing_coding = False

    def set_coding(self, coding):
        self.coding = coding
        self.coding_ecu = self.ecu.get().strip() if coding else ""
        self._syncing_coding = True
        try:
            self.new_coding.set(coding)
        finally:
            self._syncing_coding = False
        if self.coding_writable():
            self.coding_status.set("Ready to edit or write coding (0x3B 0x9A).")
        elif coding:
            self.coding_status.set("Read-only coding record.")
        else:
            self.coding_status.set("Read ECU ID before writing coding.")
        self.rebuild_coding_helper()
        self.update_coding_pdu_preview()
        self.show_coding()
        self.update_controls()

    def show_coding(self):
        if not self.coding or not self.coding_ecu == self.ecu.get().strip() == self.label_ecu:
            self.coding_title.set("Coding not available")
            text = "Read ECU ID for the selected ECU to view or write its coding."
        elif self.gateway_revision:
            self.coding_title.set(f"Long coding: {self.coding}")
            rows = [f"Byte {index}:  {byte:02X}    {byte:08b}"
                    for index, byte in enumerate(bytes.fromhex(self.coding))]
            text = f"Long coding: {self.coding}\n\nHex and binary (bits 7 to 0)\n" + "\n".join(rows)
            if self.long_coding_labels:
                lc_decoded = decode_long_coding(self.coding, self.long_coding_labels)
                if lc_decoded:
                    text += "\n\nLBL long-coding matches:\n" + "\n".join(lc_decoded)
        elif self.coding_labels:
            self.coding_title.set(f"Short coding: {self.coding}")
            decoded = decode_coding(self.coding, self.coding_labels)
            summary = "\n".join(decoded) or "No supported short-coding masks found in this LBL."
            proposed = self._current_draft_coding_digits()
            proposal_block = ""
            if proposed and proposed != self.coding:
                prop_decoded = decode_coding(proposed, self.coding_labels)
                if prop_decoded:
                    proposal_block = f"\n\nProposed coding ({proposed}):\n" + "\n".join(prop_decoded)
            label_name = self.label_path.name if self.label_path else "Loaded LBL"
            text = f"{label_name}\n\n{summary}{proposal_block}\n\nLBL reference:\n" + "\n".join(self.coding_labels)
        else:
            self.coding_title.set(f"Short coding: {self.coding}")
            text = "No short-coding definitions loaded. Use Load LBL... with the matching ECU label file."
        self.coding_report.configure(state="normal")
        self.coding_report.delete("1.0", "end")
        self.coding_report.insert("1.0", text)
        self.coding_report.configure(state="disabled")

    def write_coding(self):
        try:
            record, formatted_coding = self.parse_coding_record_from_ui()
            wsc, importer, equipment = unpack_workshop_id(record[:6])
        except ValueError as error:
            self.coding_status.set(str(error))
            self.status.set(str(error))
            return
        pdu_hex = bytes((WRITE_LOCAL_DATA, CODING_LOCAL_ID, *record)).hex(" ").upper()
        if not messagebox.askyesno(
            "Write ECU Coding",
            f"Write variant coding to ECU {self.ecu.get().strip()}?\n\n"
            f"Current coding: {self.coding}\n"
            f"New coding:     {formatted_coding}\n"
            f"WSC / Importer / Equipment: {wsc:05d} {importer:03d} {equipment:05d}\n"
            f"KWP request:    {pdu_hex}",
            default=messagebox.NO,
            parent=self.root,
        ):
            return
        self.reset_routine_state()
        if self.send(WRITE_LOCAL_DATA, CODING_LOCAL_ID, *record):
            self.coding_status.set("Writing coding (3B 9A)...")

    def reverify_coding(self):
        self.coding_timer = None
        if self.ready and self.pending is None and not self.any_polling():
            self.read_id()

    def change_session(self):
        try:
            session = parse_session_id(self.session.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        self.reset_routine_state()
        if self.send(START_SESSION, session):
            self.status.set(f"Switching diagnostic session to 0x{session:02X}...")

    def stop_session(self):
        self.reset_routine_state()
        if self.send(STOP_SESSION):
            self.status.set("Stopping diagnostic session (0x20)...")

    def select_profile(self, part=None):
        self.label_ecu = self.ecu.get().strip()
        self.label_part = part
        key = (self.label_ecu, part)
        if part is not None:
            unassigned = self.manual_profiles.pop((self.label_ecu, None), None)
            if unassigned is not None:
                self.manual_profiles[key] = unassigned
        stored = self.manual_profiles.get(key)
        if stored is not None:
            self.apply_profile(*stored, manual=True)
            return

        self.apply_profile(None, LabelProfile())
        if part is not None:
            workshop = self.target_workshop_address(self.last_ecu) if self.last_ecu is not None else None
            try:
                path = find_label_file(part, LABEL_DIRS, workshop=workshop)
            except OSError as error:
                self.label_status.set(f"LBL lookup failed: {error}")
                return
            if path is None:
                self.label_status.set(f"No matching LBL for {part}. Use Load LBL...")
            else:
                self.load_profile(path, manual=False)

    def apply_profile(self, path, profile_or_labels, coding=None, security=None, *, manual=False):
        if isinstance(profile_or_labels, LabelProfile):
            profile = profile_or_labels
        else:
            profile = LabelProfile(
                blocks=dict(profile_or_labels),
                coding=list(coding or []),
                security=list(security or []),
            )
        self.label_path = path
        self.profile = profile
        self.labels = profile.blocks
        self.basic_labels = profile.basic_settings
        self.adaptation_labels = profile.adaptations
        self.coding_labels = profile.coding
        self.long_coding_labels = profile.long_coding
        self.security_labels = profile.security
        self.login_labels = profile.login
        self.output_test_labels = profile.output_tests
        if path is None:
            self.label_status.set("Read ECU ID to match an LBL")
        else:
            counts = []
            if self.labels:
                counts.append(f"{len(self.labels)} MB")
            if self.adaptation_labels:
                counts.append(f"{len(self.adaptation_labels)} Adapt")
            if self.basic_labels:
                counts.append(f"{len(self.basic_labels)} Basic")
            if self.output_test_labels:
                counts.append(f"{len(self.output_test_labels)} OutTest")
            if self.coding_labels or self.long_coding_labels:
                counts.append("Coding")
            detail = f" ({', '.join(counts)})" if counts else ""
            self.label_status.set(f"{'Manual' if manual else 'Matched'}: {path.name}{detail}")
        self.rebuild_coding_helper()
        self.show_coding()
        self.show_security_constants()
        self.populate_adaptations()
        self.populate_basic_settings()
        self.populate_output_tests()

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
                    text += "\n" + notes.replace("\\n", "\n")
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
            profile = load_label_profile(path)
        except (OSError, UnicodeError, ValueError, csv.Error) as error:
            self.label_status.set(f"Could not load {path.name}: {error}")
            return False
        if manual:
            ecu = self.ecu.get().strip()
            if ecu != self.label_ecu:
                self.label_ecu, self.label_part = ecu, None
            self.manual_profiles[(ecu, self.label_part)] = (path, profile)
        self.apply_profile(path, profile, manual=manual)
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

    # --- Adaptation tab logic ---

    def reset_adaptation_view(self):
        self.adapt_stored_var.set("\N{EM DASH}")
        self.adapt_new_var.set("")
        self.adapt_status_var.set("Select or enter an adaptation channel (0-255) and click Read Channel.")
        for card in self.adapt_cards:
            card.configure(text="\N{EM DASH}")
        for iid in self.adapt_list.get_children():
            title = self.adapt_list.set(iid, "title")
            self.adapt_list.item(iid, values=(title, ""))
        self.refresh_adaptation_notes()

    def populate_adaptations(self):
        existing_vals = {
            int(iid): self.adapt_list.set(iid, "value")
            for iid in self.adapt_list.get_children() if iid.isdecimal()
        }
        self.adapt_list.delete(*self.adapt_list.get_children())
        channels = sorted(self.adaptation_labels.keys())
        for ch in channels:
            info = self.adaptation_labels[ch]
            self.adapt_list.insert(
                "", "end", iid=str(ch), text=f"{ch:03d}",
                values=(info.title or f"Channel {ch:03d}", existing_vals.get(ch, "")),
            )
        if channels and self.adapt_channel_var.get().strip() not in {str(c) for c in channels}:
            self.adapt_channel_var.set(str(channels[0]))
        self.refresh_adaptation_notes()

    def select_adaptation_row(self, _event=None):
        sel = self.adapt_list.selection()
        if sel and sel[0] != self.adapt_channel_var.get().strip():
            self.adapt_channel_var.set(sel[0])
            self.adapt_stored_var.set("\N{EM DASH}")
            self.adapt_new_var.set("")
            self.refresh_adaptation_notes()
        elif sel:
            self.refresh_adaptation_notes()

    def parse_adaptation_channel(self):
        text = self.adapt_channel_var.get().strip()
        if text.lower().startswith("0x"):
            try:
                ch = int(text[2:], 16)
            except ValueError:
                raise ValueError("Enter adaptation channel from 0 to 255.") from None
        elif text.isascii() and text.isdecimal():
            ch = int(text)
        else:
            raise ValueError("Enter adaptation channel from 0 to 255.")
        if not 0 <= ch <= 255:
            raise ValueError("Enter adaptation channel from 0 to 255.")
        return ch

    def parse_u16_value(self, text, label="value"):
        text = text.strip()
        if not text:
            raise ValueError(f"Enter a {label} from 0 to 65535.")
        if text.lower().startswith("0x"):
            try:
                val = int(text[2:], 16)
            except ValueError:
                raise ValueError(f"Invalid hexadecimal {label}.") from None
        elif text.isascii() and text.isdecimal():
            val = int(text)
        else:
            raise ValueError(f"Enter {label} from 0 to 65535 (or 0x hex).")
        if not 0 <= val <= 0xFFFF:
            raise ValueError(f"{label.capitalize()} must be from 0 to 65535.")
        return val

    def refresh_adaptation_notes(self):
        try:
            ch = self.parse_adaptation_channel()
        except ValueError:
            ch = None
        info = self.adaptation_labels.get(ch) if ch is not None else None
        for idx in range(4):
            name, notes = info.fields.get(idx + 1, ("", "")) if info else ("", "")
            caption = name or f"Field {idx + 1}"
            if notes:
                caption += "\n" + notes.replace("\\n", "\n")
            self.adapt_captions[idx].configure(text=caption)
        if info:
            lines = []
            if info.title:
                lines.append(f"Channel {ch:03d}: {info.title}")
            if info.notes:
                lines.extend(info.notes)
            doc_text = "\n".join(lines) or f"Channel {ch:03d} (no additional LBL notes)."
        elif ch is not None:
            doc_text = f"Channel {ch:03d}: No LBL adaptation notes loaded."
        else:
            doc_text = "Enter a valid channel number (0-255)."
        self.adapt_notes.configure(state="normal")
        self.adapt_notes.delete("1.0", "end")
        self.adapt_notes.insert("1.0", doc_text)
        self.adapt_notes.configure(state="disabled")

    def _adaptation_enter_steps(self, ecu, ch, *, force_reenter=False):
        if not force_reenter and self.active_routine == ("adaptation", ecu) and self.adaptation_selected_channel == ch:
            return []
        return [
            ((START_ROUTINE, ROUTINE_ENTER, 0x00, 0x00), (0x12, 0x22), "Resetting routine state..."),
            ((START_ROUTINE, ROUTINE_ENTER, *ADAPTATION_SUB), (), "Entering adaptation mode..."),
            ((START_ROUTINE, ROUTINE_READ, *ADAPTATION_SUB), (0x22,), "Checking adaptation readiness..."),
            ((START_ROUTINE, ROUTINE_STEP, *ADAPTATION_SUB, ch), (), f"Selecting adaptation channel {ch:03d}..."),
            ((START_ROUTINE, ROUTINE_READ, *ADAPTATION_SUB), (), f"Reading adaptation channel {ch:03d}..."),
        ]

    def read_adaptation(self):
        try:
            ecu, _ = self.parse_target_ecu()
            ch = self.parse_adaptation_channel()
        except ValueError as error:
            self.adapt_status_var.set(str(error))
            self.status.set(str(error))
            return
        self.adapt_new_var.set("")
        self.adaptation_tested_value = None
        self.refresh_adaptation_notes()
        steps = self._adaptation_enter_steps(ecu, ch, force_reenter=True)
        self.run_sequence(steps)

    def test_adaptation(self):
        try:
            ecu, _ = self.parse_target_ecu()
            ch = self.parse_adaptation_channel()
            val = self.parse_u16_value(self.adapt_new_var.get(), "test value")
        except ValueError as error:
            self.adapt_status_var.set(str(error))
            self.status.set(str(error))
            return
        hi, lo = (val >> 8) & 0xFF, val & 0xFF
        steps = self._adaptation_enter_steps(ecu, ch, force_reenter=False)
        steps.append(((START_ROUTINE, ROUTINE_STEP, *ADAPTATION_SUB, hi, lo), (), f"Testing value {val} on channel {ch:03d}..."))
        steps.append(((START_ROUTINE, ROUTINE_READ, *ADAPTATION_SUB), (), f"Reading back channel {ch:03d}..."))
        self.run_sequence(steps)

    def save_adaptation(self):
        try:
            ecu, _ = self.parse_target_ecu()
            ch = self.parse_adaptation_channel()
            val = self.parse_u16_value(self.adapt_new_var.get(), "adaptation value")
            wsc_bytes = self.packed_wsc_bytes()
            if wsc_bytes == b"\x00" * 6:
                raise ValueError("Enter a non-zero WSC / Importer / Equipment before saving.")
            wsc, importer, equipment = unpack_workshop_id(wsc_bytes)
        except ValueError as error:
            self.adapt_status_var.set(str(error))
            self.status.set(str(error))
            return
        title = self.adaptation_labels[ch].title if ch in self.adaptation_labels else ""
        ch_desc = f"{ch:03d}" + (f" ({title})" if title else "")
        if not messagebox.askyesno(
            "Save Adaptation Value",
            f"Save adaptation channel {ch_desc} on ECU {self.ecu.get().strip()}?\n\n"
            f"Current value: {self.adapt_stored_var.get()}\n"
            f"New value:     {val} (0x{val:04X})\n"
            f"WSC / Importer / Equipment: {wsc:05d} {importer:03d} {equipment:05d}",
            default=messagebox.NO,
            parent=self.root,
        ):
            return
        hi, lo = (val >> 8) & 0xFF, val & 0xFF
        steps = self._adaptation_enter_steps(ecu, ch, force_reenter=False)
        if steps or self.adaptation_tested_value != val:
            steps.append(((START_ROUTINE, ROUTINE_STEP, *ADAPTATION_SUB, hi, lo), (), f"Testing value {val} on channel {ch:03d}..."))
            steps.append(((START_ROUTINE, ROUTINE_READ, *ADAPTATION_SUB), (), f"Verifying test value on channel {ch:03d}..."))
        steps.append((
            (START_ROUTINE, ROUTINE_SAVE, *ADAPTATION_SUB, hi, lo, *wsc_bytes),
            (), f"Saving value {val} to channel {ch:03d}...",
        ))
        steps.append(((START_ROUTINE, ROUTINE_READ, *ADAPTATION_SUB), (), f"Confirming saved channel {ch:03d}..."))
        self.run_sequence(steps)

    def exit_adaptation(self):
        self.reset_routine_state()
        if self.send(STOP_ROUTINE, ROUTINE_ENTER, *ADAPTATION_SUB):
            self.adapt_status_var.set("Exiting adaptation mode (32 B8 01 03)...")

    # --- Basic settings tab logic ---

    def reset_basic_view(self):
        self.basic_status_var.set("Select or enter a basic setting group (0-255) and click Start / Read.")
        for card in self.basic_cards:
            card.configure(text="\N{EM DASH}")
        for iid in self.basic_list.get_children():
            title = self.basic_list.set(iid, "title")
            self.basic_list.item(iid, values=(title, ""))
        self.refresh_basic_notes()

    def populate_basic_settings(self):
        self.basic_list.delete(*self.basic_list.get_children())
        groups = sorted(self.basic_labels.keys())
        for grp in groups:
            info = self.basic_labels[grp]
            self.basic_list.insert(
                "", "end", iid=str(grp), text=f"{grp:03d}",
                values=(info.title or f"Group {grp:03d}", ""),
            )
        if groups and self.basic_group_var.get().strip() not in {str(g) for g in groups}:
            self.basic_group_var.set(str(groups[0]))
        self.refresh_basic_notes()

    def select_basic_row(self, _event=None):
        sel = self.basic_list.selection()
        if sel:
            self.basic_group_var.set(sel[0])
            self.refresh_basic_notes()

    def parse_basic_group(self):
        text = self.basic_group_var.get().strip()
        if text.lower().startswith("0x"):
            try:
                grp = int(text[2:], 16)
            except ValueError:
                raise ValueError("Enter basic setting group from 0 to 255.") from None
        elif text.isascii() and text.isdecimal():
            grp = int(text)
        else:
            raise ValueError("Enter basic setting group from 0 to 255.")
        if not 0 <= grp <= 255:
            raise ValueError("Enter basic setting group from 0 to 255.")
        return grp

    def parse_basic_params(self):
        raw = self.basic_param_var.get().strip()
        if not raw:
            return ()
        try:
            data = bytes.fromhex(raw.replace("0x", "").replace("0X", ""))
        except ValueError:
            raise ValueError("Optional basic setting write bytes must be valid hexadecimal (e.g. 01 00).") from None
        if len(data) > 240:
            raise ValueError("Basic setting parameter payload is too long.")
        return tuple(data)

    def refresh_basic_notes(self):
        try:
            grp = self.parse_basic_group()
        except ValueError:
            grp = None
        info = (self.basic_labels.get(grp) or self.labels.get(grp)) if grp is not None else None
        notes_lines = []
        if info and info.title:
            notes_lines.append(f"Group {grp:03d}: {info.title}")
        for idx in range(4):
            name, notes = info.fields.get(idx + 1, ("", "")) if info else ("", "")
            self.basic_captions[idx].configure(text=name or f"Field {idx + 1}")
            if notes:
                cleaned = notes.replace("\\n", "\n")
                notes_lines.append(f"[{idx + 1}] {name or f'Field {idx + 1}'}: {cleaned}")
        if info and info.notes:
            notes_lines.extend(info.notes)
        if not notes_lines:
            notes_lines.append(
                f"Group {grp:03d}: No LBL basic-setting definitions loaded."
                if grp is not None else "Enter a valid group (0-255)."
            )
        self.basic_notes.configure(state="normal")
        self.basic_notes.delete("1.0", "end")
        self.basic_notes.insert("1.0", "\n".join(notes_lines))
        self.basic_notes.configure(state="disabled")

    def _basic_enter_steps(self, ecu, grp):
        if self.active_routine == ("basic", ecu, grp):
            return []
        return [
            ((START_ROUTINE, ROUTINE_ENTER, 0x00, 0x00), (0x12, 0x22), "Resetting routine state..."),
            ((START_ROUTINE, ROUTINE_ENTER, 0x00, grp), (), f"Entering basic setting group {grp:03d}..."),
        ]

    def read_basic_setting(self):
        try:
            ecu, _ = self.parse_target_ecu()
            grp = self.parse_basic_group()
        except ValueError as error:
            self.basic_polling = False
            self.basic_status_var.set(str(error))
            self.status.set(str(error))
            self.update_controls()
            return
        self.refresh_basic_notes()
        steps = self._basic_enter_steps(ecu, grp)
        steps.append(((START_ROUTINE, ROUTINE_READ, 0x00, grp), (), f"Reading basic setting group {grp:03d}..."))
        self.run_sequence(steps)

    def toggle_basic_polling(self):
        if self.basic_polling:
            self.basic_polling = False
            if self.basic_poll_timer is not None:
                self.root.after_cancel(self.basic_poll_timer)
                self.basic_poll_timer = None
            self.status.set("Basic setting live polling paused.")
            self.update_controls()
            return
        self.basic_polling = True
        self.update_controls()
        self.read_basic_setting()

    def poll_basic_next(self):
        self.basic_poll_timer = None
        if not self.basic_polling or self.pending is not None:
            return
        self.read_basic_setting()

    def step_basic_setting(self):
        try:
            ecu, _ = self.parse_target_ecu()
            grp = self.parse_basic_group()
            params = self.parse_basic_params()
        except ValueError as error:
            self.basic_status_var.set(str(error))
            self.status.set(str(error))
            return
        steps = self._basic_enter_steps(ecu, grp)
        steps.append(((START_ROUTINE, ROUTINE_STEP, 0x00, grp, *params), (), f"Activating / stepping basic setting {grp:03d}..."))
        steps.append(((START_ROUTINE, ROUTINE_READ, 0x00, grp), (), f"Reading basic setting group {grp:03d}..."))
        self.run_sequence(steps)

    def write_basic_setting(self):
        try:
            ecu, _ = self.parse_target_ecu()
            grp = self.parse_basic_group()
            params = self.parse_basic_params()
        except ValueError as error:
            self.basic_status_var.set(str(error))
            self.status.set(str(error))
            return
        steps = self._basic_enter_steps(ecu, grp)
        steps.append(((START_ROUTINE, ROUTINE_SAVE, 0x00, grp, *params), (), f"Writing / saving basic setting {grp:03d}..."))
        steps.append(((START_ROUTINE, ROUTINE_READ, 0x00, grp), (), f"Reading basic setting group {grp:03d}..."))
        self.run_sequence(steps)

    def stop_basic_setting(self):
        try:
            grp = self.parse_basic_group()
        except ValueError:
            grp = self.active_routine[2] if self.active_routine and self.active_routine[0] == "basic" else 0
        self.reset_routine_state()
        if self.send(STOP_ROUTINE, ROUTINE_ENTER, 0x00, grp):
            self.basic_status_var.set(f"Stopping basic setting group {grp:03d} (32 B8)...")

    # --- Output tests tab logic ---

    def reset_output_view(self):
        self.output_active_code = None
        self.output_current_var.set("Inactive")
        self.output_detail_var.set(
            "Click Start Output Test to enter routine 01 02, then Activate / Next to step actuators."
        )
        self.output_raw_var.set("")
        for card in self.output_cards:
            card.configure(text="\N{EM DASH}")

    def populate_output_tests(self):
        self.output_list.delete(*self.output_list.get_children())
        for code, name in sorted(self.output_test_labels.items()):
            self.output_list.insert(
                "", "end", iid=str(code), text=f"T{code}",
                values=(f"0x{code:04X}", name),
            )

    def select_output_row(self, _event=None):
        sel = self.output_list.selection()
        if sel:
            self.output_code_var.set(sel[0])

    def _active_output_selector(self, ecu):
        if self.active_routine == ("output_selective", ecu):
            return SELECTIVE_OUTPUT_TEST_SUB
        return OUTPUT_TEST_SUB

    def _output_enter_steps(self, ecu, *, force_restart=False):
        if not force_restart and self.active_routine in (("output", ecu), ("output_selective", ecu)):
            return []
        return [
            ((START_ROUTINE, ROUTINE_ENTER, 0x00, 0x00), (0x12, 0x22), "Resetting routine state..."),
            ((START_ROUTINE, ROUTINE_ENTER, *OUTPUT_TEST_SUB), (), "Starting output test mode (31 B8 01 02)..."),
        ]

    def start_output_test(self):
        try:
            ecu, _ = self.parse_target_ecu()
        except ValueError as error:
            self.output_detail_var.set(str(error))
            self.status.set(str(error))
            return
        self.output_active_code = None
        steps = self._output_enter_steps(ecu, force_restart=True)
        steps.append(((START_ROUTINE, ROUTINE_READ, *OUTPUT_TEST_SUB), (), "Reading output test state..."))
        self.run_sequence(steps)

    def activate_output_test(self):
        try:
            ecu, _ = self.parse_target_ecu()
        except ValueError as error:
            self.output_detail_var.set(str(error))
            self.status.set(str(error))
            return
        steps = self._output_enter_steps(ecu)
        selector = OUTPUT_TEST_SUB if steps else self._active_output_selector(ecu)
        steps.append(((START_ROUTINE, ROUTINE_STEP, *selector), (), f"Stepping output test (31 B9 {selector[0]:02X} {selector[1]:02X})..."))
        steps.append(((START_ROUTINE, ROUTINE_READ, *selector), (), "Reading output test state..."))
        self.run_sequence(steps)

    def activate_selected_output_test(self):
        try:
            ecu, _ = self.parse_target_ecu()
            code = self.parse_u16_value(self.output_code_var.get(), "component code")
        except ValueError as error:
            self.output_detail_var.set(str(error))
            self.status.set(str(error))
            return
        hi, lo = (code >> 8) & 0xFF, code & 0xFF
        self.output_active_code = None
        steps = [
            ((START_ROUTINE, ROUTINE_ENTER, 0x00, 0x00), (0x12, 0x22), "Resetting routine state..."),
            ((START_ROUTINE, ROUTINE_ENTER, *SELECTIVE_OUTPUT_TEST_SUB, hi, lo), (), f"Selecting output component {code} (0x{code:04X})..."),
            ((START_ROUTINE, ROUTINE_READ, *SELECTIVE_OUTPUT_TEST_SUB), (), f"Confirming component {code}..."),
            ((START_ROUTINE, ROUTINE_STEP, *SELECTIVE_OUTPUT_TEST_SUB), (), f"Activating component {code} (0x{code:04X})..."),
            ((START_ROUTINE, ROUTINE_READ, *SELECTIVE_OUTPUT_TEST_SUB), (), "Reading output test state..."),
        ]
        self.run_sequence(steps)

    def read_output_test(self):
        try:
            ecu, _ = self.parse_target_ecu()
        except ValueError as error:
            self.output_polling = False
            self.output_detail_var.set(str(error))
            self.status.set(str(error))
            self.update_controls()
            return
        steps = self._output_enter_steps(ecu)
        selector = OUTPUT_TEST_SUB if steps else self._active_output_selector(ecu)
        steps.append(((START_ROUTINE, ROUTINE_READ, *selector), (), "Reading output test status..."))
        self.run_sequence(steps)

    def toggle_output_polling(self):
        if self.output_polling:
            self.output_polling = False
            if self.output_poll_timer is not None:
                self.root.after_cancel(self.output_poll_timer)
                self.output_poll_timer = None
            self.status.set("Output test status polling stopped.")
            self.update_controls()
            return
        self.output_polling = True
        self.update_controls()
        self.read_output_test()

    def poll_output_next(self):
        self.output_poll_timer = None
        if not self.output_polling or self.pending is not None:
            return
        self.read_output_test()

    def stop_output_test(self):
        try:
            ecu, _ = self.parse_target_ecu()
        except ValueError:
            selector = OUTPUT_TEST_SUB
        else:
            selector = self._active_output_selector(ecu)
        self.output_active_code = None
        self.reset_routine_state()
        if self.send(STOP_ROUTINE, ROUTINE_ENTER, *selector):
            self.output_detail_var.set(f"Stopping output test (32 B8 {selector[0]:02X} {selector[1]:02X})...")

    def run_sequence(self, steps):
        if not steps:
            return False
        if not self.ready or self.pending is not None:
            self.status.set("The tester is not ready for a new request.")
            return False
        first_req, first_allow, first_status = steps[0]
        self.sequence = list(steps[1:])
        if not self.send(*first_req, allow_nrcs=first_allow, status_text=first_status):
            self.sequence.clear()
            return False
        return True

    def any_polling(self):
        return self.polling or self.basic_polling or self.output_polling

    def update_controls(self):
        self.connect_button.configure(text="Disconnect" if self.bridge else "Connect")
        busy = self.pending is not None or bool(self.sequence)
        idle = not busy and not self.any_polling()
        self.ecu_box.configure(state="normal" if idle else "disabled")
        self.session_box.configure(state="normal" if idle else "disabled")
        self.label_button.configure(state="normal" if idle else "disabled")
        for button in (self.id_button, self.hw_button, self.dtc_button,
                       self.unlock_button, self.session_button, self.stop_session_button,
                       self.adapt_read_button, self.adapt_test_button,
                       self.adapt_save_button, self.adapt_exit_button):
            button.configure(state="normal" if self.ready and idle else "disabled")
        self.clear_button.configure(state="normal" if self.ready and idle else "disabled")
        self.write_coding_button.configure(
            state="normal" if self.ready and idle and self.coding_writable() else "disabled"
        )
        self.reset_coding_button.configure(state="normal" if self.coding else "disabled")

        basic_ready = self.ready and not busy and not self.polling and not self.output_polling
        for button in (self.basic_start_button, self.basic_step_button,
                       self.basic_write_button, self.basic_stop_button):
            button.configure(state="normal" if basic_ready and not self.basic_polling else "disabled")
        self.basic_poll_button.configure(
            text="Stop poll" if self.basic_polling else "Poll live",
            state="normal" if self.ready and (idle or self.basic_polling) else "disabled",
        )
        if self.basic_polling and self.ready:
            self.basic_stop_button.configure(state="normal")
            self.basic_step_button.configure(state="normal" if not busy else "disabled")
            self.basic_write_button.configure(state="normal" if not busy else "disabled")

        output_ready = self.ready and not busy and not self.polling and not self.basic_polling
        for button in (self.output_start_button, self.output_activate_button,
                       self.output_read_button, self.output_selective_button, self.output_stop_button):
            button.configure(state="normal" if output_ready and not self.output_polling else "disabled")
        self.output_poll_button.configure(
            text="Stop poll" if self.output_polling else "Auto-poll",
            state="normal" if self.ready and (idle or self.output_polling) else "disabled",
        )
        if self.output_polling and self.ready:
            self.output_stop_button.configure(state="normal")
            self.output_activate_button.configure(state="normal" if not busy else "disabled")

        self.poll_button.configure(
            text="Stop live polling" if self.polling else "Start live polling",
            state="normal" if self.ready and (idle or self.polling) else "disabled",
        )
        self.log_button.configure(
            text="Stop CSV logging" if self.log_file else "Start CSV logging...",
            state="normal" if self.ready else "disabled",
        )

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
        self.cancel_all_timers()
        if self.verifying_clear:
            message = f"Clear acknowledged; readback failed: {message}"
        elif self.pending == CLEAR_DTCS:
            message = f"Clear not confirmed: {message}"
        self.verifying_clear = False
        self.reset_routine_state()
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
            self.ecu_sw_bytes = None
            self.ecu_coding_marker = None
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
        for child in self.security_preset_bar.winfo_children():
            child.destroy()
        entries = []
        for entry in [*self.security_labels, *self.login_labels]:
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
        ttk.Label(self.security_preset_bar, text="Apply LBL login:").pack(side="left", padx=(0, 4))
        for val, desc in entries[:5]:
            btn_label = f"{val}" + (f" ({desc[:24]})" if desc else "")
            ttk.Button(
                self.security_preset_bar, text=btn_label,
                command=lambda v=val: (self.security_addend.set(str(v)), self.apply_security_addend()),
            ).pack(side="left", padx=(0, 4))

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

    def send(self, service, *parameters, allow_nrcs=(), status_text=None):
        if not self.ready or self.pending is not None:
            self.status.set("The tester is not ready for a new request.")
            return False
        try:
            ecu, text = self.parse_target_ecu()
        except ValueError as error:
            self.status.set(str(error))
            return False
        try:
            self.bridge.send(ecu, service, *parameters)
        except OSError as error:
            self.disconnect(f"BLE send failed: {error}")
            return False
        if self.last_ecu != ecu or self.label_ecu != text:
            saved_seq = list(self.sequence)
            self.reset_identity()
            self.sequence = saved_seq
            self.payloads.clear()
            if self.label_ecu != text:
                self.select_profile()
                self.populate_blocks()
            for iid in self.blocks.get_children():
                self.set_block_values(iid)
            self.last_ecu = ecu
        self.pending = (service, *parameters)
        self.pending_allow_nrcs = tuple(allow_nrcs)
        if service == 0x21:
            self.active_routine = None
            self.adaptation_selected_channel = None
        if self.pending == READ_DTCS:
            self.clear_dtc_results("Reading DTCs...")
        if status_text is not None:
            self.status.set(status_text)
        elif service == 0x21:
            self.status.set(f"Reading block {parameters[0]:03d}...")
        elif service == SECURITY_ACCESS:
            if parameters[0] % 2:
                self.status.set("Requesting security seed...")
            else:
                self.status.set("Sending security key...")
        elif service == START_SESSION and parameters:
            self.status.set(f"Changing diagnostic session to 0x{parameters[0]:02X}...")
        elif service == STOP_SESSION:
            self.status.set("Stopping diagnostic session...")
        elif service == WRITE_LOCAL_DATA:
            self.status.set("Writing ECU coding...")
        elif service in (START_ROUTINE, STOP_ROUTINE):
            self.status.set("Running diagnostic routine...")
        else:
            self.status.set({
                0x1A: "Reading ECU identification...",
                0x18: "Reading DTCs...",
                0x14: "Clearing DTCs...",
            }.get(service, f"Sending KWP 0x{service:02X}..."))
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

    def _advance_sequence(self):
        if not self.sequence:
            return False
        next_req, next_allow, next_status = self.sequence.pop(0)
        if not self.send(*next_req, allow_nrcs=next_allow, status_text=next_status):
            self.sequence.clear()
            return False
        return True

    def finish_read(self, kind, value):
        request = self.pending
        allow_nrcs = self.pending_allow_nrcs
        service = request[0]
        parameter = request[1] if len(request) > 1 else None
        self.pending = None
        self.pending_allow_nrcs = ()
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

            if (len(payload) == 3 and payload[:2] == bytes((0x7F, service))
                    and payload[2] in allow_nrcs):
                self._advance_sequence()
                return

            if service == START_SESSION and parameter is not None:
                session, extra = session_reply(payload, parameter)
                extra_txt = f" (extra: {extra.hex(' ').upper()})" if extra else ""
                self.active_session.set(f"Active: 0x{session:02X}{extra_txt}")
                self.status.set(f"Diagnostic session changed to 0x{session:02X}{extra_txt}.")
            elif request == (STOP_SESSION,):
                positive_data(payload, STOP_SESSION)
                self.active_session.set("Active: default (stopped)")
                self.status.set("Diagnostic session stopped (0x20).")
            elif service == WRITE_LOCAL_DATA and parameter == CODING_LOCAL_ID:
                coding_write_reply(payload)
                self.coding_status.set(
                    "Coding write acknowledged (7B 9A). Waiting 3 s for ECU re-initialization..."
                )
                self.status.set("Coding write acknowledged (7B 9A); re-reading ECU ID in 3 s...")
                if self.coding_timer is not None:
                    self.root.after_cancel(self.coding_timer)
                self.coding_timer = self.root.after(self.coding_reinit_ms, self.reverify_coding)
            elif service == START_ROUTINE and len(request) >= 4:
                self._handle_routine_reply(request, payload)
            elif service == STOP_ROUTINE and len(request) >= 4:
                routine_reply(payload, request[1], request[2:4], service=STOP_ROUTINE)
                selector = request[2:4]
                if selector == ADAPTATION_SUB:
                    self.adapt_status_var.set("Adaptation mode exited.")
                    self.status.set("Adaptation mode exited (72 B8 01 03).")
                elif selector in (OUTPUT_TEST_SUB, SELECTIVE_OUTPUT_TEST_SUB):
                    self.output_current_var.set("Stopped")
                    self.output_detail_var.set(
                        f"Output test routine stopped (72 B8 {selector[0]:02X} {selector[1]:02X})."
                    )
                    self.status.set("Output test stopped.")
                else:
                    self.basic_status_var.set(f"Basic setting group {selector[1]:03d} stopped.")
                    self.status.set(f"Basic setting group {selector[1]:03d} stopped.")
            elif request == CLEAR_DTCS:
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
                raw_gc = reply_data(payload, service, parameter)
                shop, coding = gateway_coding(raw_gc, self.gateway_revision)
                self.ecu_sw_bytes = raw_gc[6:10]
                self.ecu_coding_marker = 0x10
                if raw_gc[:6] != b"\x00" * 6:
                    self.set_wsc_inputs(*unpack_workshop_id(raw_gc[:6]))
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
                software = vw_software_id(data)
                part = software[0] if software else None
                if software and len(data) >= 26 and coding_details.recognized:
                    self.ecu_sw_bytes = data[12:16]
                    self.ecu_coding_marker = data[16]
                    if data[20:26] != b"\x00" * 6:
                        self.set_wsc_inputs(*unpack_workshop_id(data[20:26]))
                else:
                    self.ecu_sw_bytes = None
                    self.ecu_coding_marker = None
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

            if self._advance_sequence():
                return
        except ValueError as error:
            self.sequence.clear()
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
            elif service == WRITE_LOCAL_DATA:
                self.coding_status.set(f"Coding write failed: {error}")
            elif service in (START_ROUTINE, STOP_ROUTINE):
                self.reset_routine_state()
                selector = request[2:4] if len(request) >= 4 else ()
                hint = " (Unlock Security Access first.)" if "0x33" in str(error) else ""
                if selector == ADAPTATION_SUB:
                    self.adapt_status_var.set(f"Adaptation failed: {error}{hint}")
                elif selector in (OUTPUT_TEST_SUB, SELECTIVE_OUTPUT_TEST_SUB):
                    self.output_detail_var.set(f"Output test failed: {error}{hint}")
                else:
                    self.basic_status_var.set(f"Basic setting failed: {error}{hint}")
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
        if self.polling and not self.pending:
            self.poll_timer = self.root.after(350, self.poll_next)
        elif self.basic_polling and not self.pending:
            self.basic_poll_timer = self.root.after(350, self.poll_basic_next)
        elif self.output_polling and not self.pending:
            self.output_poll_timer = self.root.after(500, self.poll_output_next)

    def _format_output_component(self, code):
        name = self.output_test_labels.get(code)
        return f"{name}  [T{code} / 0x{code:04X}]" if name else f"Component T{code} (0x{code:04X})"

    def _handle_routine_reply(self, request, payload):
        sub = request[1]
        selector = request[2:4]
        if sub == ROUTINE_ENTER:
            routine_reply(payload, ROUTINE_ENTER, selector)
            if selector == ADAPTATION_SUB:
                self.active_routine = ("adaptation", self.last_ecu)
                self.adaptation_selected_channel = None
                self.adaptation_tested_value = None
                self.adapt_status_var.set("Adaptation mode active (01 03).")
            elif selector == OUTPUT_TEST_SUB:
                self.active_routine = ("output", self.last_ecu)
                self.output_detail_var.set("Output test mode active (01 02).")
            elif selector == SELECTIVE_OUTPUT_TEST_SUB:
                self.active_routine = ("output_selective", self.last_ecu)
                if len(request) >= 6:
                    self.output_active_code = (request[4] << 8) | request[5]
                self.output_detail_var.set("Selective output test mode active (01 07).")
            elif selector != (0x00, 0x00) and selector[0] == 0x00:
                self.active_routine = ("basic", self.last_ecu, selector[1])
                self.basic_status_var.set(f"Basic setting group {selector[1]:03d} active.")
        elif sub == ROUTINE_STEP:
            routine_reply(payload, ROUTINE_STEP, selector)
            if selector == ADAPTATION_SUB and len(request) == 5:
                self.adaptation_selected_channel = request[4]
                self.adaptation_tested_value = None
                self.adapt_status_var.set(f"Channel {request[4]:03d} selected.")
            elif selector == ADAPTATION_SUB and len(request) == 6:
                tested = (request[4] << 8) | request[5]
                self.adaptation_tested_value = tested
                self.adapt_status_var.set(f"Test value {tested} sent; reading back...")
            elif selector in (OUTPUT_TEST_SUB, SELECTIVE_OUTPUT_TEST_SUB):
                self.output_detail_var.set("Output test step acknowledged; reading actuator status...")
            elif selector[0] == 0x00:
                self.basic_status_var.set(f"Basic setting group {selector[1]:03d} stepped (ON/OFF/Next).")
        elif sub == ROUTINE_SAVE:
            routine_reply(payload, ROUTINE_SAVE, selector)
            if selector == ADAPTATION_SUB and len(request) >= 6:
                saved = (request[4] << 8) | request[5]
                ch = self.adaptation_selected_channel
                ch_str = f"{ch:03d}" if ch is not None else "?"
                self.active_routine = None
                self.adaptation_tested_value = None
                self.adapt_status_var.set(f"Saved value {saved} to channel {ch_str}; confirming...")
                self.status.set(f"Adaptation channel {ch_str} saved ({saved}).")
            elif selector[0] == 0x00:
                self.basic_status_var.set(f"Basic setting group {selector[1]:03d} write/save acknowledged.")
                self.status.set(f"Basic setting group {selector[1]:03d} saved.")
        elif sub == ROUTINE_READ:
            if selector == ADAPTATION_SUB:
                state = adaptation_read_reply(payload)
                if state.value is None:
                    self.adapt_status_var.set(f"Adaptation ready (status 0x{state.status:02X}).")
                    return
                ch = self.adaptation_selected_channel
                if ch is None:
                    try:
                        ch = self.parse_adaptation_channel()
                    except ValueError:
                        ch = 0
                self.adapt_stored_var.set(f"{state.value}  (0x{state.value:04X})")
                if not self.adapt_new_var.get().strip():
                    self.adapt_new_var.set(str(state.value))
                for card, val in zip(self.adapt_cards, state.fields):
                    card.configure(text=val or "\N{EM DASH}")
                iid = str(ch)
                if self.adapt_list.exists(iid):
                    title = self.adapt_list.set(iid, "title")
                    self.adapt_list.item(iid, values=(title, str(state.value)))
                self.adapt_status_var.set(
                    f"Channel {ch:03d} read OK (routine status 0x{state.status:02X})."
                )
                self.status.set(f"Adaptation channel {ch:03d}: {state.value}.")
            elif selector in (OUTPUT_TEST_SUB, SELECTIVE_OUTPUT_TEST_SUB):
                state = output_test_reply(payload, selector=selector)
                self.output_raw_var.set(payload.hex(" ").upper())
                for card, val in zip(self.output_cards, state.fields):
                    card.configure(text=val or "\N{EM DASH}")
                if state.ended:
                    self.output_active_code = OUTPUT_TEST_END
                    self.output_current_var.set("End of Output Tests (0x04AB)")
                    self.output_detail_var.set(
                        f"Reached end sentinel 0x04AB ({OUTPUT_TEST_END}), status 0x{state.status:02X}."
                    )
                    self.output_polling = False
                    self.status.set("Output test sequence completed (0x04AB).")
                elif state.code is not None:
                    self.output_active_code = state.code
                    headline = self._format_output_component(state.code)
                    self.output_current_var.set(headline)
                    self.output_detail_var.set(
                        f"Selected (status 0x{state.status:02X}). "
                        "Press Activate / Next once to actuate and again to stop / advance."
                    )
                    iid = str(state.code)
                    if self.output_list.exists(iid):
                        self.output_list.selection_set(iid)
                        self.output_list.see(iid)
                    self.status.set(f"Output test selected: {headline}.")
                elif state.active:
                    base = (
                        self._format_output_component(self.output_active_code)
                        if self.output_active_code is not None else "Actuator"
                    )
                    self.output_current_var.set(f"{base}  \N{EM DASH} ACTIVE")
                    self.output_detail_var.set(
                        f"Actuator running (routine status 0x{state.status:02X}). "
                        "Press Activate / Next (31 B9) to stop and advance, or Stop (32 B8) to exit."
                    )
                    self.status.set(f"Output test active: {base} (status 0x{state.status:02X}).")
                else:
                    self.output_current_var.set(f"Ready (status 0x{state.status:02X})")
                    self.output_detail_var.set("Press Activate / Next (31 B9) to step actuator.")
                    self.status.set(f"Output test status 0x{state.status:02X}.")
            elif selector[0] == 0x00:
                grp = selector[1]
                state = basic_setting_reply(payload, grp)
                for card, val in zip(self.basic_cards, state.fields):
                    card.configure(text=val or "\N{EM DASH}")
                iid = str(grp)
                if self.basic_list.exists(iid):
                    title = self.basic_list.set(iid, "title")
                    self.basic_list.item(iid, values=(title, f"0x{state.status:02X}"))
                self.basic_status_var.set(
                    f"Group {grp:03d} active | Routine status: 0x{state.status:02X}"
                )
                self.status.set(f"Basic setting group {grp:03d} updated (status 0x{state.status:02X}).")
            else:
                raise ValueError("Unexpected routine read selector")
        else:
            raise ValueError("Unexpected routine subfunction")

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
