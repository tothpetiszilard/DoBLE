import Combine
import CoreBluetooth
import SwiftUI

private let otapPsm = CBL2CAPPSM(0x004F)
private let targetName = "NXP_OTAL"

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
            Text("KW36 L2CAP Tester")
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

            Text("Select NXP_OTAL to connect and open LE CoC PSM 0x004F. The test sends no data.")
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

        channel?.inputStream.close()
        channel?.outputStream.close()
        channel = nil
        status = "Disconnecting…"
        central.cancelPeripheralConnection(peripheral)
    }

    private func updateConnectionState(_ peripheral: CBPeripheral, message: String) {
        guard peripheral.identifier == activePeripheral?.identifier else { return }
        channel = nil
        activePeripheral = nil
        hasActiveConnection = false
        status = message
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
        peripheral.openL2CAPChannel(otapPsm)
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
        status = "L2CAP channel open on PSM 0x004F. No data was sent."
    }
}
