import contextlib
import io
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from replay import Exchange, Reassembler, ReplayTester, exchange_report, load_exchanges, main
from tester import vw_software_id


FIXTURES = Path(__file__).parent / "fixtures"


class ReplayTests(unittest.TestCase):
    def test_discovers_all_ecus_without_counting_retransmissions_as_new_reads(self):
        expected = {
            "ESP.asc": [(2, "02E300050E"), (3, "1K0907379AC")],
            "Door.asc": [(0x23, "1T0959702D"), (0x22, "1T0959701E")],
            "Steering.asc": [
                (5, "1T0909605D"), (7, "1T0920874A"), (9, "1K1909144M"),
                (0x14, "1T0920874A"), (0x1F, "1K0907530L"), (0x2F, "1K0815071T"),
                (0x2C, "1K0907044DA"), (0x2A, "1K0953549BG"),
            ],
        }
        for name, identities in expected.items():
            with self.subTest(name=name):
                exchanges = load_exchanges(FIXTURES / name)
                self.assertEqual([(e.ecu, vw_software_id(e.records[0][2:])[0]) for e in exchanges],
                                 identities)
                self.assertTrue(all(not e.error for e in exchanges))

    def test_pending_continuations_and_submodule_bytes_are_preserved_not_guessed(self):
        esp = load_exchanges(FIXTURES / "ESP.asc")[1]
        self.assertEqual([message[:2] for message in esp.messages],
                         [b"\x80\x03"] * 3 + [b"\x80\x24", b"\x00\x0d"])
        self.assertEqual(esp.records[-1], b"\x5a\x54 MK60      ")
        report, issues = exchange_report(esp)
        self.assertFalse(issues)
        self.assertIn("1K0907379AC", report)
        self.assertIn("ESP FRONT MK60", report)
        self.assertIn("Short coding: 0023238", report)
        self.assertIn(esp.messages[-1].hex(" ").upper(), report)
        self.assertNotIn("Submodule 1:", report)
        steering = load_exchanges(FIXTURES / "Steering.asc")[-1]
        self.assertEqual(len(steering.records), 2)
        self.assertEqual(steering.records[1][18], 0)
        steering_report, steering_issues = exchange_report(steering)
        self.assertFalse(steering_issues)
        self.assertIn("Submodule 1: XXXXXXXXXXX / 0010 / E0221           002", steering_report)
        self.assertIn("Coding: none; WSC / Importer / Equipment: none", steering_report)
        mutated = bytearray(steering.messages[1])
        mutated[23] = 1
        mutated_steering = Exchange(steering.source, steering.ecu, steering.timestamp,
                                    [steering.messages[0], bytes(mutated)])
        self.assertIn("Unrecognized submodule", exchange_report(mutated_steering)[1][0])
        terminal_separator = Exchange(Path("unknown.asc"), 3, 0,
                                      [b"\x80" + esp.messages[3][1:], b"\x00\x01\x5a"])
        self.assertEqual(terminal_separator.records[-1], b"\x5a")
        self.assertTrue(exchange_report(terminal_separator)[1])

    def test_existing_bcm_and_lwr_multi_record_captures(self):
        for name, part in (("BCM.asc", "3C0937049AJ"), ("LWR.asc", "5M0907357A")):
            with self.subTest(name=name):
                exchange = next(e for e in load_exchanges(FIXTURES / name) if not e.error)
                self.assertEqual(len(exchange.records), 3)
                self.assertEqual(vw_software_id(exchange.records[0][2:])[0], part)
                kind, value = exchange.helper_reply()
                self.assertEqual(kind, "IDS")
                self.assertIn(exchange.records[2].hex(" ").upper(), value)
                self.assertFalse(exchange.error)
        self.assertFalse(exchange_report(load_exchanges(FIXTURES / "LWR.asc")[0])[1])

    def test_reassembly_rejects_missing_frames_and_bad_lengths_and_ignores_duplicates(self):
        assembler = Reassembler()
        frame = bytes.fromhex("10 00 02 1A 9B")
        self.assertEqual(assembler.feed(frame), frame[1:])
        self.assertIsNone(assembler.feed(frame))
        with self.assertRaisesRegex(ValueError, "sequence"):
            assembler.feed(bytes.fromhex("12 00 02 5A 9B"))
        assembler = Reassembler()
        assembler.feed(bytes.fromhex("20 00 08 01 02 03 04 05"))
        with self.assertRaisesRegex(ValueError, "sequence"):
            assembler.feed(bytes.fromhex("12 06 07 08"))
        with self.assertRaisesRegex(ValueError, "length"):
            Reassembler().feed(bytes.fromhex("10 00 05 5A 9B"))

    def test_classic_asc_dynamic_ids_and_incomplete_capture_errors(self):
        frames = [
            "0.0 1 200 Rx d 7 03 C0 00 10 00 03 01",
            "0.1 1 203 Rx d 7 00 D0 21 03 56 04 01",
            "0.2 1 456 Rx d 5 10 00 02 1A 9B",
            "0.3 1 300 Rx d 5 10 00 02 AA BB",
            "0.4 1 321 Rx d 5 20 80 30 5A 9B",
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "incomplete.asc"
            path.write_text("base hex timestamps absolute\n" + "\n".join(frames))
            exchange, = load_exchanges(path)
            self.assertEqual(exchange.ecu, 3)
            self.assertIn("End of capture", exchange.error)
            with self.assertRaisesRegex(ValueError, "End of capture"):
                exchange.helper_reply()
            frames[-1] = "0.4 1 321 Rx d 5 10 00 02 5A 9B"
            path.write_text("\n".join(frames))
            exchange, = load_exchanges(path)
            self.assertEqual(exchange.records, [b"\x5a\x9b"])
            self.assertFalse(exchange.error)
            frames[-1] = "0.4 1 321 Rx d 5 10 00 02 5A"
            path.write_text("\n".join(frames))
            with self.assertRaisesRegex(ValueError, r"incomplete.asc:5:"):
                load_exchanges(path)
            path.write_text("base dec timestamps absolute\n")
            with self.assertRaisesRegex(ValueError, "hexadecimal"):
                load_exchanges(path)

    def test_cli_batch_filter_and_failure_exit_codes(self):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.assertEqual(main([str(FIXTURES / "Door.asc")]), 0)
            self.assertIn("2 captured read(s); 0", output.getvalue())
            output.seek(0)
            output.truncate()
            self.assertEqual(main([str(FIXTURES / "Door.asc"), "--ecu", "22"]), 0)
            self.assertIn("1T0959701E", output.getvalue())
            self.assertNotIn("1T0959702D", output.getvalue())
            output.seek(0)
            output.truncate()
            self.assertEqual(main([str(FIXTURES / "Steering.asc"), "--ecu", "2A"]), 0)
            self.assertIn("E0221           002", output.getvalue())
            self.assertIn("1 captured read(s); 0", output.getvalue())
            output.seek(0)
            output.truncate()
            self.assertEqual(main([str(FIXTURES / "Steering.asc")]), 0)
            self.assertIn("8 captured read(s); 0", output.getvalue())
            output.seek(0)
            output.truncate()
            self.assertEqual(main([str(FIXTURES / "ESP.asc")]), 0)
            self.assertIn("2 captured read(s); 0", output.getvalue())
            self.assertEqual(main([str(FIXTURES / "Door.asc"), "--ecu", "03"]), 2)
            self.assertIn("No matching", errors.getvalue())
            self.assertEqual(main([str(FIXTURES / "missing.asc")]), 2)
            self.assertIn("missing.asc", errors.getvalue())

    def test_gui_replays_selected_capture_without_starting_any_ble_helper(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        exchanges = load_exchanges(FIXTURES / "Door.asc") + load_exchanges(FIXTURES / "Steering.asc")
        with patch("tester.subprocess.Popen") as process:
            tester = ReplayTester(root, exchanges)
            self.addCleanup(tester.exit)
            self.assertEqual(tester.software_id.get(), "1T0959702D")
            tester.capture.current(1)
            tester.select_capture()
            self.assertEqual(tester.software_id.get(), "1T0959701E")
            self.assertEqual(tester.coding, "0000181")
            tester.capture.current(len(exchanges) - 1)
            tester.select_capture()
            self.assertEqual(tester.software_id.get(), "1K0953549BG")
            self.assertEqual(tester.submodule_status.get(), "1 submodule(s) reported.")
            rows = tester.submodule_list.get_children()
            self.assertEqual(len(rows), 1)
            self.assertEqual(tester.submodule_list.item(rows[0], "values"),
                             ("XXXXXXXXXXX", "0010", "E0221           002", "", ""))
            self.assertIn("00 30 5A 9B 58", tester.raw_preview.get("1.0", "end"))
            tester.toggle_connection()
            self.assertIsNone(tester.bridge)
            self.assertEqual(str(tester.connect_button.cget("state")), "disabled")
            process.assert_not_called()
        self.assertFalse(tester.send(0x21, 1))
        self.assertIn("no follow-up request", tester.status.get())
        tester.exchange = Exchange(Path("cut.asc"), 3, 0, [b"\x80" + exchanges[0].messages[0][1:]],
                                   error="Missing final reply")
        tester.read_id()
        self.assertEqual(tester.identity.get(), "Read failed")
        self.assertIn("Missing final reply", tester.status.get())
