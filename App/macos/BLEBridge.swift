import CoreBluetooth
import Foundation
import Darwin

private final class BLEBridge: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate, StreamDelegate {
    private let hello: [UInt8] = [0x44, 0x42, 0x4C, 0x45, 1, 1, 0, 1, 0, 0, 1]
    private var central: CBCentralManager!
    private var peripheral: CBPeripheral?
    private var devices: [(peripheral: CBPeripheral, name: String)] = []
    private var awaitingSelection = false
    private var channel: CBL2CAPChannel?
    private var input = Data()
    private var output = Data()
    private var ready = false
    private var pending: (ecu: UInt8, service: UInt8)?
    private var identificationRequest = false
    private var identificationRecords: [String] = []
    private var timeout: DispatchWorkItem?

    func run() {
        central = CBCentralManager(delegate: self, queue: .main)
        armTimeout(25, "Timed out initializing Bluetooth discovery.")
        DispatchQueue.global().async {
            while let line = readLine() {
                DispatchQueue.main.async { self.request(line) }
            }
            DispatchQueue.main.async { exit(0) }
        }
        RunLoop.main.run()
    }

    private func emit(_ line: String) {
        print(line.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\r", with: " "))
        fflush(stdout)
    }

    private func fail(_ message: String) -> Never {
        emit("ERR \(message)")
        exit(1)
    }

    private func armTimeout(_ seconds: TimeInterval, _ message: String) {
        timeout?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.fail(message) }
        timeout = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }

    private func request(_ line: String) {
        if awaitingSelection {
            let fields = line.split(separator: " ")
            guard fields.count == 2, fields[0] == "SELECT", let index = Int(fields[1]),
                  devices.indices.contains(index) else { fail("Invalid tester selection.") }
            awaitingSelection = false
            connect(index)
            return
        }
        let fields = line.split(separator: " ").map { UInt8($0, radix: 16) }
        let bytes = fields.compactMap { $0 }
        guard bytes.count == fields.count, (3...7).contains(bytes.count) else {
            fail("Expected an ECU address followed by a supported diagnostic request.")
        }
        let ecu = bytes[0]
        let request = Array(bytes.dropFirst())
        let service = request[0]
        let benchClear = CommandLine.arguments.dropFirst().contains("--bench")
            && (ecu == 0x01 || ecu == 0x07) && request == [0x14, 0xFF, 0x00]
        let securityAccess = request.first == 0x27 && (
            request == [0x27, 0x01] || request == [0x27, 0x03] ||
            (request.count == 6 && (request[1] == 0x02 || request[1] == 0x04)))
        guard (service == 0x21 && request.count == 2) ||
              request == [0x1A, 0x9B] || request == [0x1A, 0x91] ||
              (ecu == 0x1F && (request == [0x1A, 0x9A] || request == [0x1A, 0x9F])) ||
              request == [0x18, 0x02, 0xFF, 0x00] || benchClear || securityAccess else {
            fail("Unsupported diagnostic request. DTC clearing requires bench mode and ECU 01 or 07.")
        }
        guard ready, pending == nil, output.isEmpty, let channel else {
            fail("The BLE link is not ready for a new request.")
        }
        pending = (ecu, service)
        identificationRequest = request == [0x1A, 0x9B]
        identificationRecords.removeAll()
        output = Data([0x44, 0x42, 0x4C, 0x45, 3, 1, ecu, UInt8(request.count)] + request)
        armTimeout(35, "Timed out waiting for the diagnostic reply.")
        write(to: channel.outputStream)
    }

    private func write(to stream: OutputStream) {
        while !output.isEmpty && stream.hasSpaceAvailable {
            let count = output.withUnsafeBytes { bytes in
                stream.write(bytes.bindMemory(to: UInt8.self).baseAddress!, maxLength: bytes.count)
            }
            if count < 0 { fail(stream.streamError?.localizedDescription ?? "BLE write failed.") }
            if count == 0 { return }
            output.removeFirst(count)
        }
    }

