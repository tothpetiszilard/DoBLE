import argparse
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk


IDENTIFICATION = (0x1A, 0x9B)
ECUS = {
    "01 - Engine": (0x01, (1, 7, 29, 62, 67, 74)),
    "07 - Instrument cluster": (0x07, (1, 3, 26)),
}
STATUSES = {
    1: "Invalid request",
    2: "Diagnostic stack busy",
    3: "CAN setup failed",
    4: "KWP setup or ECU communication failed",
    5: "ECU timed out",
    6: "Diagnostic stack initialization failed",
}


def reply_data(payload, service, parameter):
    if len(payload) >= 3 and payload[:2] == bytes((0x7F, service)):
        raise ValueError(f"ECU negative response: NRC 0x{payload[2]:02X}")
    if len(payload) < 3 or payload[:2] != bytes((service + 0x40, parameter)):
        raise ValueError("Unexpected ECU reply")
    return payload[2:]


def ascii_id(data):
    return "".join(chr(byte) if 32 <= byte <= 126 else "." for byte in data.rstrip(b"\0 "))


def block_fields(data):
    data = data[:12]
    formats = {
        1: (1 / 5, 0, "rpm"),
        5: (1 / 10, 100, "\N{DEGREE SIGN}C"),
        7: (1 / 100, 0, "km/h"),
        19: (1 / 100, 0, "L"),
    }
    fields = []
    for kind, a, b in zip(data[::3], data[1::3], data[2::3]):
        if kind in formats:
            scale, offset, unit = formats[kind]
            fields.append(f"{a * (b - offset) * scale:.2f} {unit}")
        elif kind == 44:
            fields.append(f"{a:02d}:{b:02d}")
        else:
            fields.append(f"Hex {kind:02X} {a:02X} {b:02X}")
    return tuple(fields + [""] * (4 - len(fields)))


