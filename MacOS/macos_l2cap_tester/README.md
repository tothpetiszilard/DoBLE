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

Allow Bluetooth access when macOS prompts. On the board, press PB1 (PTB18,
active low) to start advertising; the PTC2 button is PB2 and does not start
advertising. The red OpenSDA LED marked LED1 is reset-related, not an
advertising indicator. Click **Scan**, select `KW36_DOBLE`, and wait for the
handshake result. The app keeps the BLE connection and channel open until you
click **Disconnect**.

After the handshake passes, use **CAN 2.0 · 500 kbps** or
**CAN FD · 500/2000 kbps** to switch CAN0. Each command queues one standard
frame with ID `0x321`. Classic mode sends 8 bytes (`A0`–`A7`); FD mode sends
64 bytes (`A0`–`DF`) with BRS. Configure CANoe for the selected mode before
sending the command so the frame can be ACKed.
After selecting a mode, the tester polls for a standard data response on CAN ID
`0x432` and displays the latest frame's format, flags, and payload bytes.

Finding the peripheral confirms BLE advertising; **L2CAP channel open** confirms
the CoC connection; a **PASS** confirms the metadata handshake.
