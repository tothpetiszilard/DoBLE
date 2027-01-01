import asyncio
import io
import unittest
from unittest.mock import AsyncMock, Mock, patch

from linux.ble_bridge import (
    Bridge, ChannelSendError, HELLO, LE_PUBLIC_ADDRESS_TYPE,
    bind_le_l2cap_socket, discover, discover_with_timeout, ensure_bonded, main,
    parse_request, request_with_reconnect,
)


class LinuxBridgeTests(unittest.TestCase):
    def test_ensure_bonded_skips_when_already_bonded(self):
        self.assertIsNone(
            asyncio.run(ensure_bonded("/org/bluez/hci0/dev_00", {"Paired": True, "Bonded": True}))
        )
        self.assertIsNone(asyncio.run(ensure_bonded(None, {})))

    def test_discover_combines_connected_and_advertised_devices(self):
        async def connected():
            return [("/org/bluez/hci0/dev_00", {
                "Name": "KW36_DOBLE",
                "Address": "00:60:37:33:AE:DB",
                "AddressType": "public",
                "Paired": True,
                "Bonded": True,
                "Connected": True,
            })]

        fake_bleak = Mock()
        esp = Mock(name="esp")
        esp.name = "ESP32_DOBLE"
        esp.address = "11:22:33:44:55:66"
        esp.details = {"path": "/esp", "props": {"AddressType": "random"}}
        adv = Mock(local_name="ESP32_DOBLE")
        fake_bleak.BleakScanner.discover = AsyncMock(return_value={esp.address: (esp, adv)})
        with patch.dict("sys.modules", {"bleak": fake_bleak}), \
                patch("linux.ble_bridge.find_connected_devices", connected):
            devices = asyncio.run(discover())
        fake_bleak.BleakScanner.discover.assert_awaited_once_with(timeout=15, return_adv=True)
        self.assertEqual([(name, address) for name, address, _, _ in devices], [
            ("KW36_DOBLE", "00:60:37:33:AE:DB"), ("ESP32_DOBLE", "11:22:33:44:55:66"),
        ])

    def test_selection_connects_only_chosen_device(self):
        devices = [
            ("KW36_DOBLE", "AA", "/kw", {"AddressType": "public"}),
            ("ESP32_DOBLE", "BB", "/esp", {"AddressType": "random"}),
        ]
        bridge = Mock()
        with patch("linux.ble_bridge.discover_with_timeout", new_callable=AsyncMock, return_value=devices), \
                patch("linux.ble_bridge.ensure_bonded", new_callable=AsyncMock) as bond, \
                patch("linux.ble_bridge.connect_bridge", return_value=bridge) as connect, \
                patch("sys.stdin", io.StringIO("SELECT 1\n")), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            main()
        bond.assert_not_awaited()
        connect.assert_called_once_with(("BB", 2))
        self.assertIn('["ESP32_DOBLE", "BB"]', output.getvalue())
        self.assertIn("READY ESP32_DOBLE", output.getvalue())
        bridge.close.assert_called_once()

    def test_single_device_connects_without_selection(self):
        devices = [("KW36_DOBLE", "BB", "/kw", {})]
        with patch("linux.ble_bridge.discover_with_timeout", new_callable=AsyncMock, return_value=devices), \
                patch("linux.ble_bridge.ensure_bonded", new_callable=AsyncMock) as bond, \
                patch("linux.ble_bridge.connect_bridge", return_value=Mock()) as connect, \
                patch("sys.stdin", io.StringIO()), patch("sys.stdout", new_callable=io.StringIO) as output:
            main()
        bond.assert_awaited_once_with("/kw", {})
        connect.assert_called_once_with(("BB", 1))
        self.assertEqual(output.getvalue(), "READY KW36_DOBLE\n")

    def test_invalid_selection_fails_without_connecting(self):
        devices = [("KW36_DOBLE", "AA", "/kw", {}), ("ESP32_DOBLE", "BB", "/esp", {})]
        with patch("linux.ble_bridge.discover_with_timeout", new_callable=AsyncMock, return_value=devices), \
                patch("linux.ble_bridge.connect_bridge") as connect, \
                patch("sys.stdin", io.StringIO("SELECT 2\n")), patch("sys.stdout", new_callable=io.StringIO):
            with self.assertRaisesRegex(ValueError, "Invalid tester selection"):
                main()
        connect.assert_not_called()

    def test_discovery_startup_timeout(self):
        async def wait_forever():
            await asyncio.Future()

        with patch("linux.ble_bridge.discover", wait_forever), \
                patch("linux.ble_bridge.DISCOVERY_TIMEOUT", 0.001):
            with self.assertRaisesRegex(TimeoutError, "initializing Bluetooth discovery"):
                asyncio.run(discover_with_timeout())

    def test_discovery_reports_no_matching_testers(self):
        fake_bleak = Mock()
        fake_bleak.BleakScanner.discover = AsyncMock(return_value={})
        with patch.dict("sys.modules", {"bleak": fake_bleak}), \
                patch("linux.ble_bridge.find_connected_devices", new_callable=AsyncMock, return_value=[]):
            with self.assertRaisesRegex(TimeoutError, "KW36_DOBLE or ESP32_DOBLE"):
                asyncio.run(discover())

    def test_le_credit_based_socket_mode(self):
        channel = Mock()
        bind_le_l2cap_socket(channel)
        channel.bind.assert_called_once_with(
            ("00:00:00:00:00:00", 0, 0, LE_PUBLIC_ADDRESS_TYPE)
        )

    def test_parse_request_accepts_any_kwp_request(self):
        self.assertEqual(parse_request("07 1A 9B"), (7, b"\x1a\x9b"))
        self.assertEqual(parse_request("07 21 01"), (7, b"\x21\x01"))
        self.assertEqual(parse_request("1F 1A 9A"), (31, b"\x1a\x9a"))
        self.assertEqual(parse_request("1F 1A 9F"), (31, b"\x1a\x9f"))
        self.assertEqual(parse_request("07 14 FF 00"), (7, b"\x14\xff\x00"))
        self.assertEqual(parse_request("07 27 03"), (7, b"\x27\x03"))
        self.assertEqual(parse_request("07 27 01"), (7, b"\x27\x01"))
        self.assertEqual(parse_request("07 27 04 12 34 56 78"),
                         (7, b"\x27\x04\x12\x34\x56\x78"))
        # No KWP whitelist: any SID / length (including 05/06 and non-1F 1A 9A/9F) passes.
        for line, expected in (
            ("07 14 FF 01", (7, b"\x14\xff\x01")),
            ("07 14 FF 00 00", (7, b"\x14\xff\x00\x00")),
            ("07 1A 9A", (7, b"\x1a\x9a")),
            ("07 1A 9F", (7, b"\x1a\x9f")),
            ("07 00 01", (7, b"\x00\x01")),
            ("07 27 05", (7, b"\x27\x05")),
            ("07 27 06 12 34 56 78", (7, b"\x27\x06\x12\x34\x56\x78")),
            ("07 27 03 00", (7, b"\x27\x03\x00")),
            ("07 27 05 12 34 56 78", (7, b"\x27\x05\x12\x34\x56\x78")),
            ("07 27 04 12 34 56", (7, b"\x27\x04\x12\x34\x56")),
            ("07 10 89", (7, b"\x10\x89")),
            ("07 3E", (7, b"\x3e")),
        ):
            with self.subTest(line=line):
                self.assertEqual(parse_request(line), expected)
        for line in ("07", "07 -1 01", "07 100 01", "07 ZZ 01", ""):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_request(line)

    def test_handshake_and_fragmented_reply(self):
        channel = Mock()
        hello_reply = HELLO[:4] + b"\x81" + HELLO[5:] + b"\x01\x00\x00\x00\x00\x00"
        reply = bytes.fromhex("44 42 4c 45 83 01 00 07 1a 04 5a 9b 41 42")
        channel.recv.side_effect = [hello_reply[:4], hello_reply[4:], reply[:3], reply[3:11], reply[11:]]
        bridge = Bridge(channel)
        bridge.handshake()
        self.assertEqual(bridge.request(7, b"\x1a\x9b"), "OK 5A9B4142")
        self.assertEqual(channel.sendall.call_args_list[0].args, (HELLO,))
        self.assertEqual(channel.sendall.call_args_list[1].args,
                         (bytes.fromhex("44 42 4c 45 03 01 07 02 1a 9b"),))

    def test_esp32_handshake_accepted(self):
        channel = Mock()
        esp32_reply = HELLO[:4] + b"\x81" + HELLO[5:] + b"\x02\x00\x01\x00\x01\x00"
        channel.recv.return_value = esp32_reply
        bridge = Bridge(channel)
        bridge.handshake()
        self.assertEqual(channel.sendall.call_args_list, [((HELLO,), {})])

    def test_repeated_handshake_keeps_idle_channel_valid(self):
        channel = Mock()
        hello_reply = HELLO[:4] + b"\x81" + HELLO[5:] + b"\x01\x00\x00\x00\x00\x00"
        channel.recv.return_value = hello_reply
        bridge = Bridge(channel)
        bridge.handshake()
        bridge.handshake()
        self.assertEqual(channel.sendall.call_args_list, [((HELLO,), {}), ((HELLO,), {})])

    def test_idle_read_reconnects_and_retries_once(self):
        stale = Mock()
        stale.target = ("AA", 2)
        stale.request.side_effect = ChannelSendError("stale socket")
        recovered = Mock()
        recovered.request.return_value = "OK 5A9B"
        with patch("linux.ble_bridge.connect_bridge", return_value=recovered) as connect:
            bridge, response = request_with_reconnect(stale, 7, b"\x1a\x9b")
        connect.assert_called_once_with(("AA", 2))
        self.assertIs(bridge, recovered)
        self.assertEqual(response, "OK 5A9B")
        stale.close.assert_called_once_with()
        recovered.request.assert_called_once_with(7, b"\x1a\x9b")

    def test_idle_socket_timeout_error_triggers_safe_reconnect(self):
        channel = Mock()
        channel.settimeout.side_effect = OSError(103, "Software caused connection abort")
        stale = Bridge(channel)
        stale.target = ("AA", 1)
        recovered = Mock()
        recovered.request.return_value = "OK 5A9B"
        with patch("linux.ble_bridge.connect_bridge", return_value=recovered):
            bridge, response = request_with_reconnect(stale, 7, b"\x1a\x9b")
        self.assertIs(bridge, recovered)
        self.assertEqual(response, "OK 5A9B")
        channel.close.assert_called_once_with()

    def test_idle_clear_is_never_retried(self):
        stale = Mock()
        stale.request.side_effect = ChannelSendError("stale socket")
        with patch("linux.ble_bridge.connect_bridge") as reconnect:
            with self.assertRaises(ChannelSendError):
                request_with_reconnect(stale, 7, b"\x14\xff\x00")
        reconnect.assert_not_called()

    def test_status_and_invalid_replies(self):
        channel = Mock()
        channel.recv.return_value = bytes.fromhex("44 42 4c 45 83 01 05 07 21 00")
        self.assertEqual(Bridge(channel).request(7, b"\x21\x01"), "STATUS 5")
        for reply in ("44 42 4c 45 83 01 00 07 21 00",
                      "44 42 4c 45 83 01 05 01 21 00",
                      "44 42 4c 45 83 01 05 07 21 01 00"):
            channel.recv.return_value = bytes.fromhex(reply)
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                Bridge(channel).request(7, b"\x21\x01")

    def test_closed_channel_and_extra_data(self):
        channel = Mock()
        channel.recv.return_value = b""
        with self.assertRaises(ConnectionError):
            Bridge(channel).handshake()
        channel.recv.return_value = bytes.fromhex("44 42 4c 45 83 01 00 07 21 01 61 00")
        with self.assertRaisesRegex(ValueError, "extra data"):
            Bridge(channel).request(7, b"\x21\x01")


if __name__ == "__main__":
    unittest.main()