"""Replay captured ECU identification through the PC decoders, without BLE/CAN."""

import argparse
import json
import sys
import tkinter as tk
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from tester import (
    DEFAULT_MODULES, IDENTIFICATION, Tester, ascii_id,
    merge_identification_records, module_choices, reply_data,
    submodule_identification, vw_coding_details, vw_identity_details,
    vw_software_id,
)


ECU_NAMES = {address: name for name, address in module_choices(DEFAULT_MODULES).items()}
PENDING = b"\x7f\x1a\x78"


@dataclass
class Exchange:
    source: Path
    ecu: int
    timestamp: float
    messages: list[bytes] = field(default_factory=list)
    error: str = ""

    @property
    def label(self):
        return f"{self.source.name} @ {self.timestamp:.6f}s | {ECU_NAMES.get(self.ecu, f'{self.ecu:02X}')}"

    @property
    def records(self):
        return [message[2:] for message in self.messages
                if message[2:] != PENDING and not (message[0] & 0x80 and message[2:] == b"\x5a")]

    def helper_reply(self):
        if self.error:
            raise ValueError(self.error)
        records = self.records
        if not records:
            raise ValueError("No complete ECU identification record received")
        if len(records) == 1:
            return "OK", records[0].hex(" ").upper()
        return "IDS", json.dumps([record.hex(" ").upper() for record in records])


class Reassembler:
    def __init__(self):
        self.message = bytearray()
        self.next_sequence = None
        self.last_frame = None

    def feed(self, frame):
        if frame[0] >> 4 > 3 or frame == self.last_frame:
            return None
        sequence = frame[0] & 15
        if self.next_sequence is not None and sequence != self.next_sequence:
            raise ValueError(f"Missing TP2 frame: expected sequence {self.next_sequence:X}, got {sequence:X}")
        self.next_sequence = (sequence + 1) & 15
        self.last_frame = frame
        self.message.extend(frame[1:])
        if frame[0] & 0x10:
            message = bytes(self.message)
            self.message.clear()
            if len(message) < 3 or len(message) - 2 != int.from_bytes(message[:2], "big") & 0x7FFF:
                raise ValueError("Incomplete or invalid TP2 message length")
            return message
        return None


def asc_frames(path):
    with path.open(encoding="utf-8-sig") as file:
        for number, line in enumerate(file, 1):
            fields = line.split()
            if len(fields) < 2:
                continue
            if fields[0] == "base" and fields[1] != "hex":
                raise ValueError(f"{path}:{number}: Only hexadecimal ASC captures are supported")
            try:
                if fields[1] == "CANFD":
                    timestamp, channel, can_id = float(fields[0]), int(fields[2]), int(fields[4], 16)
                    size, offset = int(fields[8]), 9
                elif len(fields) >= 6 and fields[4] == "d" and fields[3] in ("Rx", "Tx"):
                    timestamp, channel, can_id = float(fields[0]), int(fields[1]), int(fields[2], 16)
                    size, offset = int(fields[5]), 6
                else:
                    continue
                data = bytes(int(byte, 16) for byte in fields[offset:offset + size])
                if not 1 <= size <= 8 or len(data) != size or not 0 <= can_id <= 0x7FF:
                    raise ValueError("Expected an 11-bit classic CAN frame with 1..8 data bytes")
            except (ValueError, IndexError) as error:
                raise ValueError(f"{path}:{number}: {error}") from error
            yield timestamp, channel, can_id, data, number


@dataclass
class Channel:
    ecu: int
    rx: int
    tx: int
    tester: Reassembler = field(default_factory=Reassembler)
    controller: Reassembler = field(default_factory=Reassembler)
    pending: Exchange | None = None

    def interrupt(self, reason):
        if self.pending:
            self.pending.error = reason
            self.pending = None


def load_exchanges(path):
    path = Path(path)
    channels, destinations, exchanges = {}, {}, []
    for timestamp, bus, can_id, data, number in asc_frames(path):
        channel = channels.get(bus)
        if can_id == 0x200 and len(data) == 7 and data[1] == 0xC0:
            if channel:
                channel.interrupt("New channel setup before identification completed")
            channels.pop(bus, None)
            destinations[bus] = data[0]
            continue
        destination = destinations.get(bus)
        if (destination is not None and can_id == 0x200 + destination
                and len(data) == 7 and data[1] == 0xD0):
            rx, tx = int.from_bytes(data[2:4], "little"), int.from_bytes(data[4:6], "little")
            if not (0 < rx <= 0x7FF and 0 < tx <= 0x7FF and rx != tx):
                raise ValueError(f"{path}:{number}: Invalid negotiated TP2 CAN IDs")
            if channel:
                channel.interrupt("Channel renegotiated before identification completed")
            channels[bus] = Channel(destination, rx, tx)
            continue
        if channel is None or can_id not in (channel.rx, channel.tx):
            continue
        if data == b"\xa8":
            channel.interrupt("Channel closed before identification completed")
            channels.pop(bus)
            continue
        assembler = channel.tester if can_id == channel.tx else channel.controller
        try:
            message = assembler.feed(data)
        except ValueError as error:
            raise ValueError(f"{path}:{number}: {error}") from error
        if message is None:
            continue
        payload = message[2:]
        if can_id == channel.tx:
            channel.interrupt("New diagnostic request before identification completed")
            if payload == bytes(IDENTIFICATION):
                channel.pending = Exchange(path, channel.ecu, timestamp)
                exchanges.append(channel.pending)
        elif channel.pending:
            channel.pending.messages.append(message)
            if payload == PENDING:
                continue
            if not message[0] & 0x80 or payload[:2] == b"\x7f\x1a":
                channel.pending = None
    for channel in channels.values():
        channel.interrupt("End of capture before final identification reply")
    return exchanges


