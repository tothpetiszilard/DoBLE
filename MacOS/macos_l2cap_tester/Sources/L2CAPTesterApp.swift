import Combine
import CoreBluetooth
import Foundation
import SwiftUI

private let echoPsm = CBL2CAPPSM(0x004F)
private let supportedTargetNames: Set<String> = ["KW36_DOBLE", "ESP32_DOBLE"]
private let canModeCommandHeader = Data([0x43, 0x41, 0x4E, 0x01])
private let handshakeResponseLength = 17
private let diagnosticResponseHeaderLength = 10
private let diagnosticDataLength = 12
private let handshakeResponseType: UInt8 = 0x81
private let kwpRequestHeader = Data([0x44, 0x42, 0x4C, 0x45, 0x03, 0x01])
private let kwpResponseType: UInt8 = 0x83
private let kwpMaxPayloadLength = 254
private let readDIDService: UInt8 = 0x21
private let readDIDResponse: UInt8 = 0x61
private let handshakeProtocolMajor: UInt8 = 1
private let handshakeProtocolMinor: UInt8 = 0
private let handshakeClientMacOS: UInt8 = 1
private let handshakeDeviceKW36: UInt8 = 1
private let handshakeDeviceESP32: UInt8 = 2
private let handshakeCapabilityCAN: UInt8 = 0x01
private let handshakeCapabilityCANFD: UInt8 = 0x02

