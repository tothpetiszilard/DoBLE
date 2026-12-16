import asyncio
import socket
import sys

HELLO = bytes.fromhex("44 42 4c 45 01 01 00 01 00 00 01")
PSM = 0x004F
DISCOVERY_TIMEOUT = 35


def parse_request(line, bench):
    try:
        fields = line.split()
        if not 3 <= len(fields) <= 5 or any(len(field) > 2 for field in fields):
            raise ValueError
        data = bytes(int(field, 16) for field in fields)
    except ValueError:
        raise ValueError("Expected an ECU address followed by a supported diagnostic request.") from None
    ecu, request = data[0], data[1:]
    allowed = (len(request) == 2 and request[0] == 0x21) or request in (
        b"\x1a\x9b", b"\x1a\x91", b"\x18\x02\xff\x00",
    ) or (ecu == 0x1F and request == b"\x1a\x9a")
    allowed = allowed or (bench and ecu in (0x01, 0x07) and request == b"\x14\xff\x00")
    if not allowed:
        raise ValueError("Unsupported diagnostic request. DTC clearing requires bench mode and ECU 01 or 07.")
    return ecu, request


class Bridge:
    def __init__(self, channel):
        self.channel = channel
        self.input = bytearray()

    def receive(self, length):
        while len(self.input) < length:
            data = self.channel.recv(65535)
            if not data:
                raise ConnectionError("The BLE channel closed.")
            self.input.extend(data)
        data = bytes(self.input[:length])
        del self.input[:length]
        return data

    def handshake(self):
        self.channel.settimeout(5)
        self.channel.sendall(HELLO)
        reply = self.receive(17)
        if (reply[:4] != HELLO[:4] or reply[4] != 0x81 or reply[5:11] != HELLO[5:11]
                or reply[11] != 1 or reply[16] != 0):
            raise ValueError("KW36 rejected the BLE handshake or returned an incompatible reply.")
        if self.input:
            raise ValueError("Unexpected data from the KW36.")

    def request(self, ecu, request):
        self.channel.settimeout(35)
        self.channel.sendall(HELLO[:4] + bytes((3, 1, ecu, len(request))) + request)
        header = self.receive(10)
        length = header[9]
        if (header[:4] != HELLO[:4] or header[4] != 0x83 or header[5] != 1
                or header[7] != ecu or header[8] != request[0]
                or (not 1 <= length <= 254 if header[6] == 0 else length != 0)):
            raise ValueError("Invalid diagnostic reply from the KW36.")
        payload = self.receive(length)
        if self.input:
            raise ValueError("Unexpected extra data from the KW36.")
        return "OK " + payload.hex().upper() if length else f"STATUS {header[6]}"


async def discover():
    try:
        from bleak import BleakScanner
    except ImportError:
        raise RuntimeError("Bleak is required. Install it with: python3 -m pip install bleak") from None
    device = await BleakScanner.find_device_by_name("KW36_DOBLE", timeout=25)
    if device is None:
        raise TimeoutError("Timed out finding KW36_DOBLE.")
    address_type = device.details.get("props", {}).get("AddressType", "public")
    return device.address, 2 if address_type == "random" else 1


async def discover_with_timeout():
    try:
        return await asyncio.wait_for(discover(), timeout=DISCOVERY_TIMEOUT)
    except TimeoutError as error:
        if str(error):
            raise
        raise TimeoutError("Timed out initializing Bluetooth discovery.") from None


def main():
    address, address_type = asyncio.run(discover_with_timeout())
    with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP) as channel:
        channel.settimeout(25)
        channel.connect((address, PSM, 0, address_type))
        bridge = Bridge(channel)
        bridge.handshake()
        print("READY", flush=True)
        for line in sys.stdin:
            ecu, request = parse_request(line, "--bench" in sys.argv[1:])
            print(bridge.request(ecu, request), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("ERR " + str(error).replace("\n", " ").replace("\r", " "), flush=True)
        sys.exit(1)