def exchange_report(exchange):
    lines = [exchange.label, "  Request: 1A 9B"]
    issues = []
    for message in exchange.messages:
        label = "MORE" if message[0] & 0x80 else "FINAL"
        lines.append(f"  RX {label}: {message.hex(' ').upper()}")
    if exchange.error:
        issues.append(exchange.error)
    records = exchange.records
    if not records:
        issues.append("No complete ECU identification record received")
    elif len(records) > 1:
        try:
            records = merge_identification_records(records)
        except ValueError as error:
            issues.append(str(error))
            records = []
    for number, record in enumerate(records):
        try:
            if number == 0:
                data = reply_data(record, *IDENTIFICATION)
                summary, coding = vw_identity_details(data)
                lines.extend((f"  Parent: {summary}", f"  ASCII: {ascii_id(data)}"))
                if coding:
                    lines.append(f"  Short coding: {coding}")
                if vw_software_id(data) is None or not vw_coding_details(data).recognized:
                    issues.append(summary)
            else:
                module = submodule_identification(record, number)
                lines.append(f"  Submodule {number}: {module.part} / {module.revision} / {module.component}")
                lines.append(
                    f"    Coding: {module.coding or 'none'}; "
                    f"WSC / Importer / Equipment: {module.workshop or 'none'}"
                )
        except ValueError as error:
            issues.append(f"{'Parent' if number == 0 else f'Submodule {number}'}: {error}")
    lines.extend(f"  ERROR: {issue}" for issue in issues)
    return "\n".join(lines), issues


class ReplayTester(Tester):
    def __init__(self, root, exchanges):
        self.exchanges = exchanges
        self.exchange = exchanges[0]
        picker = ttk.LabelFrame(root, text="Offline capture replay - no BLE/CAN; original timing is not replayed",
                                padding=8)
        picker.pack(fill="x")
        self.capture = ttk.Combobox(picker, values=[exchange.label for exchange in exchanges], state="readonly",
                                    width=100)
        self.capture.pack(fill="x")
        self.raw_preview = ScrolledText(picker, height=6, wrap="word", state="disabled")
        self.raw_preview.pack(fill="x", pady=(6, 0))
        super().__init__(root, demo=True)
        root.title("DoBLE Diagnostic Tester - OFFLINE REPLAY")
        root.geometry("1050x800")
        self.capture.bind("<<ComboboxSelected>>", self.select_capture)
        self.capture.current(0)
        self.select_capture()

    def update_controls(self):
        super().update_controls()
        for control in (
            self.connect_button, self.ecu_box, self.session_box,
            self.poll_button, self.log_button,
            *(w for w in self.live_action_widgets if w is not self.id_button),
        ):
            control.configure(state="disabled")

    def toggle_connection(self):
        self.status.set("Offline replay: select a capture instead of connecting to BLE.")

    def send(self, service, *parameters):
        if (service, *parameters) != IDENTIFICATION:
            message = "Only 1A 9B is captured in this replay; no follow-up request was sent."
            self.status.set(message)
            self.id_note.set(message)
            return False
        self.last_ecu = self.exchange.ecu
        self.pending = IDENTIFICATION
        return True

    def read_id(self):
        super().read_id()
        try:
            kind, value = self.exchange.helper_reply()
        except ValueError as error:
            self.pending = None
            self.identity.set("Read failed")
            self.show_submodules([], f"Capture replay failed: {error}")
            self.status.set(str(error))
        else:
            self.finish_read(kind, value)
        self.update_controls()

    def select_capture(self, _event=None):
        self.exchange = self.exchanges[self.capture.current()]
        self.ecu.set(ECU_NAMES.get(self.exchange.ecu, f"{self.exchange.ecu:02X}"))
        self.reset_blocks()
        self.raw_preview.configure(state="normal")
        self.raw_preview.delete("1.0", "end")
        self.raw_preview.insert("1.0", exchange_report(self.exchange)[0])
        self.raw_preview.configure(state="disabled")
        self.ready = True
        self.read_id()


def ecu_address(value):
    try:
        address = int(value, 16)
    except ValueError as error:
        raise argparse.ArgumentTypeError("ECU address must be hexadecimal (00-7F)") from error
    if not 0 <= address <= 0x7F:
        raise argparse.ArgumentTypeError("ECU address must be hexadecimal (00-7F)")
    return address


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+", type=Path, help="Vector ASC capture file(s)")
    parser.add_argument("--ecu", type=ecu_address, help="only replay this TP2 ECU address (hexadecimal)")
    parser.add_argument("--gui", action="store_true", help="also open the read-only PC GUI with a capture selector")
    args = parser.parse_args(argv)
    exchanges = []
    failed_files = False
    for path in args.captures:
        try:
            captured = load_exchanges(path)
            if not captured:
                raise ValueError("No 1A 9B reads with channel negotiation found")
            exchanges.extend(captured)
        except (OSError, ValueError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            failed_files = True
    if args.ecu is not None:
        exchanges = [exchange for exchange in exchanges if exchange.ecu == args.ecu]
    if not exchanges:
        print("No matching identification reads to replay.", file=sys.stderr)
        return 2
    failures = 0
    for exchange in exchanges:
        report, issues = exchange_report(exchange)
        print(report + "\n")
        failures += bool(issues)
    print(f"{len(exchanges)} captured read(s); {failures} with decoding or capture errors.")
    if args.gui:
        try:
            root = tk.Tk()
        except tk.TclError as error:
            print(f"Could not open replay GUI: {error}", file=sys.stderr)
            return 2
        ReplayTester(root, exchanges)
        root.mainloop()
    return 2 if failed_files else int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
