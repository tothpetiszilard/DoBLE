import asyncio
import json
import os
import socket
import sys
import time

HELLO = bytes.fromhex("44 42 4c 45 01 01 00 01 00 00 01")
PSM = 0x004F
DISCOVERY_TIMEOUT = 45
SCAN_SECONDS = 15
LE_PUBLIC_ADDRESS_TYPE = 1
KW36_PASSKEY = 999999
READ_ONLY_SERVICES = frozenset((0x18, 0x1A, 0x21))


class ChannelSendError(ConnectionError):
    pass


def parse_request(line, bench):
    try:
        fields = line.split()
        if not 3 <= len(fields) <= 7 or any(len(field) > 2 for field in fields):
            raise ValueError
        data = bytes(int(field, 16) for field in fields)
    except ValueError:
        raise ValueError("Expected an ECU address followed by a supported diagnostic request.") from None
    ecu, request = data[0], data[1:]
    security_access = request[:1] == b"\x27" and (
        request in (b"\x27\x01", b"\x27\x03") or (request[:2] in (b"\x27\x02", b"\x27\x04") and len(request) == 6)
    )
    allowed = (len(request) == 2 and request[0] == 0x21) or request in (
        b"\x1a\x9b", b"\x1a\x91", b"\x18\x02\xff\x00",
    ) or (ecu == 0x1F and request in (b"\x1a\x9a", b"\x1a\x9f"))
    allowed = allowed or security_access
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
                or reply[11] not in (1, 2) or reply[16] != 0):
            raise ValueError("DoBLE device rejected the BLE handshake or returned an incompatible reply.")
        if self.input:
            raise ValueError("Unexpected data from the DoBLE tester.")

    def request(self, ecu, request):
        packet = HELLO[:4] + bytes((3, 1, ecu, len(request))) + request
        try:
            self.channel.settimeout(35)
            self.channel.sendall(packet)
        except OSError as error:
            raise ChannelSendError(f"Could not send diagnostic request: {error}") from error
        records = []
        deadline = time.monotonic() + 35
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out receiving ECU identification records.")
            self.channel.settimeout(remaining)
            header = self.receive(10)
            status, length = header[6], header[9]
            if (header[:4] != HELLO[:4] or header[4] != 0x83 or header[5] != 1
                    or header[7] != ecu or header[8] != request[0]
                    or (not 1 <= length <= 254 if status in (0, 7) else length != 0)
                    or (status == 7 and request != b"\x1a\x9b")):
                raise ValueError("Invalid diagnostic reply from the DoBLE tester.")
            payload = self.receive(length)
            if records or status == 7:
                is_record = payload[:2] == b"\x5a\x9b" and len(payload) >= 18
                is_continuation = (
                    bool(records) and payload[:1] == b"\x5a"
                    and payload[1:2] != b"\x9b" and len(payload) >= 2
                )
                if not (is_record or is_continuation):
                    raise ValueError("Incomplete ECU identification sequence.")
                records.append(payload.hex().upper())
                if len(records) > 64:
                    raise ValueError("Too many ECU identification records.")
            if status == 7:
                continue
            if self.input:
                raise ValueError("Unexpected extra data from the DoBLE tester.")
            if records:
                return "IDS " + json.dumps(records)
            return "OK " + payload.hex().upper() if length else f"STATUS {status}"

    def close(self):
        self.channel.close()


