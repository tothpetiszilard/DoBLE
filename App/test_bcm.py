import json
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from linux.ble_bridge import Bridge
from tester import IDENTIFICATION, Tester, submodule_identification


def captured_records(name, start, end, expected=3):
    message = bytearray()
    records = []
    for line in (Path(__file__).parent / "fixtures" / name).read_text().splitlines():
        fields = line.split()
        if (len(fields) < 10 or fields[1] != "CANFD" or fields[4] != "300"
                or not start < float(fields[0]) < end):
            continue
        frame = bytes.fromhex(" ".join(fields[9:9 + int(fields[8])]))
        if frame[0] >> 4 > 3:
            continue
        message.extend(frame[1:])
        if frame[0] & 0x10:
            if len(message) - 2 != int.from_bytes(message[:2], "big") & 0x7FFF:
                raise ValueError(f"Incomplete {name} fixture message")
            if message[2:] != b"\x5a":
                records.append(bytes(message))
            message.clear()
    if message or len(records) != expected:
        raise ValueError(f"Incomplete {name} fixture sequence")
    return records


def bcm_records():
    return captured_records("BCM.asc", 7.4, 9.0)


def ble_packet(status, payload, ecu=0x20):
    return b"DBLE" + bytes((0x83, 1, status, ecu, 0x1A, len(payload))) + payload


class BcmIdentificationTests(unittest.TestCase):
    def test_decodes_captured_submodule_fields(self):
        parent, wiper, sensor = bcm_records()
        self.assertEqual(parent[:2], b"\x80\x30")
        self.assertEqual(sensor[:2], b"\x00\x30")
        wiper = submodule_identification(wiper[2:], 1)
        sensor = submodule_identification(sensor[2:], 2)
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
                submodule_identification(invalid, 1)

    def test_decodes_lwr_modules_with_identical_markers_and_part_numbers(self):
        records = captured_records("LWR.asc", 16.05, 16.52)
        modules = [submodule_identification(record[2:], number)
                   for number, record in enumerate(records[1:], 1)]
        self.assertEqual(
            [(m.number, m.part, m.revision, m.component, m.coding, m.workshop) for m in modules],
            [(1, "1K0941329", "0002", "AFS-Lst.-Modul l", "0000050", "01324 785 00200"),
             (2, "1K0941329", "0002", "AFS-Lst.-Modul r", "0000050", "01324 785 00200")],
        )

    def test_decodes_uncoded_steering_submodule_and_rejects_nonzero_coding_for_marker_zero(self):
        steering_submodule = bytes.fromhex(
            "5A 9B 58 58 58 58 58 58 58 58 58 58 58 20 B0 30 31 30"
            " 00 00 00 00 00 00 00 00 00 00"
            " 45 30 32 32 31 20 20 20 20 20 20 20 20 20 20 20 30 30 32 20"
        )
        module = submodule_identification(steering_submodule, 1)
        self.assertEqual(
            (module.number, module.part, module.revision, module.component, module.coding, module.workshop),
            (1, "XXXXXXXXXXX", "0010", "E0221           002", "", ""),
        )
        with_wsc = bytearray(steering_submodule)
        with_wsc[22:28] = bytes.fromhex("00 06 46 22 05 2C")
        module_with_wsc = submodule_identification(bytes(with_wsc), 1)
        self.assertEqual((module_with_wsc.coding, module_with_wsc.workshop), ("", "01324 785 00200"))
        invalid_coding = bytearray(steering_submodule)
        invalid_coding[21] = 1
        with self.assertRaises(ValueError):
            submodule_identification(bytes(invalid_coding), 1)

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

    def test_esp_split_identification_merges_without_creating_submodule(self):
        esp_records = [
            record[2:] for record in captured_records("ESP.asc", 10.12, 10.60, expected=5)
            if record[2:] != b"\x7f\x1a\x78"
        ]
        self.assertEqual(len(esp_records), 2)
        stream = ble_packet(7, esp_records[0], ecu=0x03) + ble_packet(0, esp_records[1], ecu=0x03)
        channel = Mock()
        channel.recv.side_effect = [stream]
        result = Bridge(channel).request(0x03, bytes(IDENTIFICATION))
        kind, _, value = result.partition(" ")
        self.assertEqual(kind, "IDS")
        self.assertEqual([bytes.fromhex(item) for item in json.loads(value)], esp_records)

        # A leading 5A continuation without a preceding 5A 9B record must be rejected.
        bad_channel = Mock()
        bad_channel.recv.side_effect = [ble_packet(7, esp_records[1], ecu=0x03)]
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            Bridge(bad_channel).request(0x03, bytes(IDENTIFICATION))

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.ecu.set("03 - ABS Brakes")
        tester.pending = IDENTIFICATION
        tester.last_ecu = 0x03
        tester.finish_read(kind, value)
        self.assertEqual(tester.software_id.get(), "1K0907379AC")
        self.assertEqual(tester.revision_id.get(), "0101")
        self.assertEqual(tester.coding, "0023238")
        self.assertEqual(tester.workshop.get(), "01324 785 00200")
        self.assertIn("ESP FRONT MK60", tester.identity.get())
        self.assertFalse(tester.submodule_list.get_children())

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


