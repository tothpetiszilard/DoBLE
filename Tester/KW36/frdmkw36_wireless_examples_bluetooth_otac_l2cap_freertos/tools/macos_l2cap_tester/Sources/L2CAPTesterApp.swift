import Combine
import CoreBluetooth
import SwiftUI

private let echoPsm = CBL2CAPPSM(0x004F)
private let targetName = "KW36_ECHO"
private let echoProbe = Data((0..<64).map { UInt8(truncatingIfNeeded: $0 * 37) })

@main
struct L2CAPTesterApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
                .frame(minWidth: 480, minHeight: 360)
        }
    }
}

private struct DiscoveredPeripheral: Identifiable {
    let peripheral: CBPeripheral
    let name: String
    let rssi: Int

    var id: UUID { peripheral.identifier }
}

private struct ContentView: View {
    @StateObject private var bluetooth = BluetoothController()

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("KW36 L2CAP Echo Test")
                .font(.title2.bold())

            Text(bluetooth.status)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)

            HStack {
                Button(bluetooth.isScanning ? "Stop Scan" : "Scan") {
                    bluetooth.isScanning ? bluetooth.stopScan() : bluetooth.scan()
                }
                .disabled(!bluetooth.bluetoothReady)

                Button("Disconnect") {
                    bluetooth.disconnect()
                }
                .disabled(!bluetooth.hasActiveConnection)
            }

            List(bluetooth.devices) { device in
                Button {
                    bluetooth.connect(to: device)
                } label: {
                    HStack {
                        Text(device.name)
                            .fontWeight(device.name == targetName ? .semibold : .regular)
                        Spacer()
                        Text("\(device.rssi) dBm")
                            .foregroundStyle(.secondary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(!bluetooth.canConnect || device.name != targetName)
            }

            Text("Select KW36_ECHO to connect and open LE CoC PSM 0x004F. The app sends a 64-byte binary probe and verifies the returned bytes.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding()
    }
}

private final class BluetoothController: NSObject, ObservableObject {
    @Published private(set) var status = "Starting Bluetooth…"
    @Published private(set) var devices: [DiscoveredPeripheral] = []
    @Published private(set) var isScanning = false
    @Published private(set) var hasActiveConnection = false

    private var central: CBCentralManager!
    private var activePeripheral: CBPeripheral?
    private var channel: CBL2CAPChannel?
    private var bytesSent = 0
    private var receivedEcho = Data()
    private var echoVerified = false
    private var echoTimeout: DispatchWorkItem?

    var bluetoothReady: Bool {
        central?.state == .poweredOn
    }

    var canConnect: Bool {
        bluetoothReady && !hasActiveConnection
    }

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: .main)
    }

    func scan() {
        guard bluetoothReady else {
            status = "Turn on Bluetooth, then scan again."
            return
        }

        devices.removeAll()
        status = "Scanning for \(targetName)…"
        isScanning = true
        central.scanForPeripherals(withServices: nil)
    }

    func stopScan() {
        central.stopScan()
        isScanning = false
        if activePeripheral == nil {
            if devices.contains(where: { $0.name == targetName }) {
                status = "Select \(targetName) to connect."
            } else if devices.isEmpty {
                status = "No BLE devices found."
            } else {
                status = "Saw \(devices.count) BLE device(s), but no \(targetName)."
            }
        }
    }

    func connect(to device: DiscoveredPeripheral) {
        guard canConnect else { return }

        stopScan()
        activePeripheral = device.peripheral
        hasActiveConnection = true
        status = "Connecting to \(device.name)…"
        device.peripheral.delegate = self
        central.connect(device.peripheral)
    }

    func disconnect() {
        guard let peripheral = activePeripheral else { return }

        closeChannelStreams()
        status = "Disconnecting…"
        central.cancelPeripheralConnection(peripheral)
    }

    private func updateConnectionState(_ peripheral: CBPeripheral, message: String) {
        guard peripheral.identifier == activePeripheral?.identifier else { return }
        closeChannelStreams()
        activePeripheral = nil
        hasActiveConnection = false
        status = message
    }

    private func closeChannelStreams() {
        echoTimeout?.cancel()
        echoTimeout = nil
        guard let channel else { return }
        channel.inputStream.delegate = nil
        channel.outputStream.delegate = nil
        channel.inputStream.remove(from: .main, forMode: .default)
        channel.outputStream.remove(from: .main, forMode: .default)
        channel.inputStream.close()
        channel.outputStream.close()
        self.channel = nil
    }

    private func writeProbe(to stream: OutputStream) {
        while bytesSent < echoProbe.count {
            let written = echoProbe.withUnsafeBytes { rawBuffer -> Int in
                guard let baseAddress = rawBuffer.bindMemory(to: UInt8.self).baseAddress else {
                    return -1
                }
                return stream.write(
                    baseAddress.advanced(by: bytesSent),
                    maxLength: echoProbe.count - bytesSent
                )
            }

            if written < 0 {
                failEchoTest("Could not send probe: \(stream.streamError?.localizedDescription ?? "stream write failed")")
                return
            }
            if written == 0 {
                return
            }
            bytesSent += written
        }

        status = "Sent \(echoProbe.count) bytes; waiting for the echo…"
    }

    private func readEcho(from stream: InputStream) {
        var buffer = [UInt8](repeating: 0, count: 256)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count < 0 {
                failEchoTest("Could not receive echo: \(stream.streamError?.localizedDescription ?? "stream read failed")")
                return
            }
            if count == 0 {
                return
            }

            receivedEcho.append(contentsOf: buffer.prefix(count))
            if receivedEcho.count > echoProbe.count {
                failEchoTest("Received more data than the \(echoProbe.count)-byte probe.")
                return
            }
            if receivedEcho.count == echoProbe.count {
                echoVerified = receivedEcho == echoProbe
                echoTimeout?.cancel()
                status = echoVerified
                    ? "PASS: Mac ↔ KW36 L2CAP echo verified (\(echoProbe.count) bytes)."
                    : "FAIL: echoed bytes differ from the probe."
                return
            }
        }
    }

    private func failEchoTest(_ message: String) {
        echoTimeout?.cancel()
        status = "FAIL: \(message)"
    }
}