private struct PendingDiagnostic {
    let ecuId: UInt8
    let serviceId: UInt8
    let did: UInt8?
}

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
            Text("KW36 DoBLE Tester")
                .font(.title2.bold())

            Text(bluetooth.status)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)

            GroupBox("Handshake") {
                Text(bluetooth.handshakeSummary)
                    .font(.caption)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }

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

            GroupBox("KWP2000 · Read DID") {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        TextField("ECU ID (hex)", text: $bluetooth.ecuIdInput)
                            .frame(width: 110)
                        TextField("DID (hex)", text: $bluetooth.didInput)
                            .frame(width: 110)
                        Button("Read DID") {
                            bluetooth.readDID(ecuId: bluetooth.ecuIdInput, did: bluetooth.didInput)
                        }
                        .disabled(!bluetooth.canSendDiagnosticCommand)
                    }
                    Text(bluetooth.diagnosticSummary)
                        .font(.caption)
                        .textSelection(.enabled)
                    if bluetooth.diagnosticSessionActive {
                        Text("TP2.0 session active; disconnect to release CAN mode.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Text(bluetooth.diagnosticData.isEmpty ? "No DID data yet." : bluetooth.diagnosticData)
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            GroupBox("KWP2000 · Raw service request") {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        TextField("ECU ID (hex)", text: $bluetooth.ecuIdInput)
                            .frame(width: 110)
                        TextField("Request bytes (hex), e.g. 1A 9B", text: $bluetooth.kwpRequestInput)
                            .font(.system(.body, design: .monospaced))
                        Button("Send") {
                            bluetooth.sendKWPRequest(ecuId: bluetooth.ecuIdInput, request: bluetooth.kwpRequestInput)
                        }
                        .disabled(!bluetooth.canSendDiagnosticCommand)
                    }
                    Text(bluetooth.kwpSummary)
                        .font(.caption)
                        .textSelection(.enabled)
                    Text(bluetooth.kwpResponseData.isEmpty ? "No KWP response yet." : bluetooth.kwpResponseData)
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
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
                            .fontWeight(supportedTargetNames.contains(device.name) ? .semibold : .regular)
                        Spacer()
                        Text("\(device.rssi) dBm")
                            .foregroundStyle(.secondary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(!bluetooth.canConnect || !supportedTargetNames.contains(device.name))
            }

            Text("Connect to KW36_DOBLE or ESP32_DOBLE on PSM 0x004F. Diagnostics use TP2.0/KWP2000 over classic CAN at 500 kbps; the session starts on the first DID or raw KWP request and ends on disconnect.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding()
        .frame(minWidth: 560, minHeight: 700)
    }
}

private final class BluetoothController: NSObject, ObservableObject {
    @Published private(set) var status = "Starting Bluetooth…"
    @Published private(set) var devices: [DiscoveredPeripheral] = []
    @Published private(set) var isScanning = false
    @Published private(set) var hasActiveConnection = false
    @Published private(set) var handshakeSummary = "Not connected."
    @Published private(set) var canResponseSummary = "No response received yet."
    @Published private(set) var canResponseData = ""
    @Published private(set) var diagnosticSummary = "No diagnostic request yet."
    @Published private(set) var diagnosticData = ""
    @Published private(set) var diagnosticSessionActive = false
    @Published var ecuIdInput = "07"
    @Published var didInput = "00"
    @Published private(set) var kwpSummary = "No raw KWP request yet."
    @Published private(set) var kwpResponseData = ""
    @Published var kwpRequestInput = "1A 9B"

    private var central: CBCentralManager!
    private var activePeripheral: CBPeripheral?
    private var channel: CBL2CAPChannel?
    private var inputBuffer = Data()
    private var pendingOutput = Data()
    private var outputOffset = 0
    private var pendingCANMode: CANMode?
    private var handshakeComplete = false
    private var peerSupportsCANFD = false
    private var pendingHandshake = false
    private var clientVersion: [UInt8] = []
    private var handshakeTimeout: DispatchWorkItem?
    private var canModeTimeout: DispatchWorkItem?
    private var diagnosticTimeout: DispatchWorkItem?
    private var canPollTimer: DispatchWorkItem?
    private var canPollingEnabled = false
    private var pendingCANPoll = false
    private var pendingDiagnostic: PendingDiagnostic?

    var bluetoothReady: Bool {
        central?.state == .poweredOn
    }

    var canConnect: Bool {
        bluetoothReady && !hasActiveConnection
    }

    var canSendCANModeCommand: Bool {
        channel != nil && handshakeComplete && peerSupportsCANFD && pendingCANMode == nil &&
            pendingDiagnostic == nil && !pendingCANPoll && pendingOutput.isEmpty && !diagnosticSessionActive
    }

    var canSendDiagnosticCommand: Bool {
        channel != nil && handshakeComplete && pendingCANMode == nil && pendingDiagnostic == nil &&
            !pendingCANPoll && pendingOutput.isEmpty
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
        status = "Scanning for DoBLE devices…"
        isScanning = true
        central.scanForPeripherals(withServices: nil)
    }

    func stopScan() {
        central.stopScan()
        isScanning = false
        if activePeripheral == nil {
            if devices.contains(where: { supportedTargetNames.contains($0.name) }) {
                status = "Select a DoBLE device to connect."
            } else if devices.isEmpty {
                status = "No BLE devices found."
            } else {
                status = "Saw \(devices.count) BLE device(s), but no DoBLE device."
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
        handshakeTimeout?.cancel()
        handshakeTimeout = nil
        canModeTimeout?.cancel()
        canModeTimeout = nil
        diagnosticTimeout?.cancel()
        diagnosticTimeout = nil
        canPollTimer?.cancel()
        canPollTimer = nil
        canPollingEnabled = false
        pendingCANPoll = false
        pendingCANMode = nil
        pendingDiagnostic = nil
        handshakeComplete = false
        peerSupportsCANFD = false
        pendingHandshake = false
        clientVersion.removeAll()
        inputBuffer.removeAll()
        pendingOutput.removeAll()
        outputOffset = 0
        handshakeSummary = "Not connected."
        canResponseSummary = "No response received yet."
        canResponseData = ""
        diagnosticSummary = "No diagnostic request yet."
        diagnosticData = ""
        diagnosticSessionActive = false
        kwpSummary = "No raw KWP request yet."
        kwpResponseData = ""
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

    func readDID(ecuId ecuText: String, did didText: String) {
        guard canSendDiagnosticCommand else { return }

        guard let ecuId = parseHexByte(ecuText), let did = parseHexByte(didText) else {
            diagnosticSummary = "Enter ECU ID and DID as hexadecimal bytes (00–FF)."
            return
        }

        diagnosticSummary = String(format: "Reading DID 0x%02X from ECU 0x%02X…", did, ecuId)
        diagnosticData = ""
        startKWPRequest(ecuId: ecuId, serviceId: readDIDService, parameters: [did], did: did)
    }

    func sendKWPRequest(ecuId ecuText: String, request requestText: String) {
        guard canSendDiagnosticCommand else { return }

        guard let ecuId = parseHexByte(ecuText) else {
            kwpSummary = "Enter the ECU ID as a hexadecimal byte (00–FF)."
            return
        }
        guard let request = parseHexBytes(requestText), let serviceId = request.first,
              request.count <= kwpMaxPayloadLength else {
            kwpSummary = "Enter 1–\(kwpMaxPayloadLength) request bytes as hex, starting with the service ID."
            return
        }

        kwpSummary = String(format: "Sending service 0x%02X to ECU 0x%02X…", serviceId, ecuId)
        kwpResponseData = ""
        startKWPRequest(ecuId: ecuId, serviceId: serviceId, parameters: request.dropFirst(), did: nil)
    }

    private func startKWPRequest(ecuId: UInt8, serviceId: UInt8, parameters: ArraySlice<UInt8>, did: UInt8?) {
        canPollTimer?.cancel()
        canPollTimer = nil
        pendingDiagnostic = PendingDiagnostic(ecuId: ecuId, serviceId: serviceId, did: did)
        status = "Starting on-demand TP2.0/KWP2000 diagnostic request…"

        var command = kwpRequestHeader
        command.append(ecuId)
        command.append(UInt8(1 + parameters.count))
        command.append(serviceId)
        command.append(contentsOf: parameters)
        queueOutput(command)
        armDiagnosticTimeout()
    }

    private func armDiagnosticTimeout() {
        let timeout = DispatchWorkItem { [weak self] in
            guard let self, let pending = self.pendingDiagnostic else { return }
            self.pendingDiagnostic = nil
            if pending.did == nil {
                self.kwpSummary = "KWP request timed out."
            } else {
                self.diagnosticSummary = "Diagnostic request timed out."
            }
            self.status = "FAIL: timed out waiting for the ECU diagnostic response."
            if self.canPollingEnabled {
                self.scheduleCANPoll(after: 0.1)
            }
        }
        diagnosticTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 35, execute: timeout)
    }

    private func parseHexBytes(_ text: String) -> [UInt8]? {
        let cleaned = text
            .replacingOccurrences(of: "0x", with: "", options: .caseInsensitive)
            .filter { !$0.isWhitespace && $0 != "," && $0 != ":" }
        guard cleaned.count % 2 == 0 else { return nil }

        var bytes: [UInt8] = []
        var index = cleaned.startIndex
        while index < cleaned.endIndex {
            let next = cleaned.index(index, offsetBy: 2)
            guard let byte = UInt8(cleaned[index..<next], radix: 16) else { return nil }
            bytes.append(byte)
            index = next
        }
        return bytes
    }

    private func parseHexByte(_ text: String) -> UInt8? {
        let value = text.lowercased().hasPrefix("0x") ? String(text.dropFirst(2)) : text
        return UInt8(value, radix: 16)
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
        } else if pendingHandshake {
            status = "Sent handshake; waiting for KW36 metadata…"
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
        if !handshakeComplete {
            guard pendingHandshake, inputBuffer.count >= handshakeResponseLength else { return }

            let response = [UInt8](inputBuffer.prefix(handshakeResponseLength))
            inputBuffer.removeFirst(handshakeResponseLength)
            handshakeTimeout?.cancel()
            handshakeTimeout = nil

            guard Array(response[0..<4]) == Array("DBLE".utf8),
                  response[4] == handshakeResponseType else {
                failTransfer("invalid handshake response signature.")
                return
            }
            guard response[5] == handshakeProtocolMajor,
                  response[6] == handshakeProtocolMinor else {
                failTransfer("KW36 protocol version \(response[5]).\(response[6]) is incompatible.")
                return
            }
            guard Array(response[7...9]) == clientVersion else {
                failTransfer("KW36 handshake did not echo the Mac app metadata.")
                return
            }
            guard response[10] == handshakeClientMacOS else {
                failTransfer("KW36 handshake did not echo the macOS client type.")
                return
            }
            let deviceName: String
            switch response[11] {
            case handshakeDeviceKW36:
                deviceName = "KW36"
            case handshakeDeviceESP32:
                deviceName = "ESP32"
            default:
                failTransfer("peer reported an unknown microcontroller type (\(response[11])).")
                return
            }
            guard response[16] == 0 else {
                let reason = response[16] == 1 ? "protocol version" : "client type"
                failTransfer("\(deviceName) rejected the handshake because of an unsupported \(reason).")
                return
            }

            let firmwareVersion = "\(response[12]).\(response[13]).\(response[14])"
            let capabilities = [
                (response[15] & handshakeCapabilityCAN) != 0 ? "CAN" : nil,
                (response[15] & handshakeCapabilityCANFD) != 0 ? "CAN FD" : nil
            ].compactMap { $0 }.joined(separator: ", ")
            let appVersion = clientVersion.map(String.init).joined(separator: ".")
            handshakeComplete = true
            peerSupportsCANFD = (response[15] & handshakeCapabilityCANFD) != 0
            pendingHandshake = false
            handshakeSummary = "Mac app \(appVersion) ↔ \(deviceName) firmware \(firmwareVersion) · protocol \(response[5]).\(response[6]) · \(capabilities)"
            status = "PASS: handshake complete with \(deviceName)."
            return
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

        if let pendingDiagnostic {
            guard inputBuffer.count >= diagnosticResponseHeaderLength else { return }

            let header = [UInt8](inputBuffer.prefix(diagnosticResponseHeaderLength))
            guard Data(header[0..<4]) == Data("DBLE".utf8),
                  header[4] == kwpResponseType,
                  header[5] == 1,
                  header[7] == pendingDiagnostic.ecuId,
                  header[8] == pendingDiagnostic.serviceId else {
                failTransfer("invalid KWP diagnostic response.")
                return
            }

            let dataLength = Int(header[9])
            guard header[6] == 0 ? (1...kwpMaxPayloadLength).contains(dataLength) : dataLength == 0 else {
                failTransfer("KWP diagnostic response has an invalid data length.")
                return
            }
            let responseLength = diagnosticResponseHeaderLength + dataLength
            guard inputBuffer.count >= responseLength else { return }
            let response = [UInt8](inputBuffer.prefix(responseLength))
            inputBuffer.removeFirst(responseLength)

            diagnosticTimeout?.cancel()
            diagnosticTimeout = nil
            self.pendingDiagnostic = nil

            let payload = Array(response[diagnosticResponseHeaderLength..<responseLength])
            if let did = pendingDiagnostic.did {
                handleDIDResponse(ecuId: pendingDiagnostic.ecuId, did: did, status: response[6], payload: payload)
            } else {
                handleKWPResponse(pendingDiagnostic, status: response[6], payload: payload)
            }

            if canPollingEnabled {
                scheduleCANPoll(after: 0.1)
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

    private func handleDIDResponse(ecuId: UInt8, did: UInt8, status code: UInt8, payload: [UInt8]) {
        switch code {
        case 0:
            diagnosticSessionActive = true
            if payload.count >= 2 + diagnosticDataLength, payload[0] == readDIDResponse, payload[1] == did {
                diagnosticSummary = String(format: "Read DID 0x%02X from ECU 0x%02X.", did, ecuId)
                diagnosticData = payload.dropFirst(2).prefix(diagnosticDataLength)
                    .map { String(format: "%02X", $0) }.joined(separator: " ")
                status = "PASS: KWP2000 DID response received."
            } else if payload.count >= 3, payload[0] == 0x7F, payload[1] == readDIDService {
                diagnosticSummary = String(format: "ECU rejected the DID read (NRC 0x%02X).", payload[2])
                status = "FAIL: KWP2000 DID request rejected."
            } else {
                diagnosticSummary = "ECU returned an unexpected DID reply."
                status = "FAIL: invalid KWP2000 DID response."
            }
        case 1:
            diagnosticSummary = "Invalid diagnostic request."
            status = "FAIL: KW36 rejected the diagnostic request format."
        case 2:
            diagnosticSummary = "Diagnostic stack is busy."
            status = "FAIL: another diagnostic request is in progress."
        case 3:
            diagnosticSummary = "CAN could not be configured for diagnostics."
            status = "FAIL: CAN setup failed."
        case 5:
            diagnosticSessionActive = true
            diagnosticSummary = "ECU response timed out."
            status = "FAIL: diagnostic request timed out."
        case 6:
            diagnosticSummary = "KW36 could not initialize the diagnostic stack."
            status = "FAIL: diagnostic task could not start; check firmware heap."
        default:
            if code == 4 {
                diagnosticSessionActive = true
            }
            diagnosticSummary = "ECU rejected or could not complete the KWP request."
            status = "FAIL: KWP2000 request failed."
        }
    }

    private func handleKWPResponse(_ request: PendingDiagnostic, status code: UInt8, payload: [UInt8]) {
        switch code {
        case 0 where !payload.isEmpty:
            diagnosticSessionActive = true
            kwpResponseData = formatCANPayload(payload)
            if payload[0] == 0x7F, payload.count >= 3 {
                kwpSummary = String(
                    format: "Negative response from ECU 0x%02X: service 0x%02X, NRC 0x%02X.",
                    request.ecuId,
                    payload[1],
                    payload[2]
                )
                status = "PASS: KWP2000 negative response received."
            } else {
                kwpSummary = String(
                    format: "Response 0x%02X from ECU 0x%02X (%d bytes).",
                    payload[0],
                    request.ecuId,
                    payload.count
                )
                status = "PASS: KWP2000 response received."
            }
        case 1:
            kwpSummary = "Invalid KWP request."
            status = "FAIL: KW36 rejected the KWP request format."
        case 2:
            kwpSummary = "Diagnostic stack is busy."
            status = "FAIL: another diagnostic request is in progress."
        case 3:
            kwpSummary = "CAN could not be configured for diagnostics."
            status = "FAIL: CAN setup failed."
        case 5:
            diagnosticSessionActive = true
            kwpSummary = "ECU response timed out."
            status = "FAIL: diagnostic request timed out."
        case 6:
            kwpSummary = "KW36 could not initialize the diagnostic stack."
            status = "FAIL: diagnostic task could not start; check firmware heap."
        default:
            if code == 4 {
                diagnosticSessionActive = true
            }
            kwpSummary = "TP2.0/KWP session failed or the ECU did not answer."
            status = "FAIL: KWP2000 request failed."
        }
    }

    private func scheduleCANPoll(after delay: TimeInterval) {
        guard canPollingEnabled, channel != nil, pendingDiagnostic == nil else { return }

        canPollTimer?.cancel()
        let timer = DispatchWorkItem { [weak self] in
            self?.pollCANResponse()
        }
        canPollTimer = timer
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: timer)
    }

    private func pollCANResponse() {
        guard canPollingEnabled, channel != nil, pendingDiagnostic == nil else { return }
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
        handshakeTimeout?.cancel()
        handshakeTimeout = nil
        pendingHandshake = false
        canModeTimeout?.cancel()
        canModeTimeout = nil
        diagnosticTimeout?.cancel()
        diagnosticTimeout = nil
        canPollTimer?.cancel()
        canPollTimer = nil
        canPollingEnabled = false
        pendingCANPoll = false
        pendingCANMode = nil
        pendingDiagnostic = nil
        inputBuffer.removeAll()
        pendingOutput.removeAll()
        outputOffset = 0
        if !handshakeComplete {
            handshakeSummary = "Handshake failed."
        }
        diagnosticSummary = "Diagnostic request failed."
        kwpSummary = "Diagnostic request failed."
        status = "FAIL: \(message)"
    }
}

extension BluetoothController: CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        switch central.state {
        case .poweredOn:
            status = "Bluetooth ready. Scan for KW36_DOBLE or ESP32_DOBLE."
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
        if supportedTargetNames.contains(name) {
            status = "Found \(name). Select it to connect."
        } else {
            status = "Scanning… \(devices.count) BLE device(s) found; waiting for DoBLE device."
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
        guard let request = makeHandshakeRequest() else {
            failTransfer("the app version in Info.plist must contain up to three numeric components.")
            return
        }
        pendingOutput = request
        outputOffset = 0
        pendingCANMode = nil
        handshakeComplete = false
        pendingHandshake = true
        status = "L2CAP channel open. Sending handshake…"

        channel.inputStream.delegate = self
        channel.outputStream.delegate = self
        channel.inputStream.schedule(in: .main, forMode: .default)
        channel.outputStream.schedule(in: .main, forMode: .default)
        channel.inputStream.open()
        channel.outputStream.open()

        let timeout = DispatchWorkItem { [weak self] in
            guard let self, self.channel != nil, !self.handshakeComplete else { return }
            self.failTransfer("timed out waiting for the handshake response.")
        }
        handshakeTimeout = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 5, execute: timeout)
    }

    private func makeHandshakeRequest() -> Data? {
        guard let versionString = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String else {
            return nil
        }
        let components = versionString.split(separator: ".", omittingEmptySubsequences: false)
        guard (1...3).contains(components.count) else {
            return nil
        }

        var version: [UInt8] = []
        for component in components {
            guard let value = UInt8(component) else { return nil }
            version.append(value)
        }

        clientVersion = version + Array(repeating: 0, count: 3 - version.count)
        return Data([
            0x44, 0x42, 0x4C, 0x45, 0x01,
            handshakeProtocolMajor, handshakeProtocolMinor,
            clientVersion[0], clientVersion[1], clientVersion[2],
            handshakeClientMacOS
        ])
    }
}

extension BluetoothController: StreamDelegate {
    func stream(_ aStream: Stream, handle eventCode: Stream.Event) {
        guard let channel else { return }

        if aStream === channel.outputStream && eventCode.contains(.hasSpaceAvailable) {
            writePendingData(to: channel.outputStream)
        } else if aStream === channel.inputStream && eventCode.contains(.hasBytesAvailable) {
            readIncoming(from: channel.inputStream)
        } else if eventCode.contains(.errorOccurred) &&
            (!handshakeComplete || pendingCANMode != nil || pendingDiagnostic != nil) {
            failTransfer(aStream.streamError?.localizedDescription ?? "stream error")
        } else if eventCode.contains(.endEncountered) &&
            (!handshakeComplete || pendingCANMode != nil || pendingDiagnostic != nil) {
            failTransfer("stream ended before the expected response arrived")
        }
    }
}