class LwrIdentificationTests(unittest.TestCase):
    def setUp(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        self.tester = Tester(root, demo=True)
        self.addCleanup(self.tester.exit)
        self.tester.toggle_connection()
        self.tester.read_events()
        self.tester.demo = False
        self.tester.ecu.set("06 - Headlight Range")
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.log_path = Path(directory.name) / "diagnostics" / "unknown-replies.jsonl"
        capture_path = patch("tester.UNKNOWN_REPLY_LOG", self.log_path)
        capture_path.start()
        self.addCleanup(capture_path.stop)
        self.records = [record[2:] for record in captured_records("LWR.asc", 16.05, 16.52)]

    def read(self, kind="IDS", value=None):
        if value is None:
            value = json.dumps([record.hex(" ").upper() for record in self.records])
        with patch.object(self.tester.bridge, "send") as send:
            self.tester.read_id()
            self.tester.finish_read(kind, value)
        send.assert_called_once()
        return value

    def make_unknown(self):
        record = bytearray(self.records[1])
        record[18] = 0x7E
        self.records[1] = bytes(record)

    def test_lwr_capture_through_bridge_and_gui(self):
        framed = captured_records("LWR.asc", 16.05, 16.52)
        self.assertEqual([record[:2] for record in framed], [b"\x80\x30", b"\x80\x30", b"\x00\x30"])
        stream = b"".join(ble_packet(status, record, ecu=6)
                          for status, record in zip((7, 7, 0), self.records))
        channel = Mock()
        channel.recv.side_effect = [stream[:23], stream[23:81], stream[81:]]
        kind, _, value = Bridge(channel).request(6, bytes(IDENTIFICATION)).partition(" ")
        self.assertEqual(kind, "IDS")
        self.assertEqual([bytes.fromhex(record) for record in json.loads(value)], self.records)
        channel.sendall.assert_called_once()
        self.read(kind, value)
        tester = self.tester
        self.assertEqual((tester.software_id.get(), tester.revision_id.get(), tester.coding),
                         ("5M0907357A", "0001", "3293188"))
        self.assertEqual(tester.label_part, "5M0907357A")
        self.assertIn("AFS-Steuergeraet", tester.identity.get())
        self.assertEqual(tester.workshop.get(), "01324 785 00200")
        modules = list(tester.submodule_records.values())
        self.assertEqual(
            [(m.number, m.part, m.revision, m.component, m.coding, m.workshop) for m in modules],
            [(1, "1K0941329", "0002", "AFS-Lst.-Modul l", "0000050", "01324 785 00200"),
             (2, "1K0941329", "0002", "AFS-Lst.-Modul r", "0000050", "01324 785 00200")],
        )
        self.assertEqual([m.raw for m in modules], self.records[1:])
        self.assertFalse(self.log_path.exists())

    def test_unknown_module_preserves_parent_other_modules_and_complete_reply(self):
        self.make_unknown()
        value = self.read()
        tester = self.tester
        self.assertEqual(tester.software_id.get(), "5M0907357A")
        self.assertEqual(tester.label_part, "5M0907357A")
        self.assertEqual(tester.coding, "3293188")
        rows = tester.submodule_list.get_children()
        self.assertEqual(len(rows), 2)
        self.assertEqual(tester.submodule_list.item(rows[0], "values"),
                         ("1K0941329", "0002", "Unrecognized layout", "", ""))
        self.assertEqual(tester.submodule_list.item(rows[1], "values")[2], "AFS-Lst.-Modul r")
        self.assertIn("1 unrecognized", tester.submodule_status.get())
        self.assertIn("unrecognized", tester.status.get())
        tester.submodule_list.selection_set(rows[0])
        tester.select_submodule()
        self.assertEqual(bytes.fromhex(tester.submodule_raw.get()), self.records[1])
        saved = json.loads(self.log_path.read_text())
        self.assertEqual(saved["ecu_hex"], "06")
        self.assertEqual(saved["ecu_selection"], "06 - Headlight Range")
        self.assertEqual(saved["request_hex"], "1A 9B")
        self.assertEqual(saved["response_kind"], "IDS")
        self.assertEqual(saved["response"], value)
        self.assertIn("Submodule 1", saved["reason"])
        self.assertTrue(saved["timestamp_utc"].endswith("+00:00"))
        self.assertIn(str(self.log_path), tester.capture_status.get())
        self.read()
        self.assertEqual(len(self.log_path.read_text().splitlines()), 1)
        self.records[2] = self.records[1]
        self.read()
        self.assertEqual(len(self.log_path.read_text().splitlines()), 2)

    def test_malformed_sequences_save_original_output(self):
        for value in ("not JSON", json.dumps([self.records[0].hex(), "5A"]),
                      json.dumps([self.records[0].hex(), "not hex"])):
            with self.subTest(value=value):
                self.read(value=value)
                self.assertEqual(self.tester.identity.get(), "Read failed")
                saved = json.loads(self.log_path.read_text().splitlines()[-1])
                self.assertEqual(saved["response_kind"], "IDS")
                self.assertEqual(saved["response"], value)
                self.assertTrue(saved["reason"])
        self.assertEqual(len(self.log_path.read_text().splitlines()), 3)

    def test_save_failure_is_visible_and_retry_does_not_discard_record(self):
        self.make_unknown()
        self.log_path.mkdir(parents=True)
        self.read()
        self.assertIn("Could not save unknown reply", self.tester.capture_status.get())
        self.assertEqual(self.tester.software_id.get(), "5M0907357A")
        self.assertEqual(len(self.tester.submodule_records), 2)
        self.log_path.rmdir()
        self.read()
        self.assertIn("Unknown reply saved", self.tester.capture_status.get())
        self.assertIn("Submodule 1", json.loads(self.log_path.read_text())["reason"])

    def test_unknown_parent_layout_is_saved_even_without_parse_exception(self):
        value = b"\x5a\x9bUNKNOWN".hex()
        self.read("OK", value)
        self.assertIn("not recognized", self.tester.id_note.get())
        saved = json.loads(self.log_path.read_text())
        self.assertEqual(saved["response_kind"], "OK")
        self.assertEqual(saved["response"], value)
        self.assertIn("Part number", saved["reason"])

    def test_normal_negative_responses_and_demo_data_are_not_logged(self):
        self.read("OK", "7F 1A 12")
        self.assertIn("NRC 0x12", self.tester.status.get())
        self.assertFalse(self.log_path.exists())
        self.tester.demo = True
        self.make_unknown()
        self.read()
        self.assertIn("unrecognized", self.tester.submodule_status.get())
        self.assertFalse(self.log_path.exists())