extension BluetoothController: CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        switch central.state {
        case .poweredOn:
            status = "Bluetooth ready. Scan for \(targetName)."
        case .poweredOff:
            status = "Bluetooth is off."
        case .unauthorized:
            status = "Bluetooth access is not authorized for this app."
        case .unsupported:
            status = "This Mac does not support Bluetooth LE."
        case .resetting:
            status = "Bluetooth is resetting…"
        case .unknown:
            status = "Bluetooth state is unknown."
        @unknown default:
            status = "Bluetooth is unavailable."
        }
    }

    func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        let advertisedName = advertisementData[CBAdvertisementDataLocalNameKey] as? String
        let name = advertisedName ?? peripheral.name ?? "Unnamed \(peripheral.identifier.uuidString.prefix(8))"

        let device = DiscoveredPeripheral(peripheral: peripheral, name: name, rssi: RSSI.intValue)
        if let index = devices.firstIndex(where: { $0.id == device.id }) {
            devices[index] = device
        } else {
            devices.append(device)
        }
        if name == targetName {
            status = "Found \(targetName). Select it to connect."
        } else {
            status = "Scanning… \(devices.count) BLE device(s) found; waiting for \(targetName)."
        }
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        guard peripheral.identifier == activePeripheral?.identifier else { return }

        status = "BLE connected. Opening L2CAP PSM 0x004F…"
        peripheral.openL2CAPChannel(echoPsm)
    }

    func centralManager(
        _ central: CBCentralManager,
        didFailToConnect peripheral: CBPeripheral,
        error: Error?
    ) {
        let detail = error?.localizedDescription ?? "No error details."
        updateConnectionState(peripheral, message: "BLE connection failed: \(detail)")
    }

    func centralManager(
        _ central: CBCentralManager,
        didDisconnectPeripheral peripheral: CBPeripheral,
        error: Error?
    ) {
        let detail = error.map { " (\($0.localizedDescription))" } ?? ""
        updateConnectionState(peripheral, message: "Disconnected\(detail)")
    }
}

extension BluetoothController: CBPeripheralDelegate {
    func peripheral(
        _ peripheral: CBPeripheral,
        didOpen channel: CBL2CAPChannel?,
        error: Error?
    ) {
        guard peripheral.identifier == activePeripheral?.identifier else { return }

        if let error {
            self.channel = nil
            status = "L2CAP open failed: \(error.localizedDescription)"
            return
        }

        guard let channel else {
            status = "L2CAP open failed: CoreBluetooth returned no channel."
            return
        }

        self.channel = channel
        bytesSent = 0
        receivedEcho.removeAll(keepingCapacity: true)
        echoVerified = false
        status = "L2CAP channel open. Sending a \(echoProbe.count)-byte test probe…"

        channel.inputStream.delegate = self
        channel.outputStream.delegate = self
        channel.inputStream.schedule(in: .main, forMode: .default)
        channel.outputStream.schedule(in: .main, forMode: .default)
        channel.inputStream.open()
        channel.outputStream.open()

        let timeout = DispatchWorkItem { [weak self] in
            guard let self, self.channel != nil, !self.echoVerified else { return }
            self.failEchoTest("Timed out waiting for the complete echo.")
        }
        echoTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 5, execute: timeout)
    }
}

extension BluetoothController: StreamDelegate {
    func stream(_ aStream: Stream, handle eventCode: Stream.Event) {
        guard let channel else { return }

        if aStream === channel.outputStream && eventCode.contains(.hasSpaceAvailable) {
            writeProbe(to: channel.outputStream)
        } else if aStream === channel.inputStream && eventCode.contains(.hasBytesAvailable) {
            readEcho(from: channel.inputStream)
        } else if eventCode.contains(.errorOccurred) && !echoVerified {
            failEchoTest(aStream.streamError?.localizedDescription ?? "stream error")
        } else if eventCode.contains(.endEncountered) && !echoVerified {
            failEchoTest("stream ended before the complete echo arrived")
        }
    }
}
