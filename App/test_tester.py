import csv
import queue
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from labels import (
    decode_coding, decode_long_coding, find_label_file, load_label_profile,
    load_labels, parse_coding_sections, replace_coding_digits,
)

from tester import (
    CLEAR_DTCS, DEFAULT_MODULES, GATEWAY_INSTALLATION, OUTPUT_TEST_END, READ_DTCS, Tester,
    adaptation_read_reply, ascii_id, basic_setting_reply, block_fields, coding_write_reply,
    decode_field, dtc_records, dtc_status_details, gateway_coding, hardware_part_number,
    installation_modules, long_coding_record, module_choices, output_test_reply,
    pack_workshop_id, parse_session_id, positive_data, reply_data, routine_reply,
    sa2_key, security_addend_for, security_key, session_reply, short_coding_record,
    unpack_workshop_id, vag_dtc_code, vag_p_code, vw_identity_details, vw_software_id,
)


OLDER_CLUSTER_ID = bytes.fromhex("5A9B385030393230393330462020B031313003000FA3087971BD38DD"
                                 "4B4F4D4249494E5354522E2056444F2048323520")
GATEWAY_LIST = bytes.fromhex(
    "DD 01 01 00 11 11 15 00 00 02 02 00 00 03 03 00 05 53 19 00 00"
    " 04 13 00 01 44 09 00 05 15 05 00 05 55 06 00 00 22 0A 00 05"
    " 13 0B 00 00 14 0C 00 00 4C 08 00 00 10 1D 00 00 32 18 00 00"
    " 17 07 06 01 25 14 06 01 09 20 02 05 46 21 02 05 42 22 02 01"
    " 52 23 02 01 62 24 02 01 72 25 02 01 36 26 02 00 65 29 02 00"
    " 16 2A 02 05 08 2C 02 01 76 2D 02 00 7D 2E 02 00 26 30 02 00"
    " 69 43 02 01 06 35 02 00 3D 3A 02 00 6D 34 02 00 63 46 02 00"
    " 73 47 02 00 47 53 04 01 75 55 04 00 37 5B 04 01 57 57 04 00"
    " 0F 4F 04 00 56 52 04 01 77 5A 04 01 18 2F 04 00 1C 40 04 00"
    " 5D 4B 04 00 6C 49 04 00 59 41 04 00 4F 28 18 00 19 1F 1A 05"
    " 3C 1C 00 00 5C 1A 00 00 2E 54 04 00 7F 4E 04 00 20 16 00 00"
    " 04 00 F1 02 FF"
)


