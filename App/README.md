# DoBLE Diagnostic Tester

The Tkinter GUI runs on macOS, Windows, and Linux with Python 3 and Tk installed.
Live BLE currently uses macOS CoreBluetooth; no firmware change is needed if
the KW36 already supports DoBLE KWP diagnostics. The original Mac tester remains
available. Quit it before connecting with this tester.

From the repository root, build and run on macOS with the Xcode command line
tools installed:

```sh
sh DiagnosticTester/macos/build.sh
python3 DiagnosticTester/tester.py
```

Allow Bluetooth access if prompted. The helper connects to the first
`KW36_DOBLE` it finds. Choose an ECU preset or type a hexadecimal ECU address,
then click **Read ECU ID**. The app shows printable ASCII and uses a dot for
nonprintable bytes. Select one or more measurement blocks and click **Start
live polling**. Blocks are polled in order with one request in flight.
Use **Add block** to enter another block number in decimal.

The Engine (`01`) and Instrument Cluster (`07`) presets and suggested
blocks are based on the 8P bench setup. Other ECUs may not support all
blocks. The tester decodes common RPM, temperature, speed, and fuel volume
fields; unknown encodings are shown as hex without guessing at units. The table
shows the first four fields even when the ECU sends more. Select a row to see
and copy its complete raw payload below the table.

Demo mode works on any supported platform without Bluetooth:

```sh
python3 DiagnosticTester/tester.py --demo
python3 -m unittest discover -s DiagnosticTester
```

The macOS helper owns the BLE handshake, L2CAP framing, and timeouts. Its
line-oriented standard I/O interface reports `READY`, then accepts an ECU
address, service, and parameter as space-separated hex bytes. It supports
only ECU identification (`1A 9B`) and local-identifier reads (`21 xx`).
Replies are `OK <hex KWP reply>` or `STATUS <decimal KW36 status>`; a
transport or protocol error emits `ERR <message>` and exits.
