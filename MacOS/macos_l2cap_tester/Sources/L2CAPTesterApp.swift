import Combine
import CoreBluetooth
import Foundation
import SwiftUI

private let echoPsm = CBL2CAPPSM(0x004F)
private let targetName = "KW36_ECHO"
private let echoProbe = Data((0..<64).map { UInt8(truncatingIfNeeded: $0 * 37) })
private let canModeCommandHeader = Data([0x43, 0x41, 0x4E, 0x01])

private enum CANMode: UInt8 {
    case classic = 0
    case fd = 1

    var title: String {
        switch self {
        case .classic:
            return "CAN 2.0 · 500 kbps"
        case .fd:
            return "CAN FD · 500/2000 kbps"
        }
    }
}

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
            Text("KW36 L2CAP Echo + CAN Mode")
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

            HStack {
                Button(CANMode.classic.title) {
                    bluetooth.setCANMode(.classic)
                }
                .disabled(!bluetooth.canSendCANModeCommand)

                Button(CANMode.fd.title) {
                    bluetooth.setCANMode(.fd)
                }
                .disabled(!bluetooth.canSendCANModeCommand)
            }

            GroupBox("Latest CAN response (ID 0x432)") {
                VStack(alignment: .leading, spacing: 6) {
                    Text(bluetooth.canResponseSummary)
                        .font(.caption)
                    Text(bluetooth.canResponseData.isEmpty ? "No response data yet." : bluetooth.canResponseData)
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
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

            Text("Connect to KW36_ECHO on PSM 0x004F. After the 64-byte echo passes, select a CAN mode. The app displays received CAN data from ID 0x432.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding()
        .frame(minWidth: 520, minHeight: 470)
    }
}

private final class BluetoothController: NSObject, ObservableObject {
    @Published private(set) var status = "Starting Bluetooth…"
    @Published private(set) var devices: [DiscoveredPeripheral] = []
    @Published private(set) var isScanning = false
    @Published private(set) var hasActiveConnection = false
    @Published private(set) var canResponseSummary = "No response received yet."
    @Published private(set) var canResponseData = ""

    private var central: CBCentralManager!
    private var activePeripheral: CBPeripheral?
    private var channel: CBL2CAPChannel?
    private var inputBuffer = Data()
    private var pendingOutput = Data()
    private var outputOffset = 0
    private var pendingCANMode: CANMode?
    private var echoVerified = false
    private var echoTimeout: DispatchWorkItem?
    private var canModeTimeout: DispatchWorkItem?
    private var canPollTimer: DispatchWorkItem?
    private var canPollingEnabled = false
    private var pendingCANPoll = false

    var bluetoothReady: Bool {
        central?.state == .poweredOn
    }

    var canConnect: Bool {
        bluetoothReady && !hasActiveConnection
    }

    var canSendCANModeCommand: Bool {
        channel != nil && echoVerified && pendingCANMode == nil && !pendingCANPoll && pendingOutput.isEmpty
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
        canModeTimeout?.cancel()
        canModeTimeout = nil
        canPollTimer?.cancel()
        canPollTimer = nil
        canPollingEnabled = false
        pendingCANPoll = false
        pendingCANMode = nil
        inputBuffer.removeAll()
        pendingOutput.removeAll()
        outputOffset = 0
        canResponseSummary = "No response received yet."
        canResponseData = ""
        guard let channel else { return }
        channel.inputStream.delegate = nil
        channel.outputStream.delegate = nil
        channel.inputStream.remove(from: .main, forMode: .default)
        channel.outputStream.remove(from: .main, forMode: .default)
        channel.inputStream.close()
        channel.outputStream.close()
        self.channel = nil
    }

    func setCANMode(_ mode: CANMode) {
        guard canSendCANModeCommand else { return }

        canPollTimer?.cancel()
        canPollTimer = nil
        canPollingEnabled = false
        pendingCANMode = mode
        var command = canModeCommandHeader
        command.append(mode.rawValue)
        status = "Requesting \(mode.title)…"

        let timeout = DispatchWorkItem { [weak self] in
            guard let self, self.pendingCANMode == mode else { return }
            self.failTransfer("timed out waiting for the CAN mode response.")
        }
        canModeTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 5, execute: timeout)
        queueOutput(command)
    }

    private func queueOutput(_ data: Data) {
        guard let channel else { return }
        pendingOutput = data
        outputOffset = 0
        writePendingData(to: channel.outputStream)
    }

    private func writePendingData(to stream: OutputStream) {
        while outputOffset < pendingOutput.count {
            let written = pendingOutput.withUnsafeBytes { rawBuffer -> Int in
                guard let baseAddress = rawBuffer.bindMemory(to: UInt8.self).baseAddress else {
                    return -1
                }
                return stream.write(
                    baseAddress.advanced(by: outputOffset),
                    maxLength: pendingOutput.count - outputOffset
                )
            }

            if written < 0 {
                failTransfer("Could not send data: \(stream.streamError?.localizedDescription ?? "stream write failed")")
                return
            }
            if written == 0 {
                return
            }
            outputOffset += written
        }

        pendingOutput.removeAll()
        outputOffset = 0
        if let pendingCANMode {
            status = "Sent \(pendingCANMode.title) command; waiting for KW36…"
        } else if !echoVerified {
            status = "Sent \(echoProbe.count) bytes; waiting for the echo…"
        }
    }

    private func readIncoming(from stream: InputStream) {
        var buffer = [UInt8](repeating: 0, count: 256)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count < 0 {
                failTransfer("Could not receive data: \(stream.streamError?.localizedDescription ?? "stream read failed")")
                return
            }
            if count == 0 {
                return
            }

            inputBuffer.append(contentsOf: buffer.prefix(count))
            processIncomingData()
        }
    }

    private func processIncomingData() {
        if !echoVerified {
            guard inputBuffer.count >= echoProbe.count else { return }

            let receivedEcho = Data(inputBuffer.prefix(echoProbe.count))
            inputBuffer.removeFirst(echoProbe.count)
            echoVerified = receivedEcho == echoProbe
            echoTimeout?.cancel()
            if !echoVerified {
                failTransfer("echoed bytes differ from the probe.")
                return
            }
            status = "PASS: Mac ↔ KW36 L2CAP echo verified (\(echoProbe.count) bytes)."
        }

        if let pendingCANMode {
            guard inputBuffer.count >= 6 else { return }

            let response = [UInt8](inputBuffer.prefix(6))
            inputBuffer.removeFirst(6)
            canModeTimeout?.cancel()
            canModeTimeout = nil
            self.pendingCANMode = nil

            guard Data(response.prefix(4)) == canModeCommandHeader,
                  response[4] == pendingCANMode.rawValue else {
                status = "FAIL: invalid CAN mode response."
                return
            }

            switch response[5] {
            case 0:
                status = "PASS: \(pendingCANMode.title) selected; CAN frame 0x321 queued."
                canResponseSummary = "Waiting for CAN ID 0x432…"
                canResponseData = ""
                canPollingEnabled = true
                scheduleCANPoll(after: 0.1)
            case 1:
                status = "FAIL: KW36 rejected the CAN mode command."
            default:
                status = "FAIL: KW36 could not configure or queue the CAN frame."
            }
            return
        }

        guard pendingCANPoll else {
            inputBuffer.removeAll()
            return
        }
        guard inputBuffer.count >= 12 else { return }

        let responseHeader = [UInt8](inputBuffer.prefix(12))
        guard Data(responseHeader.prefix(4)) == canModeCommandHeader,
              responseHeader[4] == 0x02 else {
            failTransfer("invalid CAN receive response.")
            return
        }

        let payloadLength = Int(responseHeader[7])
        guard payloadLength <= 64 else {
            failTransfer("CAN receive response length exceeds 64 bytes.")
            return
        }
        let responseLength = 12 + payloadLength
        guard inputBuffer.count >= responseLength else { return }

        let response = [UInt8](inputBuffer.prefix(responseLength))
        inputBuffer.removeFirst(responseLength)
        canModeTimeout?.cancel()
        canModeTimeout = nil
        pendingCANPoll = false

        switch response[5] {
        case 0:
            break
        case 1:
            let flags = response[6]
            let identifier = (UInt32(response[8]) << 24) |
                (UInt32(response[9]) << 16) |
                (UInt32(response[10]) << 8) |
                UInt32(response[11])
            let payload = Array(response[12..<responseLength])
            let frameType = (flags & 0x01) != 0 ? "CAN FD" : "CAN 2.0"
            let brs = (flags & 0x02) != 0 ? " · BRS" : ""
            let overrun = (flags & 0x04) != 0 ? " · RX overrun" : ""
            canResponseSummary = String(
                format: "ID 0x%03X · %@%@ · %d bytes%@",
                identifier,
                frameType,
                brs,
                payload.count,
                overrun
            )
            canResponseData = formatCANPayload(payload)
            status = "CAN response received on ID 0x432 (\(payload.count) bytes)."
        default:
            status = "FAIL: KW36 could not read CAN ID 0x432."
            canPollingEnabled = false
        }

        if canPollingEnabled {
            scheduleCANPoll(after: 0.1)
        }
    }

    private func scheduleCANPoll(after delay: TimeInterval) {
        guard canPollingEnabled, channel != nil else { return }

        canPollTimer?.cancel()
        let timer = DispatchWorkItem { [weak self] in
            self?.pollCANResponse()
        }
        canPollTimer = timer
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: timer)
    }

    private func pollCANResponse() {
        guard canPollingEnabled, channel != nil else { return }
        guard !pendingCANPoll, pendingCANMode == nil, pendingOutput.isEmpty else {
            scheduleCANPoll(after: 0.1)
            return
        }

        pendingCANPoll = true
        var command = canModeCommandHeader
        command.append(0x02)

        let timeout = DispatchWorkItem { [weak self] in
            guard let self, self.pendingCANPoll else { return }
            self.pendingCANPoll = false
            self.canPollingEnabled = false
            self.status = "FAIL: timed out waiting for CAN ID 0x432."
        }
        canModeTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 2, execute: timeout)
        queueOutput(command)
    }

    private func formatCANPayload(_ bytes: [UInt8]) -> String {
        stride(from: 0, to: bytes.count, by: 16).map { offset in
            bytes[offset..<min(offset + 16, bytes.count)]
                .map { String(format: "%02X", $0) }
                .joined(separator: " ")
        }
        .joined(separator: "\n")
    }

    private func failTransfer(_ message: String) {
        echoTimeout?.cancel()
        canModeTimeout?.cancel()
        canModeTimeout = nil
        canPollTimer?.cancel()
        canPollTimer = nil
        canPollingEnabled = false
        pendingCANPoll = false
        pendingCANMode = nil
        inputBuffer.removeAll()
        pendingOutput.removeAll()
        outputOffset = 0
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
        inputBuffer.removeAll(keepingCapacity: true)
        pendingOutput = echoProbe
        outputOffset = 0
        pendingCANMode = nil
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
            self.failTransfer("timed out waiting for the complete echo.")
        }
        echoTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 5, execute: timeout)
    }
}

extension BluetoothController: StreamDelegate {
    func stream(_ aStream: Stream, handle eventCode: Stream.Event) {
        guard let channel else { return }

        if aStream === channel.outputStream && eventCode.contains(.hasSpaceAvailable) {
            writePendingData(to: channel.outputStream)
        } else if aStream === channel.inputStream && eventCode.contains(.hasBytesAvailable) {
            readIncoming(from: channel.inputStream)
        } else if eventCode.contains(.errorOccurred) && (!echoVerified || pendingCANMode != nil) {
            failTransfer(aStream.streamError?.localizedDescription ?? "stream error")
        } else if eventCode.contains(.endEncountered) && (!echoVerified || pendingCANMode != nil) {
            failTransfer("stream ended before the expected response arrived")
        }
    }
}