    private func read(from stream: InputStream) {
        var buffer = [UInt8](repeating: 0, count: 512)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count < 0 { fail(stream.streamError?.localizedDescription ?? "BLE read failed.") }
            if count == 0 { return }
            input.append(contentsOf: buffer.prefix(count))
            parseInput()
        }
    }

    private func parseInput() {
        if !ready {
            guard input.count >= 17 else { return }
            let reply = Array(input.prefix(17))
            guard Array(reply.prefix(4)) == Array(hello.prefix(4)), reply[4] == 0x81,
                  reply[5...10].elementsEqual(hello[5...10]), (reply[11] == 1 || reply[11] == 2), reply[16] == 0 else {
                fail("DoBLE device rejected the BLE handshake or returned an incompatible reply.")
            }
            input.removeFirst(17)
            timeout?.cancel()
            ready = true
            emit("READY \(devices.first(where: { $0.peripheral == peripheral })?.name ?? "DoBLE tester")")
        }
        while !input.isEmpty {
            guard let pending else { fail("Unexpected data from the DoBLE tester.") }
            guard input.count >= 10 else { return }
            let header = Array(input.prefix(10))
            let status = header[6]
            let length = Int(header[9])
            guard Array(header.prefix(4)) == Array(hello.prefix(4)), header[4] == 0x83, header[5] == 1,
                  header[7] == pending.ecu, header[8] == pending.service,
                  (status == 0 || status == 7) ? (1...254).contains(length) : length == 0,
                  status != 7 || identificationRequest else {
                fail("Invalid diagnostic reply from the DoBLE tester.")
            }
            guard input.count >= 10 + length else { return }
            let payload = Array(input.dropFirst(10).prefix(length))
            let hex = payload.map { String(format: "%02X", $0) }.joined()
            input.removeFirst(10 + length)
            if !identificationRecords.isEmpty || status == 7 {
                let isRecord = payload.count >= 18 && payload.prefix(2).elementsEqual([0x5A, 0x9B])
                let isContinuation = !identificationRecords.isEmpty && payload.count >= 2
                    && payload[0] == 0x5A && payload[1] != 0x9B
                guard isRecord || isContinuation else {
                    fail("Incomplete ECU identification sequence.")
                }
                identificationRecords.append(hex)
                guard identificationRecords.count <= 64 else { fail("Too many ECU identification records.") }
            }
            if status == 7 { continue }
            if !input.isEmpty { fail("Unexpected extra data from the DoBLE tester.") }
            if !identificationRecords.isEmpty {
                do {
                    let data = try JSONSerialization.data(withJSONObject: identificationRecords)
                    guard let json = String(data: data, encoding: .utf8) else {
                        fail("Could not encode ECU identification records.")
                    }
                    emit("IDS " + json)
                } catch {
                    fail("Could not encode ECU identification records: \(error)")
                }
            } else {
                emit(length == 0 ? "STATUS \(status)" : "OK " + hex)
            }
            timeout?.cancel()
            self.pending = nil
        }
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        switch central.state {
        case .poweredOn:
            central.scanForPeripherals(withServices: nil)
            timeout?.cancel()
            let work = DispatchWorkItem { [weak self] in self?.finishScan() }
            timeout = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 15, execute: work)
        case .unknown, .resetting: break
        default: fail("Bluetooth is unavailable. Check Bluetooth power and macOS permissions.")
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        let name = advertisementData[CBAdvertisementDataLocalNameKey] as? String ?? peripheral.name
        guard let name, (name == "KW36_DOBLE" || name == "ESP32_DOBLE"),
              !devices.contains(where: { $0.peripheral.identifier == peripheral.identifier }) else { return }
        devices.append((peripheral, name))
    }

    private func finishScan() {
        central.stopScan()
        guard !devices.isEmpty else { fail("Timed out finding KW36_DOBLE or ESP32_DOBLE.") }
        if devices.count == 1 {
            connect(0)
        } else {
            let choices = devices.map { [$0.name, $0.peripheral.identifier.uuidString] }
            guard let data = try? JSONSerialization.data(withJSONObject: choices),
                  let json = String(data: data, encoding: .utf8) else {
                fail("Could not encode the tester list.")
            }
            awaitingSelection = true
            emit("DEVICES \(json)")
        }
    }

    private func connect(_ index: Int) {
        let peripheral = devices[index].peripheral
        self.peripheral = peripheral
        armTimeout(25, "Timed out connecting to the DoBLE tester.")
        central.connect(peripheral)
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        peripheral.delegate = self
        peripheral.openL2CAPChannel(0x004F)
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        fail(error?.localizedDescription ?? "BLE connection failed.")
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        fail(error?.localizedDescription ?? "DoBLE tester disconnected.")
    }

    func peripheral(_ peripheral: CBPeripheral, didOpen channel: CBL2CAPChannel?, error: Error?) {
        guard let channel, error == nil else { fail(error?.localizedDescription ?? "Could not open L2CAP.") }
        self.channel = channel
        output = Data(hello)
        for stream in [channel.inputStream as Stream, channel.outputStream as Stream] {
            stream.delegate = self
            stream.schedule(in: .main, forMode: .default)
            stream.open()
        }
        armTimeout(5, "Timed out waiting for the DoBLE handshake.")
    }

    func stream(_ stream: Stream, handle event: Stream.Event) {
        if event.contains(.errorOccurred) || event.contains(.endEncountered) {
            fail(stream.streamError?.localizedDescription ?? "The BLE stream closed.")
        }
        if event.contains(.hasBytesAvailable), let stream = stream as? InputStream { read(from: stream) }
        if event.contains(.hasSpaceAvailable), let stream = stream as? OutputStream { write(to: stream) }
    }
}

BLEBridge().run()