class MacBridge:
    def __init__(self):
        executable = Path(__file__).resolve().parent / "build" / "doble-ble-bridge"
        self.events = queue.SimpleQueue()
        self.process = subprocess.Popen(
            [str(executable)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            self.events.put(line.rstrip())
        self.process.stdout.close()
        self.events.put(f"CLOSED BLE helper exited ({self.process.wait()}).")

    def send(self, ecu, service, parameter):
        self.process.stdin.write(f"{ecu:02X} {service:02X} {parameter:02X}\n")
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


class DemoBridge:
    def __init__(self):
        self.events = queue.SimpleQueue()
        self.events.put("READY")
        self.tick = 0

    def send(self, ecu, service, parameter):
        self.tick += 1
        if (service, parameter) == IDENTIFICATION:
            data = f"DEMO ECU {ecu:02X}".encode("ascii")
        else:
            data = bytes((1, 50, 80 + self.tick % 8, 5, 10, 185, 7, 20, 200, 19, 50, 90))
        self.events.put("OK " + (bytes((service + 0x40, parameter)) + data).hex())

    def close(self):
        pass


class Tester:
    def __init__(self, root, demo):
        self.root, self.demo = root, demo
        self.bridge = None
        self.ready = self.polling = False
        self.pending = None
        self.poll_timer = None
        self.last_ecu = None
        self.payloads = {}
        self.cursor = 0
        self.status = tk.StringVar(value="Disconnected")
        self.identity = tk.StringVar(value="Not read")
        self.ecu = tk.StringVar(value="07 - Instrument cluster")
        root.title("DoBLE Diagnostic Tester" + (" - DEMO" if demo else ""))
        root.minsize(720, 390)
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)
        top = ttk.Frame(frame)
        top.pack(fill="x")
        self.connect_button = ttk.Button(top, text="Connect", command=self.toggle_connection)
        self.connect_button.pack(side="left")
        ttk.Label(top, text="ECU (preset or hex address):").pack(side="left", padx=(12, 4))
        self.ecu_box = ttk.Combobox(top, textvariable=self.ecu, values=list(ECUS), width=23)
        self.ecu_box.pack(side="left")
        self.ecu_box.bind("<<ComboboxSelected>>", self.reset_blocks)
        self.ecu_box.bind("<Return>", self.reset_blocks)
        self.id_button = ttk.Button(top, text="Read ECU ID", command=self.read_id)
        self.id_button.pack(side="left", padx=8)
        ttk.Label(frame, text="ECU ID (ASCII)").pack(anchor="w", pady=(10, 0))
        ttk.Entry(frame, textvariable=self.identity, state="readonly").pack(fill="x")
        ttk.Label(frame, text="Select measurement blocks (Ctrl/Cmd-click for multiple)").pack(anchor="w", pady=(10, 0))
        table = ttk.Frame(frame)
        table.pack(fill="both", expand=True)
        self.blocks = ttk.Treeview(table, columns=("v1", "v2", "v3", "v4", "status"), height=8)
        self.blocks.heading("#0", text="Block")
        self.blocks.column("#0", width=62, minwidth=56, stretch=False)
        for i in range(1, 5):
            self.blocks.heading(f"v{i}", text=f"Field {i}")
            self.blocks.column(f"v{i}", width=110, minwidth=60)
        self.blocks.heading("status", text="Result")
        self.blocks.column("status", width=175, minwidth=105)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.blocks.yview)
        self.blocks.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.blocks.pack(side="left", fill="both", expand=True)
        self.blocks.bind("<<TreeviewSelect>>", lambda _: self.show_payload())
        self.payload_label = tk.StringVar(value="Raw block payload")
        ttk.Label(frame, textvariable=self.payload_label).pack(anchor="w", pady=(6, 0))
        details = ttk.Frame(frame)
        details.pack(fill="x")
        self.payload_view = tk.Text(details, wrap="word", height=3, width=1, state="disabled")
        detail_scroll = ttk.Scrollbar(details, orient="vertical", command=self.payload_view.yview)
        self.payload_view.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side="right", fill="y")
        self.payload_view.pack(side="left", fill="x", expand=True)
        bottom = ttk.Frame(frame)
        bottom.pack(fill="x", pady=6)
        self.block_input = ttk.Entry(bottom, width=6)
        self.block_input.pack(side="left")
        ttk.Button(bottom, text="Add block (0-255)", command=self.add_block).pack(side="left", padx=4)
        self.poll_button = ttk.Button(bottom, text="Start live polling", command=self.toggle_polling)
        self.poll_button.pack(side="right")
        ttk.Label(frame, textvariable=self.status, wraplength=680).pack(anchor="w")
        self.reset_blocks()
        self.update_controls()
        root.protocol("WM_DELETE_WINDOW", self.exit)
        root.after(40, self.read_events)

    def reset_blocks(self, _event=None):
        self.identity.set("Not read")
        self.last_ecu = None
        self.payloads.clear()
        self.blocks.delete(*self.blocks.get_children())
        for number in ECUS.get(self.ecu.get(), (None, (1,)))[1]:
            self.insert_block(number)
        self.blocks.selection_set(self.blocks.get_children()[0])
        self.show_payload()

    def show_payload(self):
        selected = self.blocks.selection()
        focus = self.blocks.focus()
        iid = focus if focus in selected else next(iter(selected), None)
        data = self.payloads.get(iid)
        label = "Raw block payload" if iid is None else f"Raw block {int(iid):03d} payload"
        if data is not None:
            label += f" ({len(data)} bytes)"
        text = "" if data is None else data.hex(" ").upper()
        if label == self.payload_label.get() and text == self.payload_view.get("1.0", "end-1c"):
            return
        self.payload_view.configure(state="normal")
        self.payload_view.delete("1.0", "end")
        self.payload_view.insert("1.0", text)
        self.payload_view.configure(state="disabled")
        self.payload_label.set(label)

    def insert_block(self, number):
        iid = str(number)
        if not self.blocks.exists(iid):
            self.blocks.insert("", "end", iid=iid, text=f"{number:03d}")
        return iid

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
        self.id_button.configure(state="normal" if self.ready and idle else "disabled")
        self.poll_button.configure(text="Stop live polling" if self.polling else "Start live polling",
                                   state="normal" if self.ready and (idle or self.polling) else "disabled")

    def toggle_connection(self):
        if self.bridge:
            self.disconnect("Disconnected")
            return
        if not self.demo and sys.platform != "darwin":
            self.status.set("Live BLE is macOS-only. Relaunch with --demo on this platform.")
            return
        try:
            self.bridge = DemoBridge() if self.demo else MacBridge()
        except FileNotFoundError:
            self.status.set("BLE helper missing. Run: sh DiagnosticTester/macos/build.sh")
        except OSError as error:
            self.status.set(f"Could not launch BLE helper: {error}")
        else:
            self.status.set("Connecting to KW36_DOBLE..." if not self.demo else "Starting demo...")
        self.update_controls()

    def disconnect(self, message):
        self.cancel_poll_timer()
        if self.bridge:
            self.bridge.close()
        self.bridge = self.pending = None
        self.ready = self.polling = False
        self.identity.set("Not read")
        self.payloads.clear()
        self.show_payload()
        for iid in self.blocks.get_children():
            self.blocks.item(iid, values=())
        self.status.set(message)
        self.update_controls()

    def read_id(self):
        if self.send(*IDENTIFICATION):
            self.identity.set("Reading...")

    def send(self, service, parameter):
        text = self.ecu.get().strip()
        try:
            ecu = ECUS[text][0] if text in ECUS else int(text, 16)
            if not 0 <= ecu <= 255:
                raise ValueError
        except ValueError:
            self.status.set("Enter an ECU address in hexadecimal (00-FF).")
            return False
        try:
            self.bridge.send(ecu, service, parameter)
        except OSError as error:
            self.disconnect(f"BLE send failed: {error}")
            return False
        if self.last_ecu != ecu:
            self.identity.set("Not read")
            self.payloads.clear()
            self.show_payload()
            for iid in self.blocks.get_children():
                self.blocks.item(iid, values=())
            self.last_ecu = ecu
        self.pending = (service, parameter)
        self.status.set("Reading ECU ID..." if service == 0x1A else f"Reading block {parameter:03d}...")
        self.update_controls()
        return True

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
            if kind == "READY":
                self.ready = True
                self.status.set("Demo mode (simulated data)" if self.demo else "KW36 connected.")
            elif kind in ("ERR", "CLOSED"):
                self.disconnect(value)
            elif kind in ("OK", "STATUS") and self.pending:
                self.finish_read(kind, value)
            else:
                self.disconnect(f"Unexpected BLE helper output: {line}")
            self.update_controls()
        self.root.after(40, self.read_events)

    def finish_read(self, kind, value):
        service, parameter = self.pending
        self.pending = None
        try:
            if kind == "STATUS":
                raise ValueError(STATUSES.get(int(value), f"KW36 status {value}"))
            data = reply_data(bytes.fromhex(value), service, parameter)
        except ValueError as error:
            if service == 0x1A:
                self.identity.set("Read failed")
            else:
                self.blocks.item(str(parameter), values=("", "", "", "", str(error)))
                self.payloads.pop(str(parameter), None)
                self.show_payload()
            self.status.set(str(error))
        else:
            if service == 0x1A:
                self.identity.set(ascii_id(data))
            else:
                self.blocks.item(str(parameter), values=(*block_fields(data), "OK"))
                self.payloads[str(parameter)] = data
                self.show_payload()
            self.status.set("ECU ID received." if service == 0x1A else f"Block {parameter:03d} updated.")
        if self.polling:
            self.poll_timer = self.root.after(350, self.poll_next)

    def exit(self):
        self.disconnect("Disconnected")
        self.root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DoBLE read-only diagnostic tester")
    parser.add_argument("--demo", action="store_true", help="use simulated ECU replies instead of BLE")
    args = parser.parse_args()
    root = tk.Tk()
    Tester(root, args.demo)
    root.mainloop()
