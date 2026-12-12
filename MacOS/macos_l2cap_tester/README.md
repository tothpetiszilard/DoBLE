# KW36 macOS L2CAP Tester

This small CoreBluetooth app scans for the example's `NXP_OTAL` BLE peripheral,
connects to it, and opens its LE credit-based L2CAP channel on PSM `0x004F`.
It does not send data; the firmware channel is intended for OTAP image data.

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
`NXP_OTAL`, and wait for the status to report that the L2CAP channel opened.
The app keeps the BLE connection and channel open until you click **Disconnect**.

Finding the peripheral confirms BLE advertising. The **L2CAP channel open**
status confirms the separate CoC connection succeeded.
