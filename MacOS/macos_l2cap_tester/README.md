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
**Read DID**. The Mac app builds the `21 <DID>` request and sends it using the
KWP message below. It checks the reply's `61 <DID>` prefix and displays the
first 12 data bytes as before. If the ECU rejects the read, the app displays
its negative response code.

The KW36 still performs its existing session setup. The legacy `0x02`/`0x82`
DID-specific messages have been removed; update the Mac app and firmware together.

## Raw KWP2000 service request

Any KWP2000 service can be sent to any ECU address with message type `0x03`.
Enter the ECU address and the request bytes (service ID first, e.g. `1A 9B`,
`18 02 FF 00`, `31 B8 00 00`) in **KWP2000 · Raw service request** and click
**Send**. The request SDU is:

| Offset | Value |
| --- | --- |
| 0–3 | ASCII `DBLE` |
| 4 | Message type `0x03` (KWP_REQUEST) |
| 5 | KWP command version `1` |
| 6 | ECU address |
| 7 | Request length N (1–254) |
| 8… | N request bytes, starting with the service ID |

The KW36 opens the TP2.0 channel and performs the same session setup as for DID
reads if needed, sends the bytes unchanged, and waits for the ECU's final
reply. During setup and diagnostic requests, response-pending replies
(`7F <SID> 78`) restart the 5 s response timer, even if the ECU sets the
high bit of the TP2.0 length field. The reply SDU is:

| Offset | Value |
| --- | --- |
| 0–3 | ASCII `DBLE` |
| 4 | Message type `0x83` (KWP_RESPONSE) |
| 5 | Version `1` |
| 6 | Status |
| 7 | Echoed ECU address |
| 8 | Echoed request service ID |
| 9 | Response length M (0–254) |
| 10… | M bytes of the complete ECU reply, starting with its response SID |

Status `0` means the ECU answered; the payload is the ECU's reply as-is, so a
negative response (`7F <SID> <NRC>`) is returned with status `0` and the app
decodes the NRC. Non-zero statuses carry no payload: `1` invalid request, `2` busy,
`3` CAN setup failure, `4` KWP/ECU failure, `5` timeout, or `6` diagnostic stack
initialization failure.

The first diagnostic request switches CAN0 to classic CAN at 500 kbps without
sending the CAN test frame. The TP2.0/KWP session is kept for subsequent DID
reads and raw requests and closed when the L2CAP channel or BLE connection disconnects. CAN
mode changes are unavailable while this diagnostic session is active.

Finding the peripheral confirms BLE advertising; **L2CAP channel open** confirms
the CoC connection; a **PASS** confirms the metadata handshake.
