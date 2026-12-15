# KW36 macOS DoBLE Tester

This CoreBluetooth app scans for the `KW36_DOBLE` peripheral, connects, and opens
its LE credit-based L2CAP channel on PSM `0x004F`. Before enabling CAN commands,
it exchanges a version and metadata handshake with the KW36.

## Handshake wire format

All multibyte metadata fields are single bytes. The Mac starts the handshake
with an 11-byte request:

| Offset | Value |
| --- | --- |
| 0–3 | ASCII `DBLE` |
| 4 | Message type `0x01` (HELLO) |
| 5–6 | Protocol version (major, minor), currently `1.0` |
| 7–9 | Mac app version (major, minor, patch) |
| 10 | Client type `1` (macOS) |

The KW36 replies with a fixed 17-byte HELLO_RESPONSE:

| Offset | Value |
| --- | --- |
| 0–3 | ASCII `DBLE` |
| 4 | Message type `0x81` (HELLO_RESPONSE) |
| 5–6 | Protocol version (major, minor) |
| 7–10 | Echoed Mac app version and client type |
| 11 | Device type `1` (KW36) |
| 12–14 | Firmware version (major, minor, patch), currently `0.1.0` |
| 15 | Capability flags: bit 0 classic CAN, bit 1 CAN FD |
| 16 | Status: `0` success, `1` unsupported protocol, `2` unsupported client |

The Swift app version is taken from `CFBundleShortVersionString`; each dot-
separated component must be a number from 0 to 255. Missing components are
transmitted as zero.

## Build and run

From this directory:

```sh
sh build.sh
open build/KW36L2CAPTester.app
```

Allow Bluetooth access when macOS prompts. The KW36 starts advertising
automatically after BLE initialization; no button press is required. The red
OpenSDA LED marked LED1 is reset-related, not an advertising indicator. Click
**Scan**, select `KW36_DOBLE`, and wait for the handshake result. The app keeps
the BLE connection and channel open until you click **Disconnect**.

After the handshake passes, use **CAN 2.0 · 500 kbps** or
**CAN FD · 500/2000 kbps** to switch CAN0. Each command queues one standard
frame with ID `0x321`. Classic mode sends 8 bytes (`A0`–`A7`); FD mode sends
64 bytes (`A0`–`DF`) with BRS. Configure CANoe for the selected mode before
sending the command so the frame can be ACKed.
After selecting a mode, the tester polls for a standard data response on CAN ID
`0x432` and displays the latest frame's format, flags, and payload bytes.

## On-demand KWP2000 DID read

Enter an ECU address and local identifier as hexadecimal bytes and click
**Read DID**. The request is an 8-byte L2CAP SDU:

| Offset | Value |
| --- | --- |
| 0–3 | ASCII `DBLE` |
| 4 | Message type `0x02` (READ_DID) |
| 5 | Diagnostic command version `1` |
| 6 | ECU address |
| 7 | KWP local identifier (DID) |

The KW36 starts the TP2.0 connection and KWP session setup only after this
request. It performs the donor stack's session (`0x10 0x89`), ECU identification
(`0x1A 0x9B`), and routine (`0x31 0xB8 0x00 0x00`) setup before requesting the
DID (`0x21 <DID>`). A successful response is 22 bytes: `DBLE`, type `0x82`,
version `1`, status `0`, echoed ECU and DID, data length `12`, then the 12-byte
DID data. Error responses have a zero data length and status `1` invalid
request, `2` busy, `3` CAN setup failure, `4` KWP/ECU failure, or `5` timeout.
Status `6` means the KW36 could not initialize the diagnostic stack.

The first diagnostic request switches CAN0 to classic CAN at 500 kbps without
sending the CAN test frame. The TP2.0/KWP session is kept for subsequent DID
reads and closed when the L2CAP channel or BLE connection disconnects. CAN
mode changes are unavailable while this diagnostic session is active.

Finding the peripheral confirms BLE advertising; **L2CAP channel open** confirms
the CoC connection; a **PASS** confirms the metadata handshake.