class LabelTests(unittest.TestCase):
    def test_exact_filename_precedes_verified_alias_and_wrong_variants_do_not_match(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            exact = root / "8p0 920 932 g.LBL"
            exact.touch()
            my8 = root / "8P0-920-xxx-17-MY8.lbl"
            my8.touch()
            my7 = root / "8P0-920-xxx-17-MY7.lbl"
            my7.touch()
            bmm = root / "03G-906-021-BMM-8P-Dash.lbl"
            bmm.touch()
            dirs = (root, root / "missing")

            self.assertEqual(find_label_file("8P0920932G", dirs), exact)
            self.assertEqual(find_label_file("8P0920932H", dirs), my8)
            self.assertEqual(find_label_file("8P0920931E", dirs), my8)
            self.assertEqual(find_label_file("8P0920930Q", dirs), my7)
            self.assertEqual(find_label_file("03G906021JH", dirs), bmm)
            self.assertIsNone(find_label_file("03G906021JK", dirs))
            my8.unlink()
            self.assertIsNone(find_label_file("8P0920932H", dirs))

    def test_reads_legacy_measurement_labels_without_adaptation_rows(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.lbl"
            path.write_bytes(
                b"; sample\r\n003,0,Temperatures\r\n003,1,Coolant,Sensor,Expected 90 \xb0C\r\n"
                b"A003,2,Adaptation\r\nB003,2,Basic Settings\r\n003,4,\"Fan, secondary\"\r\n"
            )
            labels, coding, security = load_labels(path)
        self.assertEqual(coding, [])
        self.assertEqual(security, [])
        self.assertEqual(labels[3].title, "Temperatures")
        self.assertEqual(labels[3].fields, {
            1: ("Coolant Sensor", "Expected 90 \N{DEGREE SIGN}C"),
            4: ("Fan, secondary", ""),
        })


    def test_decodes_coding_only_profile_without_guessing_unknown_flags(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cluster.lbl"
            path.write_text(
                "C00,Cluster Coding\n"
                "C01,??xxx: Equipment\nC02,+04 = Manual Transmission\n"
                "C02,+32 = AFS\n"
                "C03,xx?xx: Country\nC04,0 = Germany / 1 = Rest of World\n"
                "C05,xxx?x: Seat Belt Warning\nC06,0 - No Seat Belt Warning\n"
                "C07,xxxxxx?: Illumination\n"
                "C08,0 = Needles Off / 3 = Needles and Scales On\n"
                "C09,+5 = Washer Fluid Warning\n",
                encoding="utf-8",
            )
            labels, coding, security = load_labels(path)
        self.assertEqual(labels, {})
        self.assertEqual(decode_coding("0261108", coding), [
            "Equipment: 61 - Manual Transmission; AFS; Unrecognized remainder: +25",
            "Country: 1 - Rest of World",
            "Seat Belt Warning: 0 - No Seat Belt Warning",
            "Illumination: 8 - Needles and Scales On; Washer Fluid Warning",
        ])


class ReplyTests(unittest.TestCase):
    def test_gateway_installation_capture_uses_coded_tp2_addresses(self):
        self.assertEqual(set(DEFAULT_MODULES),
                         {(GATEWAY_LIST[i + 1], GATEWAY_LIST[i]) for i in range(1, GATEWAY_LIST[0], 4)})
        choices = module_choices(installation_modules(GATEWAY_LIST))
        self.assertEqual(len(choices), 22)
        self.assertEqual(choices["0A - AWD"], 0x0A)
        self.assertEqual(choices["09 - Steering Assist"], 0x09)
        self.assertEqual(choices["1F - CAN Gateway"], 0x1F)
        self.assertNotIn("02 - Auto Trans", choices)
        self.assertNotIn("00 - Steering Angle", choices)

    def test_gateway_installation_rejects_incomplete_response(self):
        self.assertEqual(installation_modules(b"\x01\xff"), [])
        for data in (b"", GATEWAY_LIST[:-1], GATEWAY_LIST[:-5], b"\x02\x00\xff",
                     GATEWAY_LIST[:-5] + b"\x08\x00\xff"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                installation_modules(data)

    def test_gateway_rejects_inconsistent_coding_records(self):
        data = bytes.fromhex("0181C8F6303930313932100AE9827F46500602F102FF")
        for invalid in (data[:-1], data[:11] + b"\x09" + data[12:], data[:-1] + b"\x00"):
            with self.assertRaisesRegex(ValueError, "record"):
                gateway_coding(invalid, "0192")
        with self.assertRaisesRegex(ValueError, "revision"):
            gateway_coding(data, "0193")

    def test_identification_strips_header_and_shows_nonprintable_bytes(self):
        self.assertEqual(ascii_id(reply_data(b"\x5a\x9b8P0\xff930\0", 0x1A, 0x9B)), "8P0.930")

    def test_wrong_block_and_negative_reply_are_reported(self):
        with self.assertRaisesRegex(ValueError, "Unexpected ECU reply"):
            reply_data(bytes.fromhex("61 02 00"), 0x21, 1)
        with self.assertRaisesRegex(ValueError, "0x31"):
            reply_data(bytes.fromhex("7F 21 31"), 0x21, 1)

    def test_engine_capture_identification(self):
        sw = b"03G906021JH 2075" + bytes.fromhex("03 00 00 AC 08 79 71 BD 38 DD") + b"R4 2,0L EDC G000SG  "
        self.assertEqual(
            vw_identity_details(sw),
            ("SW: 03G906021JH  Rev: 2075  WSC: 80093 222 69422", "0000172"),
        )
        self.assertEqual(vw_identity_details(sw[:25])[1], "")
        hw = bytes.fromhex("5A 91 0E") + b"03G906021AB  \xFF"
        self.assertEqual(hardware_part_number(reply_data(hw, 0x1A, 0x91)), "03G906021AB")
        with self.assertRaisesRegex(ValueError, "length"):
            hardware_part_number(reply_data(hw[:-1], 0x1A, 0x91))

    def test_cluster_hardware_id_with_additional_fields(self):
        data = bytes.fromhex("0E3850303932303933324720202004202020055644442DFF")
        self.assertEqual(hardware_part_number(data), "8P0920932G")
        with self.assertRaisesRegex(ValueError, "length"):
            hardware_part_number(data[:-2] + b"\xff")

    def test_older_cluster_revision_flag_does_not_hide_coding_or_wsc(self):
        data = reply_data(OLDER_CLUSTER_ID, 0x1A, 0x9B)
        self.assertEqual(
            vw_identity_details(data),
            ("SW: 8P0920930F  Rev: 0110  WSC: 80093 222 69422", "0004003"),
        )

    def test_bcm_revision_flag_does_not_hide_parent_part_number(self):
        data = bytes.fromhex(
            "334330393337303439414A20B23230321000000000064622052C426F72646E65747A2D534720202020202048353420"
        )
        self.assertEqual(vw_software_id(data), ("3C0937049AJ", "2202"))
        self.assertIn("SW: 3C0937049AJ  Rev: 2202", vw_identity_details(data)[0])
        self.assertIn("WSC: 01324 785 00200", vw_identity_details(data)[0])
        self.assertEqual(vw_identity_details(data)[1], "")

    def test_parent_without_short_coding_preserves_wsc_and_rejects_bad_coding(self):
        uncoded = bytes(10)
        data = b"1K1909144M  " + b"1901" + uncoded
        self.assertEqual(vw_identity_details(data), ("SW: 1K1909144M  Rev: 1901", ""))
        uncoded = bytes(4) + bytes.fromhex("00 06 46 22 05 2C")
        data = b"1K1909144M  " + b"1901" + uncoded
        self.assertEqual(
            vw_identity_details(data),
            ("SW: 1K1909144M  Rev: 1901  WSC: 01324 785 00200", ""),
        )
        bad = data[:17] + b"\x01" + data[18:]
        self.assertIn("not recognized", vw_identity_details(bad)[0])

    def test_dtc_report_rejects_truncated_and_negative_responses(self):
        self.assertEqual(dtc_records(positive_data(bytes.fromhex("58 01 AB CD 20"), 0x18)), [(0xABCD, 0x20)])
        self.assertEqual(dtc_records(positive_data(bytes.fromhex("58 00"), 0x18)), [])
        self.assertEqual(dtc_records(bytes.fromhex("AB CD 20 00 03 6E")), [(0xABCD, 0x20), (0x0003, 0x6E)])
        self.assertEqual(dtc_records(bytes.fromhex("01 FF FF 88")), [])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            dtc_records(positive_data(bytes.fromhex("58 02 AB CD 20"), 0x18))
        with self.assertRaisesRegex(ValueError, "0x11"):
            positive_data(bytes.fromhex("7F 18 11"), 0x18)

    def test_security_key_adds_constant_and_rejects_bad_seed_length(self):
        self.assertEqual(security_key(bytes.fromhex("12 34 56 78")).hex(" ").upper(),
                         "12 34 8C 9D")
        self.assertEqual(security_key(bytes.fromhex("00 00 00 00")).hex(" ").upper(),
                         "00 00 36 25")
        self.assertEqual(security_key(bytes.fromhex("00 00 01 00")).hex(" ").upper(),
                         "00 00 37 25")
        self.assertEqual(security_key(bytes.fromhex("12 34 56 78"), 20113).hex(" ").upper(),
                         "12 34 A5 09")
        # Table 2 (05/06): addend 0xD18E = 53646; table 1 (03/04): 0x3625 = 13861.
        self.assertEqual(security_addend_for(5), 53646)
        self.assertEqual(security_addend_for(3), 13861)
        self.assertEqual(security_addend_for(1), 13861)
        self.assertEqual(security_key(bytes.fromhex("12 34 56 78"), security_addend_for(5))
                         .hex(" ").upper(), "12 35 28 06")
        with self.assertRaisesRegex(ValueError, "seed length"):
            security_key(b"")
        with self.assertRaisesRegex(ValueError, "seed length"):
            security_key(bytes(5))

    def test_sa2_key_matches_dashfbl_test_vectors(self):
        # First commented SA2 array in tools/dashFbl.c (09D927750JE_1895.sgo).
        sa2 = bytes.fromhex("68 03 81 93 54 41 4A 49 4A 05 87 53 41 4A 49 49 4C")
        self.assertEqual(sa2_key(bytes.fromhex("06 06 06 07"), sa2).hex(" ").upper(), "E3 76 C3 C5")
        self.assertEqual(sa2_key(bytes.fromhex("E9 29 EA 29"), sa2).hex(" ").upper(), "7E D3 F7 F4")
        self.assertEqual(sa2_key(bytes.fromhex("0A 0B 0C 0D"), sa2).hex(" ").upper(), "10 E2 9E 9C")
        self.assertEqual(sa2_key(bytes.fromhex("AB CD EF 00"), sa2).hex(" ").upper(), "AC 38 80 06")
        with self.assertRaisesRegex(ValueError, "Illegal SA2 opcode"):
            sa2_key(bytes.fromhex("01 02 03 04"), bytes.fromhex("FF 4C"))

    def test_sa2_unlock_uses_user_supplied_sa2_hex(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        tester.security_algorithm.set("SA2 (dashFbl)")
        tester.security_algorithm_changed()
        self.assertEqual(str(tester.security_addend_entry.cget("state")), "disabled")
        self.assertEqual(str(tester.security_sa2_entry.cget("state")), "normal")
        tester.security_sa2.set("68 03 81 93 54 41 4A 49 4A 05 87 53 41 4A 49 49 4C")
        with patch.object(tester.bridge, "send") as send:
            tester.request_seed()
            tester.bridge.events.put("OK 67 03 06 06 06 07")
            tester.read_events()
            self.assertIn("Key = SA2(seed)", tester.security_status.get())
            tester.send_key()
            send.assert_called_with(7, 0x27, 4, 0xE3, 0x76, 0xC3, 0xC5)
            self.assertEqual(tester.security_key.get(), "E3 76 C3 C5")

    def test_dtc_codes_and_status_are_decoded(self):
        self.assertEqual(vag_dtc_code(0x023D), "00573")
        self.assertEqual(vag_p_code(0x023D), "")
        self.assertEqual(vag_p_code(0x4000), "P0000")
        self.assertEqual(vag_p_code(0x4401), "P1001")
        self.assertIn("Confirmed", dtc_status_details(0x08))
        self.assertIn("Failed since clear", dtc_status_details(0x20))
        self.assertIn("intermittent", dtc_status_details(0xA8))

    def test_known_measurements_and_unknown_type(self):
        fields = block_fields(bytes.fromhex("01 32 50 05 0A B9 07 14 C8 FF 01 02"))
        self.assertEqual(fields, ("800 rpm", "85 \N{DEGREE SIGN}C", "40 km/h", "Hex FF 01 02"))

    def test_long_cluster_block_decodes_four_fields(self):
        payload = bytes.fromhex("07 00 00 01 00 00 25 00 1E 2C 02 19 25 00 00 25 00 00")
        self.assertEqual(block_fields(payload), ("0 km/h", "0 rpm", "0x1e", "2:25"))

    def test_clock_pads_minutes(self):
        self.assertEqual(decode_field(44, 2, 5), "2:05")
        self.assertEqual(decode_field(44, 2, 0), "2:00")

    def test_cluster_mileage_decodes_in_ten_km_steps(self):
        data = reply_data(bytes.fromhex("61 02 24 92 17"), 0x21, 2)
        self.assertEqual(block_fields(data)[0], "373990 km")

    def test_extended_numeric_and_special_decoders(self):
        self.assertEqual(decode_field(2, 50, 100), "10.0 %")
        self.assertEqual(decode_field(9, 10, 177), "10.0 deg")
        self.assertEqual(decode_field(16, 0xF0, 0xA0), "1010XXXX")
        self.assertEqual(decode_field(33, 0, 3), "300 %")
        self.assertEqual(decode_field(37, 0, 0x07), "WOT")
        self.assertEqual(decode_field(37, 0, 0x11), "0x11")
        self.assertEqual(decode_field(52, 100, 1), "-98 Nm")
        self.assertEqual(decode_field(59, 1, 0), "0.01")
        self.assertEqual(decode_field(63, 0x41, 0x42), "AB?")

    def test_zero_divisors_and_unknown_type(self):
        self.assertEqual(decode_field(50, 0, 129), "100.0 mbar")
        self.assertEqual(decode_field(61, 0, 130), "2.00")
        self.assertEqual(decode_field(0xFF, 1, 2), "Hex FF 01 02")


class DeviceSelectionTests(unittest.TestCase):
    def make_tester(self):
        tester = Tester.__new__(Tester)
        tester.root = Mock()
        tester.demo = False
        tester.gateway_list_loaded = False
        tester.bridge = Mock()
        tester.bridge.events = queue.SimpleQueue()
        tester.status = Mock()
        tester.update_controls = Mock()
        tester.disconnect = Mock(side_effect=lambda message: setattr(tester, "bridge", None))
        return tester

    def test_selects_requested_device_and_displays_connected_name(self):
        tester = self.make_tester()
        bridge = tester.bridge
        bridge.events.put('DEVICES [["KW36_DOBLE", "AA"], ["ESP32_DOBLE", "BB"]]')
        bridge.events.put("READY ESP32_DOBLE")
        with patch("tester.simpledialog.askinteger", return_value=2) as dialog:
            tester.read_events()
        self.assertIn("ESP32_DOBLE (BB)", dialog.call_args.args[1])
        bridge.select_device.assert_called_once_with(1)
        self.assertTrue(tester.ready)
        tester.status.set.assert_called_with("ESP32_DOBLE connected.")

    def test_cancel_selection_disconnects(self):
        tester = self.make_tester()
        bridge = tester.bridge
        bridge.events.put('DEVICES [["KW36_DOBLE", "AA"], ["ESP32_DOBLE", "BB"]]')
        with patch("tester.simpledialog.askinteger", return_value=None):
            tester.read_events()
        tester.disconnect.assert_called_once_with("Connection cancelled.")
        bridge.select_device.assert_not_called()


class DemoGUI(unittest.TestCase):
    def test_gateway_id_follows_up_for_long_coding_and_keeps_id_on_failure(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.ecu.set("1F")
        tester.reset_blocks()
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send", wraps=tester.bridge.send) as send:
            tester.read_id()
            tester.read_events()
            self.assertEqual(send.call_args_list[-2].args, (0x1F, 0x1A, 0x9A))
            send.assert_called_with(0x1F, 0x1A, 0x9F)
        self.assertIn("1F - CAN Gateway", tester.ecu_box.cget("values"))
        self.assertNotIn("02 - Auto Trans", tester.ecu_box.cget("values"))
        self.assertEqual(tester.coding, "E9827F46500602F102")
        self.assertEqual(tester.id_details.get(), "SW: 1K0907530P  Rev: 0192  WSC: 12345 123 12345")
        self.assertEqual((tester.software_id.get(), tester.revision_id.get(), tester.workshop.get()),
                         ("1K0907530P", "0192", "12345 123 12345"))
        self.assertIn("Byte 0:  E9", tester.coding_report.get("1.0", "end-1c"))
        tester.read_id()
        with patch.object(tester.bridge, "send"):
            tester.read_events()
        tester.finish_read("OK", "7F 1A 12")
        tester.read_events()
        self.assertFalse(tester.coding)
        self.assertIn("SW: 1K0907530P", tester.id_details.get())
        self.assertIn("unavailable", tester.id_details.get())
        self.assertIn("0x12", tester.status.get())

    def test_gateway_list_survives_switches_failures_and_unexpected_disconnect(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.ecu.set("1F - CAN Gateway")
        tester.reset_blocks()
        tester.toggle_connection()
        tester.read_events()
        tester.read_id()
        tester.read_events()
        self.assertNotIn("02 - Auto Trans", tester.ecu_box.cget("values"))
        with patch.object(tester.bridge, "send") as send:
            tester.send(*GATEWAY_INSTALLATION)
            tester.finish_read("OK", "5A 9F " + GATEWAY_LIST.hex(" "))
            choices = tester.ecu_box.cget("values")
            tester.ecu.set("0A - AWD")
            tester.reset_blocks()
            tester.read_id()
            send.assert_called_with(0x0A, 0x1A, 0x9B)
            tester.finish_read("OK", "5A 9B 44 45 4D 4F")
            self.assertEqual(tester.ecu_box.cget("values"), choices)
            tester.read_id()
            tester.finish_read("OK", "7F 1A 12")
            self.assertEqual(tester.ecu_box.cget("values"), choices)
        tester.ecu.set("1F - CAN Gateway")
        with patch.object(tester.bridge, "send"):
            tester.read_id()
            tester.finish_read("OK", "7F 1A 12")
        self.assertEqual(tester.ecu_box.cget("values"), choices)
        tester.read_id()
        with patch.object(tester.bridge, "send"):
            tester.read_events()
            tester.finish_read("OK", "7F 1A 12")
            tester.finish_read("OK", "5A 9F 05 01")
        self.assertEqual(tester.ecu_box.cget("values"), choices)
        self.assertIn("Invalid gateway", tester.status.get())
        self.assertIn("previous list retained", tester.status.get())
        tester.disconnect("BLE connection lost")
        self.assertEqual(tester.ecu_box.cget("values"), choices)
        self.assertIn("reconnect to the same vehicle", tester.status.get())
        tester.toggle_connection()
        tester.read_events()
        self.assertEqual(tester.ecu_box.cget("values"), choices)
        self.assertIn("retained from previous connection", tester.status.get())
        tester.toggle_connection()
        self.assertIn("02 - Auto Trans", tester.ecu_box.cget("values"))

    def test_gateway_list_failure_without_previous_read_keeps_defaults(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        tester.ecu.set("1F - CAN Gateway")
        with patch.object(tester.bridge, "send"):
            tester.send(*GATEWAY_INSTALLATION)
            tester.finish_read("OK", "7F 1A 12")
        self.assertIn("02 - Auto Trans", tester.ecu_box.cget("values"))
        self.assertIn("using default list", tester.status.get())

    def test_identification_switches_labels_without_leaking_manual_override(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        self.assertFalse(tester.labels)

        def identify(data):
            with patch.object(tester.bridge, "send"):
                tester.read_id()
            tester.bridge.events.put("OK " + (b"\x5a\x9b" + data).hex())
            tester.read_events()

        with TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "8P0-920-xxx-17-MY8.lbl").write_text("001,1,MY8 Speed\n", encoding="utf-8")
            (folder / "8P0-920-xxx-17-MY7.lbl").write_text("001,1,MY7 Speed\n", encoding="utf-8")
            manual = folder / "manual.lbl"
            manual.write_text("001,1,Manual label\n", encoding="utf-8")
            with patch("tester.LABEL_DIRS", (folder,)):
                late_cluster = b"8P0920932G  0090"
                identify(late_cluster)
                self.assertEqual(tester.live_cards["1"][1][0].cget("text"), "MY8 Speed")
                self.assertTrue(tester.load_profile(manual))
                identify(late_cluster)
                self.assertEqual(tester.live_cards["1"][1][0].cget("text"), "Manual label")

                identify(OLDER_CLUSTER_ID[2:])
                self.assertEqual(tester.live_cards["1"][1][0].cget("text"), "MY7 Speed")
                self.assertEqual(tester.coding_title.get(), "Short coding: 0004003")
                identify(b"8P0920931Z  0090")
                self.assertEqual(tester.live_cards["1"][1][0].cget("text"), "Field 1")
                self.assertIn("8P0920931Z", tester.label_status.get())

    def test_tabs_show_dtc_results_and_clear_stale_data(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        self.assertEqual(
            [tester.tabs.tab(tab, "text") for tab in tester.tabs.tabs()],
            [
                "Measurement blocks", "Error codes", "Coding", "Submodules",
                "Security access", "Adaptation", "Basic settings", "Output tests",
            ],
        )
        tester.toggle_connection()
        tester.read_events()
        tester.send(*READ_DTCS)
        tester.read_events()
        row, = tester.dtc_list.get_children()
        self.assertEqual(
            tester.dtc_list.item(row, "values"),
            ("0x0425", "01061", "-", "Failed since clear; KWP fault type 32", "0x20"),
        )
        with patch("tester.messagebox.askyesno", return_value=True):
            tester.clear_dtcs()
        tester.read_events()
        self.assertFalse(tester.dtc_list.get_children())
        self.assertIn("No DTCs", tester.dtc_status.get())
        tester.send(*READ_DTCS)
        tester.finish_read("OK", "7F 18 11")
        self.assertIn("failed", tester.dtc_status.get())
        tester.show_dtcs([(0x0425, 0x20)])
        tester.ecu.set("01 - Engine")
        self.assertEqual(tester.dtc_status.get(), "DTCs not read.")
        self.assertFalse(tester.dtc_list.get_children())
        self.assertEqual(tester.coding_title.get(), "Coding not available")

    def test_coding_tab_refreshes_when_labels_change(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send"):
            tester.read_id()
        tester.finish_read("OK", OLDER_CLUSTER_ID.hex())
        self.assertEqual((tester.software_id.get(), tester.revision_id.get(), tester.workshop.get()),
                         ("8P0920930F", "0110", "80093 222 69422"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "coding.lbl"
            path.write_text("C01,xxxxxx?: Illumination\nC02,3 = Needles and Scales On\n", encoding="utf-8")
            self.assertTrue(tester.load_profile(path))
            self.assertIn("Needles and Scales On", tester.coding_report.get("1.0", "end-1c"))
        tester.ecu.set("01")
        self.assertEqual(tester.software_id.get(), "")
        self.assertEqual(tester.coding_title.get(), "Coding not available")

    def test_csv_logs_fresh_selected_replies_and_appends_on_restart(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        tester.blocks.selection_set(("1", "3"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "measurements.csv"
            with patch("tester.filedialog.asksaveasfilename", return_value=str(path)):
                tester.toggle_logging()
                tester.toggle_polling()
                tester.read_events()
                tester.cancel_poll_timer()
                tester.poll_next()
                tester.blocks.selection_remove("3")
                tester.read_events()
                tester.cancel_poll_timer()
                tester.pending = (0x21, 1)
                tester.finish_read("OK", "7F 21 31")
                tester.toggle_polling()
                tester.toggle_logging()

                # CSV files need not end in a newline before appending.
                path.write_bytes(path.read_bytes().rstrip(b"\r\n"))
                tester.toggle_logging()
                tester.toggle_polling()
                tester.read_events()
                tester.disconnect("Disconnected")
            with path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertEqual((row["ecu_hex"], row["did"]), ("07", "1"))
                self.assertTrue(row["field_1"].endswith(" rpm"))
                self.assertTrue(row["payload_hex"].startswith("01 32 "))
                self.assertEqual(datetime.fromisoformat(row["timestamp_utc"]).utcoffset(), timedelta(0))
            self.assertNotEqual(rows[0]["payload_hex"], rows[1]["payload_hex"])
            self.assertIsNone(tester.log_file)

    def test_dtc_clear_requires_confirmation_and_readback(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch("tester.messagebox.askyesno", return_value=False):
            tester.clear_dtcs()
        self.assertIsNone(tester.pending)
        with patch.object(tester, "show_dtcs") as report:
            self.assertTrue(tester.send(*READ_DTCS))
            tester.read_events()
            report.assert_called_once_with([(0x0425, 0x20)])
            report.reset_mock()
            with patch("tester.messagebox.askyesno", return_value=True):
                tester.clear_dtcs()
            self.assertEqual(tester.pending, CLEAR_DTCS)
            tester.read_events()
            self.assertIn("Clear acknowledged. ECU 07 reported 0 DTC(s)", tester.status.get())
            report.assert_called_once_with([])

    def test_cluster_clear_replays_live_faults_and_checks_acknowledgment(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send") as send, patch.object(tester, "show_dtcs") as report:
            tester.send(*READ_DTCS)
            send.assert_called_once_with(7, 0x18, 2, 0xFF, 0)
            tester.finish_read("OK", "580705136402326A030B6A00036E01B66A03036A017D2E")
            self.assertEqual(len(report.call_args.args[0]), 7)
            report.reset_mock()
            with patch("tester.messagebox.askyesno", return_value=True):
                tester.clear_dtcs()
                send.assert_called_with(7, 0x14, 0xFF, 0)
                tester.finish_read("OK", "540000")
                self.assertIn("Clear not confirmed", tester.status.get())
                self.assertIsNone(tester.pending)
                tester.clear_dtcs()
            tester.finish_read("OK", "54FF00")
            send.assert_called_with(7, 0x18, 2, 0xFF, 0)
            tester.finish_read("OK", "580205136400036E")
            report.assert_called_once_with([(0x0513, 0x64), (0x0003, 0x6E)])
            self.assertIn("Clear acknowledged. ECU 07 reported 2 DTC(s)", tester.status.get())

    def test_security_access_sends_seed_and_key(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send") as send:
            tester.ecu.set("07 - Instrument cluster")
            tester.request_seed()
            send.assert_called_with(7, 0x27, 3)
            tester.bridge.events.put("OK 67 03 12 34 56 78")
            tester.read_events()
            self.assertEqual(tester.security_seed.get(), "12 34 56 78")
            self.assertIn("Seed received for level 03", tester.security_status.get())
            tester.send_key()
            send.assert_called_with(7, 0x27, 4, 0x12, 0x34, 0x8C, 0x9D)
            tester.bridge.events.put("OK 67 04")
            tester.read_events()
            self.assertEqual(tester.security_key.get(), "12 34 8C 9D")
            self.assertIn("Security access granted for level 04", tester.security_status.get())
            tester.security_level.set("01 - Programming")
            tester.reset_security()
            tester.request_seed()
            send.assert_called_with(7, 0x27, 1)
            tester.bridge.events.put("OK 67 01 12 34 56 78")
            tester.read_events()
            self.assertEqual(tester.security_seed.get(), "12 34 56 78")
            tester.send_key()
            send.assert_called_with(7, 0x27, 2, 0x12, 0x34, 0x8C, 0x9D)
            tester.bridge.events.put("OK 67 02")
            tester.read_events()
            self.assertIn("Security access granted for level 02", tester.security_status.get())
            tester.pending = (0x27, 3)
            tester.finish_read("OK", "7F 27 33")
            self.assertIn("NRC 0x33", tester.security_status.get())
            tester.security_level.set("03 - Adaptation / readout")
            tester.request_seed()
            tester.finish_read("OK", "67 03 00 00 00 00")
            self.assertIn("already unlocked", tester.security_status.get())
            tester.reset_security()
            tester.request_seed()
            tester.finish_read("OK", "67 03 12 34 56 78")
            tester.send_key()
            tester.finish_read("OK", "67 04 E7")
            self.assertIn("Additional status byte 0xE7", tester.security_status.get())
            tester.send_key()
            tester.finish_read("OK", "67 04 00 00")
            self.assertIn("Unexpected ECU reply", tester.security_status.get())
            tester.send_key()
            tester.finish_read("OK", "67 04")
            self.assertIn("Security access granted for level 04", tester.security_status.get())

    def test_single_unlock_button_sends_seed_then_key_for_05_06(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send") as send:
            tester.security_level.set("05 - Table 2 (state 0x14)")
            tester.security_level_changed()
            self.assertEqual(tester.security_addend.get(), "53646")
            self.assertEqual(tester.unlock_button.cget("text"), "Unlock (27 05/06)")
            tester.unlock()
            send.assert_called_once_with(7, 0x27, 5)
            tester.bridge.events.put("OK 67 05 12 34 56 78")
            tester.read_events()
            # Key sent automatically, before any second button press.
            send.assert_called_with(7, 0x27, 6, 0x12, 0x35, 0x28, 0x06)
            self.assertEqual(tester.security_key.get(), "12 35 28 06")
            tester.bridge.events.put("OK 67 06")
            tester.read_events()
            self.assertIn("Security access granted for level 06", tester.security_status.get())
            # All-zero seed: already unlocked, no key sent.
            tester.reset_security()
            tester.unlock()
            send.reset_mock()
            tester.bridge.events.put("OK 67 05 00 00 00 00")
            tester.read_events()
            send.assert_not_called()
            self.assertIn("already unlocked", tester.security_status.get())

    def test_security_addend_is_editable_and_loaded_from_lbl(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        self.assertEqual(tester.security_addend.get(), "13861")
        with patch.object(tester.bridge, "send") as send:
            tester.ecu.set("07 - Instrument cluster")
            tester.request_seed()
            tester.bridge.events.put("OK 67 03 12 34 56 78")
            tester.read_events()
            self.assertIn("seed + 13861", tester.security_status.get())
            tester.security_addend.set("20113")
            tester.send_key()
            send.assert_called_with(7, 0x27, 4, 0x12, 0x34, 0xA5, 0x09)
            tester.security_addend.set("abc")
            tester.send_key()
            self.assertIn("decimal number", tester.security_status.get())
            tester.security_addend.set("12345")
            tester.request_seed()
            tester.pending = (0x27, 3)
            tester.bridge.events.put("OK 67 03 12 34 56 78")
            tester.read_events()
            self.assertIn("seed + 12345", tester.security_status.get())
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cluster.lbl"
            path.write_text(
                "S00,Instrument Cluster (J285) Security Access\n"
                "S01,13861 = Adaptation Enabling\n"
                "001,1,Manual label\n",
                encoding="utf-8",
            )
            self.assertTrue(tester.load_profile(path))
            self.assertIn("13861 (Adaptation Enabling)", tester.security_constants.get())
        with patch.object(tester.bridge, "send") as send:
            tester.security_addend.set("13861")
            tester.request_seed()
            tester.bridge.events.put("OK 67 03 12 34 56 78")
            tester.read_events()
            tester.send_key()
            send.assert_called_with(7, 0x27, 4, 0x12, 0x34, 0x8C, 0x9D)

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
        self.assertEqual(tester.live_cards["3"][0][3].cget("text"), "2:25")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "demo.lbl"
            path.write_text("003,0,Test group\n003,4,Clock\n050,1,Temperature\n", encoding="utf-8")
            self.assertTrue(tester.load_profile(path))
            tester.populate_blocks()
        self.assertEqual(tester.live_cards["3"][1][3].cget("text"), "Clock")
        self.assertEqual(tester.live_cards["3"][0][3].cget("text"), "2:25")
        self.assertEqual(tester.blocks.set("3", "label"), "Test group")
        self.assertTrue(tester.blocks.exists("50"))
        tester.toggle_polling()
        self.assertIsNone(tester.poll_timer)

    def test_session_change_and_stop_session(self):
        self.assertEqual(parse_session_id("89 - VAG Standard Diagnostic"), 0x89)
        self.assertEqual(parse_session_id("0x84"), 0x84)
        self.assertEqual(parse_session_id("83"), 0x83)
        with self.assertRaises(ValueError):
            parse_session_id("1FF")
        self.assertEqual(session_reply(bytes.fromhex("50 85 01"), 0x85), (0x85, b"\x01"))
        with self.assertRaisesRegex(ValueError, "session"):
            session_reply(bytes.fromhex("50 89"), 0x85)

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send", wraps=tester.bridge.send) as send:
            tester.session.set("85 - Programming (Bootloader)")
            tester.change_session()
            send.assert_called_with(7, 0x10, 0x85)
            tester.read_events()
            self.assertIn("0x85", tester.active_session.get())
            self.assertIn("01", tester.active_session.get())
            tester.stop_session()
            send.assert_called_with(7, 0x20)
            tester.read_events()
            self.assertIn("stopped", tester.active_session.get())

    def test_wsc_codec_and_coding_write_flow(self):
        packed = pack_workshop_id(45678, 345, 987654)
        self.assertEqual(packed, bytes.fromhex("78 90 32 B2 B2 6E"))
        self.assertEqual(unpack_workshop_id(packed), (45678, 345, 987654))
        with self.assertRaises(ValueError):
            pack_workshop_id(131072, 0, 0)
        with self.assertRaises(ValueError):
            pack_workshop_id(0, 1024, 0)
        with self.assertRaises(ValueError):
            pack_workshop_id(0, 0, 1048576)

        rec = short_coding_record(4003, b"\xb0110", bytes.fromhex("08 79 71 BD 38 DD"))
        self.assertEqual(len(rec), 14)
        self.assertEqual(rec, bytes.fromhex("08 79 71 BD 38 DD B0 31 31 30 03 00 0F A3"))
        self.assertEqual(coding_write_reply(bytes.fromhex("7B 9A")), b"")
        with self.assertRaises(ValueError):
            coding_write_reply(bytes.fromhex("7B 9B"))
        self.assertEqual(replace_coding_digits("0004003", "xxxxxx?", 8), "0004008")
        self.assertEqual(replace_coding_digits("0004003", "??xxx", 36), "0036003")

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.coding_reinit_ms = 5000
        tester.toggle_connection()
        tester.read_events()

        # Verify flagged SW bytes on older cluster are preserved in 3B 9A write.
        with patch.object(tester.bridge, "send") as send:
            tester.read_id()
            tester.finish_read("OK", OLDER_CLUSTER_ID.hex())
            self.assertTrue(tester.coding_writable())
            self.assertEqual(tester.new_coding.get(), "0004003")
            tester.new_coding.set("0004008")
            with patch("tester.messagebox.askyesno", return_value=True):
                tester.write_coding()
            expected_pdu = (0x3B, 0x9A, *bytes.fromhex("08 79 71 BD 38 DD B0 31 31 30 03 00 0F A8"))
            send.assert_called_with(7, *expected_pdu)
            tester.finish_read("OK", "7B 9A")
            self.assertIsNotNone(tester.coding_timer)
            self.assertIn("7B 9A", tester.coding_status.get())
            tester.root.after_cancel(tester.coding_timer)
            tester.reverify_coding()
            send.assert_called_with(7, 0x1A, 0x9B)
            tester.finish_read("OK", OLDER_CLUSTER_ID.hex())

        # Verify full DemoBridge roundtrip on Engine 01.
        tester.ecu.set("01 - Engine")
        tester.reset_blocks()
        tester.read_id()
        tester.read_events()
        self.assertEqual(tester.coding, "0000172")
        tester.new_coding.set("0000072")
        tester.wsc_var.set("45678")
        tester.importer_var.set("345")
        tester.equipment_var.set("987654")
        with patch("tester.messagebox.askyesno", return_value=True):
            tester.write_coding()
        tester.read_events()
        tester.root.after_cancel(tester.coding_timer)
        tester.reverify_coding()
        tester.read_events()
        self.assertEqual(tester.coding, "0000072")
        self.assertEqual(tester.workshop.get(), "45678 345 987654")

    def test_lbl_profile_loads_adaptation_basic_output_and_redirect(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "8P-17.lbl").write_text(
                "REDIRECT,8P0-920-932-SPECIAL.lbl,8P0-920-932-?\n", encoding="utf-8",
            )
            target = root / "8P0-920-932-SPECIAL.lbl"
            target.write_text(
                "A003,0,Consumption Correction\n"
                "A003,1,Current,Consumption\n"
                "A003,6,Standard Value: 100 %\\nRange: 85...115 %\n"
                "B060,0,Steering Angle Zero\n"
                "B060,1,Adjustment,Status\n"
                "T666,Chime/Buzzer/Gong\n"
                "T1298,Instrument Cluster Lamp Test\n"
                "L01,11463 = Cruise Control Activation\n"
                "LC,01,4~7,10,Right-Hand-Drive\n"
                "LC,00,2,Auto-Lock active\n",
                encoding="utf-8",
            )
            self.assertEqual(find_label_file("8P0920932K", (root,), workshop=0x17), target)
            profile = load_label_profile(target)
            self.assertEqual(profile.adaptations[3].title, "Consumption Correction")
            self.assertEqual(profile.adaptations[3].fields[1], ("Current Consumption", ""))
            self.assertIn("Range: 85...115 %", profile.adaptations[3].notes[0])
            self.assertEqual(profile.basic_settings[60].title, "Steering Angle Zero")
            self.assertEqual(profile.output_tests, {666: "Chime/Buzzer/Gong", 1298: "Instrument Cluster Lamp Test"})
            self.assertEqual(profile.login, ["11463 = Cruise Control Activation"])
            self.assertEqual(
                decode_long_coding("0418", profile.long_coding),
                ["Byte 01 bits 4-7 (0x10): Right-Hand-Drive", "Byte 00 bit 2: Auto-Lock active"],
            )

    def test_adaptation_read_test_save_and_exit_sequences(self):
        state = adaptation_read_reply(bytes.fromhex("71 BA 01 03 01 03 00 64 04 05 0A B9"))
        self.assertEqual((state.status, state.value), (1, 100))
        self.assertEqual(state.fields[0], "85 \N{DEGREE SIGN}C")
        ready = adaptation_read_reply(bytes.fromhex("71 BA 01 03 81"))
        self.assertEqual((ready.status, ready.value), (0x81, None))

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()

        # Verify preamble NRC 0x22 tolerance and initial 81 handshake before channel select.
        sent = []
        tester.bridge.send = lambda ecu, *req: sent.append((ecu, req))
        tester.adapt_channel_var.set("3")
        tester.read_adaptation()
        self.assertEqual(sent[-1], (7, (0x31, 0xB8, 0x00, 0x00)))
        tester.finish_read("OK", "7F 31 22")
        self.assertEqual(sent[-1], (7, (0x31, 0xB8, 0x01, 0x03)))
        tester.finish_read("OK", "71 B8 01 03")
        self.assertEqual(sent[-1], (7, (0x31, 0xBA, 0x01, 0x03)))
        tester.finish_read("OK", "71 BA 01 03 81")
        self.assertEqual(sent[-1], (7, (0x31, 0xB9, 0x01, 0x03, 3)))
        tester.finish_read("OK", "71 B9 01 03")
        self.assertEqual(sent[-1], (7, (0x31, 0xBA, 0x01, 0x03)))
        tester.finish_read("OK", "71 BA 01 03 82 03 00 64 04 36 00 64 FF")
        self.assertEqual(tester.adapt_stored_var.get(), "100  (0x0064)")
        self.assertEqual(tester.adapt_new_var.get(), "100")
        self.assertEqual(tester.adapt_cards[0].cget("text"), "100 count")

        # Test value then save value (already in adaptation mode on channel 3).
        sent.clear()
        tester.adapt_new_var.set("105")
        tester.test_adaptation()
        self.assertEqual(sent[-1], (7, (0x31, 0xB9, 0x01, 0x03, 0x00, 0x69)))
        tester.finish_read("OK", "71 B9 01 03")
        tester.finish_read("OK", "71 BA 01 03 82 03 00 69 FF")
        self.assertEqual(tester.adapt_stored_var.get(), "105  (0x0069)")

        sent.clear()
        tester.set_wsc_inputs(45678, 345, 987654)
        with patch("tester.messagebox.askyesno", return_value=True):
            tester.save_adaptation()
        self.assertEqual(
            sent[-1],
            (7, (0x31, 0xBB, 0x01, 0x03, 0x00, 0x69, *bytes.fromhex("78 90 32 B2 B2 6E"))),
        )
        tester.finish_read("OK", "71 BB 01 03")
        tester.finish_read("OK", "71 BA 01 03 05 03 00 69 FF")
        self.assertEqual(tester.adapt_stored_var.get(), "105  (0x0069)")

        sent.clear()
        tester.exit_adaptation()
        self.assertEqual(sent[-1], (7, (0x32, 0xB8, 0x01, 0x03)))
        tester.finish_read("OK", "72 B8 01 03")
        self.assertIsNone(tester.active_routine)

    def test_basic_settings_and_output_tests_with_lbl(self):
        bs = basic_setting_reply(
            bytes.fromhex("71 BA 00 3C 02 01 32 50 25 00 02 25 00 00 25 00 00"), 0x3C,
        )
        self.assertEqual((bs.group, bs.status), (60, 2))
        self.assertEqual(bs.fields, ("800 rpm", "ADP OK", "", ""))

        ot_end = output_test_reply(bytes.fromhex("71 BA 01 02 03 03 04 AB"))
        self.assertTrue(ot_end.ended)
        self.assertEqual(ot_end.code, OUTPUT_TEST_END)

        # Live 8P cluster active-actuation reply: 71 BA 01 02 02 25 00 00
        ot_running = output_test_reply(bytes.fromhex("71 BA 01 02 02 25 00 00"))
        self.assertEqual((ot_running.status, ot_running.code, ot_running.active, ot_running.ended),
                         (0x02, None, True, False))
        ot_selected = output_test_reply(bytes.fromhex("71 BA 01 02 09 03 04 7E FF"))
        self.assertEqual((ot_selected.status, ot_selected.code, ot_selected.active),
                         (0x09, 0x047E, False))
        with self.assertRaisesRegex(ValueError, "Unexpected output test reply"):
            output_test_reply(bytes.fromhex("71 BA 01 02 02 AA"))

        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()

        with TemporaryDirectory() as directory:
            lbl = Path(directory) / "cluster.lbl"
            lbl.write_text(
                "B060,0,Steering Angle Adjustment\n"
                "B060,4,Adjustment Status\n"
                "T666,Chime/Buzzer/Gong\n"
                "T694,Switch and Instrument Lighting\n",
                encoding="utf-8",
            )
            self.assertTrue(tester.load_profile(lbl))

        # Basic settings read -> step (ON/OFF/Next) -> write/save -> stop in DemoBridge
        tester.basic_group_var.set("60")
        tester.read_basic_setting()
        tester.read_events()
        self.assertEqual(tester.basic_cards[3].cget("text"), "Test OFF")
        tester.step_basic_setting()
        tester.read_events()
        self.assertEqual(tester.basic_cards[3].cget("text"), "ADP OK")
        tester.step_basic_setting()
        tester.read_events()
        self.assertEqual(tester.basic_cards[3].cget("text"), "Test OFF")
        tester.write_basic_setting()
        tester.read_events()
        self.assertEqual(tester.basic_cards[3].cget("text"), "ADP OK")
        tester.stop_basic_setting()
        tester.read_events()
        self.assertIn("stopped", tester.basic_status_var.get())

        # Output test start -> 2-press cycle -> selective activation (01 07) -> stop in DemoBridge
        with TemporaryDirectory() as directory:
            unknown_log = Path(directory) / "unknown-replies.jsonl"
            with patch("tester.UNKNOWN_REPLY_LOG", unknown_log):
                tester.demo = False
                tester.start_output_test()
                tester.read_events()
                self.assertIn("Chime/Buzzer/Gong", tester.output_current_var.get())
                self.assertEqual(tester.output_list.selection(), ("666",))
                tester.activate_output_test()  # Press 1: activates 666 -> 71 BA 01 02 02 25 00 00
                tester.read_events()
                self.assertIn("Chime/Buzzer/Gong", tester.output_current_var.get())
                self.assertIn("ACTIVE", tester.output_current_var.get())
                self.assertFalse(unknown_log.exists())
                tester.activate_output_test()  # Press 2: stops 666 & advances to 694
                tester.read_events()
                self.assertIn("Switch and Instrument Lighting", tester.output_current_var.get())
                self.assertEqual(tester.output_list.selection(), ("694",))
                tester.output_code_var.set("694")
                tester.activate_selected_output_test()  # Enters & activates 01 07 02 B6
                tester.read_events()
                self.assertEqual(tester.active_routine, ("output_selective", 7))
                self.assertIn("Switch and Instrument Lighting", tester.output_current_var.get())
                self.assertIn("ACTIVE", tester.output_current_var.get())
                tester.activate_output_test()  # Second 31 B9 01 07 stops selective test -> 04 AB
                tester.read_events()
                self.assertIn("0x04AB", tester.output_current_var.get())
                tester.stop_output_test()
                tester.read_events()
                self.assertEqual(tester.output_current_var.get(), "Stopped")
                self.assertFalse(unknown_log.exists())
                tester.demo = True

    def test_interactive_lbl_coding_assistant_updates_new_coding_and_preview(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No Tk display: {error}")
        root.withdraw()
        tester = Tester(root, demo=True)
        self.addCleanup(tester.exit)
        tester.toggle_connection()
        tester.read_events()
        with patch.object(tester.bridge, "send"):
            tester.read_id()
            tester.finish_read("OK", OLDER_CLUSTER_ID.hex())
        with TemporaryDirectory() as directory:
            lbl = Path(directory) / "cluster.lbl"
            lbl.write_text(
                "C01,??xxx: Equipment\n"
                "C02,+04 = Manual Transmission\n"
                "C03,+32 = AFS\n"
                "C04,xx?xx: Country\n"
                "C05,0 = Germany / 1 = Rest of World\n"
                "C06,xxxxxx?: Illumination\n"
                "C07,0 = Needles Off / 3 = Needles and Scales On\n"
                "C08,+5 = Washer Fluid Warning\n",
                encoding="utf-8",
            )
            self.assertTrue(tester.load_profile(lbl))
        self.assertEqual(len(tester.coding_section_controls), 3)
        # Toggle +04 and +32 flags -> 36 in ??xxx
        _, equip_sec, flag_vars, _ = tester.coding_section_controls[0]
        flag_vars[0][1].set(True)
        flag_vars[1][1].set(True)
        tester._apply_bitflag_section(equip_sec, flag_vars)
        self.assertEqual(tester.new_coding.get(), "0036003")
        self.assertIn("Proposed coding (0036003):", tester.coding_report.get("1.0", "end-1c"))
        # Toggle +5 Washer Fluid Warning on xxxxxx? (3 + 5 = 8)
        _, illum_sec, choice_var, flag_pair = tester.coding_section_controls[2]
        flag_pair[1].set(True)
        tester._apply_choice_section(illum_sec, choice_var, flag_pair)
        self.assertEqual(tester.new_coding.get(), "0036008")


if __name__ == "__main__":
    unittest.main()
