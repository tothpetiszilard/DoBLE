import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from labels import load_labels

from tester import Tester, ascii_id, block_fields, reply_data


class LabelTests(unittest.TestCase):
    def test_reads_legacy_measurement_labels_without_adaptation_rows(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.lbl"
            path.write_bytes(
                b"; sample\r\n003,0,Temperatures\r\n003,1,Coolant,Sensor,Expected 90 \xb0C\r\n"
                b"A003,2,Adaptation\r\nB003,2,Basic Settings\r\n003,4,\"Fan, secondary\"\r\n"
            )
            labels = load_labels(path)
        self.assertEqual(labels[3].title, "Temperatures")
        self.assertEqual(labels[3].fields, {
            1: ("Coolant Sensor", "Expected 90 \N{DEGREE SIGN}C"),
            4: ("Fan, secondary", ""),
        })


class ReplyTests(unittest.TestCase):
    def test_identification_strips_header_and_shows_nonprintable_bytes(self):
        self.assertEqual(ascii_id(reply_data(b"\x5a\x9b8P0\xff930\0", 0x1A, 0x9B)), "8P0.930")

    def test_wrong_block_and_negative_reply_are_reported(self):
        with self.assertRaisesRegex(ValueError, "Unexpected ECU reply"):
            reply_data(bytes.fromhex("61 02 00"), 0x21, 1)
        with self.assertRaisesRegex(ValueError, "0x31"):
            reply_data(bytes.fromhex("7F 21 31"), 0x21, 1)

    def test_known_measurements_and_unknown_type(self):
        fields = block_fields(bytes.fromhex("01 32 50 05 0A B9 07 14 C8 FF 01 02"))
        self.assertEqual(fields, ("800.00 rpm", "85.00 \N{DEGREE SIGN}C", "40.00 km/h", "Hex FF 01 02"))

    def test_long_cluster_block_decodes_four_fields(self):
        payload = bytes.fromhex("07 00 00 01 00 00 25 00 1E 2C 02 19 25 00 00 25 00 00")
        self.assertEqual(block_fields(payload), ("0.00 km/h", "0.00 rpm", "Hex 25 00 1E", "02:25"))


class DemoGUI(unittest.TestCase):
    def test_reads_identity_and_cycles_selected_blocks(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        tester.read_id()
        tester.read_events()
        self.assertEqual(tester.identity.get(), "DEMO ECU 07")

        tester.blocks.selection_set(("1", "3"))
        tester.show_selection()
        tester.toggle_polling()
        self.assertEqual(tester.pending, (0x21, 1))
        tester.read_events()
        tester.cancel_poll_timer()
        tester.poll_next()
        self.assertEqual(tester.pending, (0x21, 3))
        tester.read_events()
        self.assertEqual(tester.blocks.set("1", "status"), "OK")
        self.assertEqual(tester.blocks.set("3", "status"), "OK")
        tester.cancel_poll_timer()
        tester.blocks.focus("3")
        payload = "07 00 00 01 00 00 25 00 1E 2C 02 19 25 00 00 25 00 00"
        tester.pending = (0x21, 3)
        tester.finish_read("OK", "61 03 " + payload)
        self.assertEqual(tester.live_cards["3"][0][3].cget("text"), "02:25")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "demo.lbl"
            path.write_text("003,0,Test group\n003,4,Clock\n050,1,Temperature\n", encoding="utf-8")
            self.assertTrue(tester.load_profile(path))
            tester.populate_blocks()
        tester.blocks.focus("3")
        tester.show_payload()
        details = tester.payload_view.get("1.0", "end-1c")
        self.assertIn("4. Clock: 02:25", details)
        self.assertEqual(tester.live_cards["3"][1][3].cget("text"), "Clock")
        self.assertEqual(details.splitlines()[-1], payload)
        self.assertEqual(tester.blocks.set("3", "label"), "Test group")
        self.assertTrue(tester.blocks.exists("50"))
        tester.toggle_polling()
        self.assertIsNone(tester.poll_timer)


if __name__ == "__main__":
    unittest.main()