async def ensure_bonded(device_path, props):
    if not device_path or (props.get("Paired") and props.get("Bonded")):
        return
    from dbus_fast import BusType, Message, MessageType
    from dbus_fast.aio import MessageBus
    from dbus_fast.service import ServiceInterface, method

    class PairingAgent(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.Agent1")

        @method()
        def Release(self):
            pass

        @method()
        def RequestPasskey(self, device: "o") -> "u":
            return KW36_PASSKEY

        @method()
        def RequestConfirmation(self, device: "o", passkey: "u"):
            pass

        @method()
        def AuthorizeService(self, device: "o", uuid: "s"):
            pass

        @method()
        def Cancel(self):
            pass

    agent_path = f"/doble/agent/{os.getpid()}"
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    bus.export(agent_path, PairingAgent())
    registered = False
    try:
        reg = await bus.call(Message(
            destination="org.bluez", path="/org/bluez",
            interface="org.bluez.AgentManager1", member="RegisterAgent",
            signature="os", body=[agent_path, "KeyboardOnly"],
        ))
        if reg.message_type == MessageType.ERROR:
            raise ConnectionError(f"Could not register BlueZ pairing agent: {reg.error_name}")
        registered = True
        await bus.call(Message(
            destination="org.bluez", path="/org/bluez",
            interface="org.bluez.AgentManager1", member="RequestDefaultAgent",
            signature="o", body=[agent_path],
        ))
        pair = await bus.call(Message(
            destination="org.bluez", path=device_path,
            interface="org.bluez.Device1", member="Pair",
        ))
        if pair.message_type == MessageType.ERROR and pair.error_name != "org.bluez.Error.AlreadyExists":
            raise ConnectionError(f"BLE pairing failed: {pair.error_name}")
        await bus.call(Message(
            destination="org.bluez", path=device_path,
            interface="org.bluez.Device1", member="Disconnect",
        ))
        await asyncio.sleep(0.3)
    finally:
        if registered:
            try:
                await bus.call(Message(
                    destination="org.bluez", path="/org/bluez",
                    interface="org.bluez.AgentManager1", member="UnregisterAgent",
                    signature="o", body=[agent_path],
                ))
            except Exception:
                pass
        bus.disconnect()


SUPPORTED_NAMES = ("KW36_DOBLE", "ESP32_DOBLE")


async def find_connected_devices(names=SUPPORTED_NAMES):
    from dbus_fast import BusType, Message, MessageType
    from dbus_fast.aio import MessageBus

    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        reply = await bus.call(Message(
            destination="org.bluez", path="/",
            interface="org.freedesktop.DBus.ObjectManager",
            member="GetManagedObjects",
        ))
        if reply.message_type == MessageType.ERROR or not reply.body:
            raise ConnectionError("Could not retrieve BlueZ devices.")
        devices = []
        for path, interfaces in reply.body[0].items():
            device = interfaces.get("org.bluez.Device1")
            if not device:
                continue
            props = {key: value.value for key, value in device.items()}
            if props.get("Name") in names or props.get("Alias") in names:
                if props.get("Connected"):
                    devices.append((path, props))
        return devices
    finally:
        bus.disconnect()


async def discover():
    try:
        from bleak import BleakScanner
    except ImportError:
        raise RuntimeError("Bleak is required. Install it with: python3 -m pip install bleak") from None
    connected = await find_connected_devices()
    devices = {}
    for path, props in connected:
        name = props.get("Name") if props.get("Name") in SUPPORTED_NAMES else props.get("Alias")
        if props.get("Address"):
            devices[props["Address"]] = (name, path, props)
    scanned = await BleakScanner.discover(timeout=SCAN_SECONDS, return_adv=True)
    for device, adv in scanned.values():
        name = adv.local_name if adv.local_name in SUPPORTED_NAMES else device.name
        if name in SUPPORTED_NAMES and device.address not in devices:
            devices[device.address] = (name, device.details.get("path"), device.details.get("props", {}))
    if not devices:
        raise TimeoutError("Timed out finding KW36_DOBLE or ESP32_DOBLE.")
    return [(name, address, path, props) for address, (name, path, props) in devices.items()]


async def discover_with_timeout():
    try:
        return await asyncio.wait_for(discover(), timeout=DISCOVERY_TIMEOUT)
    except TimeoutError as error:
        if str(error):
            raise
        raise TimeoutError("Timed out initializing Bluetooth discovery.") from None


def bind_le_l2cap_socket(channel):
    channel.bind(("00:00:00:00:00:00", 0, 0, LE_PUBLIC_ADDRESS_TYPE))


def connect_bridge(target):
    address, address_type = target
    channel = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
    try:
        bind_le_l2cap_socket(channel)
        channel.settimeout(25)
        channel.connect((address, PSM, 0, address_type))
        bridge = Bridge(channel)
        bridge.handshake()
        bridge.target = target
        return bridge
    except Exception:
        channel.close()
        raise


def request_with_reconnect(bridge, ecu, request):
    try:
        return bridge, bridge.request(ecu, request)
    except ChannelSendError as error:
        if request[0] not in READ_ONLY_SERVICES:
            raise
        bridge.close()
        try:
            bridge = connect_bridge(bridge.target)
        except OSError as reconnect_error:
            raise ConnectionError(
                f"Reconnecting after an idle BLE disconnect failed: {reconnect_error}"
            ) from reconnect_error
        try:
            return bridge, bridge.request(ecu, request)
        except ChannelSendError as retry_error:
            raise ConnectionError(
                f"Read-only request send failed after reconnect: {retry_error}"
            ) from retry_error


def main():
    bridge = None
    stage = "Bluetooth discovery"
    try:
        devices = asyncio.run(discover_with_timeout())
        index = 0
        if len(devices) > 1:
            print("DEVICES " + json.dumps([[name, address] for name, address, _, _ in devices]), flush=True)
            selection = sys.stdin.readline().split()
            if len(selection) != 2 or selection[0] != "SELECT" or not selection[1].isdigit():
                raise ValueError("Invalid tester selection.")
            index = int(selection[1])
            if index >= len(devices):
                raise ValueError("Invalid tester selection.")
        name, address, path, props = devices[index]
        if name == "KW36_DOBLE":
            asyncio.run(ensure_bonded(path, props))
        target = (address, 2 if props.get("AddressType", "public") == "random" else 1)
        stage = "BLE connection"
        bridge = connect_bridge(target)
        print("READY " + name, flush=True)
        for line in sys.stdin:
            ecu, request = parse_request(line, "--bench" in sys.argv[1:])
            stage = "diagnostic request"
            bridge, response = request_with_reconnect(bridge, ecu, request)
            print(response, flush=True)
    except OSError as error:
        raise ConnectionError(f"{stage} failed: {error}") from error
    finally:
        if bridge is not None:
            bridge.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("ERR " + str(error).replace("\n", " ").replace("\r", " "), flush=True)
        sys.exit(1)