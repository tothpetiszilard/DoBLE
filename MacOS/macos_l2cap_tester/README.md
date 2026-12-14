# KW36 macOS L2CAP Echo Tester

This CoreBluetooth app scans for the `KW36_ECHO` peripheral, connects, and opens
its LE credit-based L2CAP channel on PSM `0x004F`. It sends a 64-byte binary
probe and reports **PASS** only when the exact bytes are echoed back.

## Build and run

From this directory:

```sh
sh build.sh
open build/KW36L2CAPTester.app
```

Allow Bluetooth access when macOS prompts. On the board, press PB1 (PTB18,
active low) to start advertising; the PTC2 button is PB2 and does not start
advertising. The red OpenSDA LED marked LED1 is reset-related, not an
advertising indicator. Click **Scan**, select
`KW36_ECHO`, and wait for the echo test result. The app keeps the BLE connection
and channel open until you click **Disconnect**.

After the 64-byte echo test passes, use **CAN 2.0 · 500 kbps** or
**CAN FD · 500/2000 kbps** to switch CAN0. Each command queues one standard
frame with ID `0x321`. Classic mode sends 8 bytes (`A0`–`A7`); FD mode sends
64 bytes (`A0`–`DF`) with BRS. Configure CANoe for the selected mode before
sending the command so the frame can be ACKed.
After selecting a mode, the tester polls for a standard data response on CAN ID
`0x432` and displays the latest frame's format, flags, and payload bytes.

Finding the peripheral confirms BLE advertising; **L2CAP channel open** confirms
the CoC connection; a **PASS** confirms bidirectional application data transfer.
