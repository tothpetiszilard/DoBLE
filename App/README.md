# DoBLE Diagnostic Tester

The Tkinter GUI runs on macOS, Windows, and Linux with Python 3 and Tk installed.
Live BLE currently uses macOS CoreBluetooth; no firmware change is needed if
the KW36 already supports DoBLE KWP diagnostics. The original Mac tester remains
available. Quit it before connecting with this tester.

From the repository root, build and run on macOS with the Xcode command line
tools installed:

```sh
sh App/macos/build.sh
python3 App/tester.py
```

Allow Bluetooth access if prompted. The helper connects to the first
`KW36_DOBLE` it finds. Choose an ECU preset or type a hexadecimal ECU address,
then click **Read ECU ID**. The app shows printable ASCII and uses a dot for
nonprintable bytes. Select one or more measurement blocks and click **Start
live polling**. Blocks are polled in order with one request in flight.
Use **Add block** to enter another block number in decimal.

The Engine (`01`) and Instrument Cluster (`07`) presets and suggested
blocks are based on the 8P bench setup. Other ECUs may not support all
blocks. The tester decodes KWP measurement fields, including numeric values,
status/bit fields, and text pairs. Time values use `h:mm` (for example, `2:05`).
Mileage fields of type `0x24` report distance in 10 km steps, so the final
odometer digit is not available from that field. Unknown encodings are shown as
hex. Selected blocks appear as live rows with four readings and their labels.
The focused block's complete raw payload is available below the live display.

The instrument-cluster preset loads `8P0-920-xxx-17-MY7.lbl` from the repository
root or `LBL/` when present. For another ECU or model year, click **Load LBL...**
and select the matching measuring-block label file. Its groups become selectable
blocks, and the details pane pairs field names and notes with live values. LBL
files describe the fields; the ECU's payload still determines numeric
conversion. Adaptation, coding, and redirect-only files are not used to send
diagnostic commands. Supply your own label files; the app does not bundle them.

Demo mode works on any supported platform without Bluetooth:

```sh
python3 App/tester.py --demo
python3 -m unittest discover -s App
```

The macOS helper owns the BLE handshake, L2CAP framing, and timeouts. Its
line-oriented standard I/O interface reports `READY`, then accepts an ECU
address, service, and parameter as space-separated hex bytes. It supports
only ECU identification (`1A 9B`) and local-identifier reads (`21 xx`).
Replies are `OK <hex KWP reply>` or `STATUS <decimal KW36 status>`; a
transport or protocol error emits `ERR <message>` and exits.
