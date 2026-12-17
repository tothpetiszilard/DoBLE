import json
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from linux.ble_bridge import Bridge
from tester import IDENTIFICATION, Tester, submodule_identification


def bcm_records():
    message = bytearray()
    records = []
    for line in (Path(__file__).parent / "fixtures" / "BCM.asc").read_text().splitlines():
        fields = line.split()
        if (len(fields) < 10 or fields[1] != "CANFD" or fields[4] != "300"
                or not 7.4 < float(fields[0]) < 9.0):
            continue
        frame = bytes.fromhex(" ".join(fields[9:9 + int(fields[8])]))
        if frame[0] >> 4 > 3:
            continue
        message.extend(frame[1:])
        if frame[0] & 0x10:
            if len(message) - 2 != int.from_bytes(message[:2], "big") & 0x7FFF:
                raise ValueError("Incomplete BCM fixture message")
            if message[2:] != b"\x5a":
                records.append(bytes(message))
            message.clear()
    if message or len(records) != 3:
        raise ValueError("Incomplete BCM fixture sequence")
    return records


def ble_packet(status, payload):
    return b"DBLE" + bytes((0x83, 1, status, 0x20, 0x1A, len(payload))) + payload


class BcmIdentificationTests(unittest.TestCase):
    def test_decodes_captured_submodule_fields(self):
        parent, wiper, sensor = bcm_records()
        self.assertEqual(parent[:2], b"\x80\x30")
        self.assertEqual(sensor[:2], b"\x00\x30")
        wiper = submodule_identification(wiper[2:])
        sensor = submodule_identification(sensor[2:])
        self.assertEqual(
            (wiper.number, wiper.part, wiper.revision, wiper.component, wiper.coding),
            (1, "2K1955119C", "0501", "Wischer 060308 021", "0038805"),
        )
        self.assertEqual(
            (sensor.number, sensor.part, sensor.revision, sensor.component, sensor.coding),
            (2, "1K0955559AF", "0204", "RLS     190308 046", "0143488"),
        )
        self.assertEqual(wiper.workshop, "01324 785 00200")
        self.assertEqual(sensor.workshop, "01324 785 00200")
        for invalid in (parent[2:], b"\x5a", sensor.raw[:-24], b"\x7f\x1a\x12"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                submodule_identification(invalid)

    def test_bridge_collects_fragmented_and_coalesced_records(self):
        records = [record[2:] for record in bcm_records()]
        stream = b"".join(ble_packet(status, record) for status, record in zip((7, 7, 0), records))
        for chunks in ([stream], [stream[:7], stream[7:63], stream[63:]], [bytes((b,)) for b in stream]):
            with self.subTest(chunks=len(chunks)):
                channel = Mock()
                channel.recv.side_effect = chunks
                result = Bridge(channel).request(0x20, bytes(IDENTIFICATION))
                kind, _, value = result.partition(" ")
                self.assertEqual(kind, "IDS")
                self.assertEqual([bytes.fromhex(record) for record in json.loads(value)], records)
                channel.sendall.assert_called_once()

    def test_bridge_does_not_report_partial_sequence_as_success(self):
        parent = bcm_records()[0][2:]
        for final in (b"", ble_packet(5, b""), ble_packet(0, b"\x7f\x1a\x12"),
                      ble_packet(0, b"\x5a")):
            channel = Mock()
            channel.recv.side_effect = [ble_packet(7, parent), final]
            with self.subTest(final=final), self.assertRaises((ConnectionError, ValueError)):
                Bridge(channel).request(0x20, bytes(IDENTIFICATION))
        channel = Mock()
        channel.recv.return_value = ble_packet(7, parent)
        with self.assertRaisesRegex(ValueError, "Invalid diagnostic"):
            Bridge(channel).request(0x20, b"\x1a\x91")
        channel = Mock()
        channel.recv.return_value = ble_packet(7, parent)
        with self.assertRaisesRegex(ValueError, "Too many"):
            Bridge(channel).request(0x20, bytes(IDENTIFICATION))

    def test_gui_shows_submodules_without_replacing_parent_or_labels(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        tester.ecu.set("20 - Central Elect.")
        values = [record[2:].hex() for record in bcm_records()]
        with patch.object(tester.bridge, "send"):
            tester.read_id()
        tester.bridge.events.put("IDS " + json.dumps(values))
        tester.read_events()
        self.assertEqual(tester.software_id.get(), "3C0937049AJ")
        self.assertEqual(tester.revision_id.get(), "2202")
        self.assertEqual(tester.label_part, "3C0937049AJ")
        self.assertIsNone(tester.pending)
        rows = tester.submodule_list.get_children()
        self.assertEqual(len(rows), 2)
        self.assertEqual(tester.submodule_list.item(rows[0], "values")[:4],
                         ("2K1955119C", "0501", "Wischer 060308 021", "0038805"))
        self.assertEqual(tester.submodule_list.item(rows[1], "values")[:4],
                         ("1K0955559AF", "0204", "RLS     190308 046", "0143488"))
        tester.tabs.select(3)
        root.update_idletasks()
        self.assertEqual(tester.tabs.tab(tester.tabs.select(), "text"), "Submodules")
        tester.submodule_list.selection_set(rows[1])
        tester.select_submodule()
        self.assertEqual(bytes.fromhex(tester.submodule_raw.get()), bytes.fromhex(values[2]))
        with patch.object(tester.bridge, "send"):
            tester.read_id()
        self.assertFalse(tester.submodule_list.get_children())
        tester.finish_read("IDS", json.dumps(values))
        tester.ecu.set("07")
        self.assertFalse(tester.submodule_list.get_children())
        with patch.object(tester.bridge, "send"):
            tester.read_id()
        tester.finish_read("IDS", json.dumps([values[0], "5a"]))
        self.assertEqual(tester.identity.get(), "Read failed")
        self.assertIn("failed", tester.submodule_status.get())
