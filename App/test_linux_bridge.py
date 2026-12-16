import asyncio
import unittest
from unittest.mock import Mock, patch

from linux.ble_bridge import Bridge, HELLO, discover_with_timeout, parse_request


class LinuxBridgeTests(unittest.TestCase):
    def test_discovery_startup_timeout(self):
        async def wait_forever():
            await asyncio.Future()

        with patch("linux.ble_bridge.discover", wait_forever), \
                patch("linux.ble_bridge.DISCOVERY_TIMEOUT", 0.001):
            with self.assertRaisesRegex(TimeoutError, "initializing Bluetooth discovery"):
                asyncio.run(discover_with_timeout())

    def test_request_whitelist_and_bench_clear(self):
        self.assertEqual(parse_request("07 1A 9B", False), (7, b"\x1a\x9b"))
        self.assertEqual(parse_request("07 21 01", False), (7, b"\x21\x01"))
        self.assertEqual(parse_request("1F 1A 9A", False), (31, b"\x1a\x9a"))
        self.assertEqual(parse_request("07 14 FF 00", True), (7, b"\x14\xff\x00"))
        for line, bench in (("07 14 FF 00", False), ("1F 14 FF 00", True),
                            ("07 1A 9A", True), ("07 00 01", True),
                            ("07 -1 01", True), ("07 100 01", True)):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_request(line, bench)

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