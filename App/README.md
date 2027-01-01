# DoBLE Diagnostic Tester

The Tkinter GUI runs on macOS, Windows, and Linux with Python 3 and Tk installed.
Live BLE uses macOS CoreBluetooth or Linux BlueZ with Bleak and supports
`KW36_DOBLE` and `ESP32_DOBLE` testers. The original Mac
tester remains available. Quit it before connecting with this tester.

From the repository root, build and run on macOS with the Xcode command line
tools installed:

```sh
sh App/macos/build.sh
python3 App/tester.py
```

Allow Bluetooth access if prompted. The app scans for 15 seconds and connects
automatically if it finds one tester. If it finds multiple testers, select one
by number; their Bluetooth identifiers distinguish devices with the same name.
Choose an ECU preset or type a hexadecimal ECU address,
then click **Read ECU ID**. The ECU information table stays above the
**Measurement blocks**, **Error codes**, and **Coding** tabs. It shows
printable ASCII and uses a dot for nonprintable bytes. On **Measurement blocks**,
select one or more blocks and click **Start live polling**. Blocks are polled in order with one request in flight.
Use **Add block** to enter another block number in decimal.

On Linux, install Bleak in the same Python environment used to launch the GUI.
For example, from the repository root:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install bleak
python App/tester.py
```

The BlueZ service and a powered-on Bluetooth adapter must also be available.
Close other BLE tools or testers before connecting.

To record measurements, click **Start CSV logging...**, choose a new or
existing DoBLE CSV file, and start live polling. The tester appends one row per
successful reply for a selected block, with the UTC receive timestamp, ECU
address, decimal DID, four decoded fields, and raw payload bytes in hex.
Logging follows the polling rate; it adds no requests. Stopping polling pauses
logging. **Stop CSV logging** or disconnecting closes the file.

With live polling stopped, **Read ECU ID** also displays the software part
number, revision, short coding and packed workshop identifiers (WSC, importer,
equipment) when the reply matches the VW layout. The decoded revision handles
the high-bit flag found on older 8P clusters and BCM modules; the raw ASCII view still marks
that byte as nonprintable. **Read HW part number** uses a separate identification
request. Unsupported ECU layouts and services may not return these fields.

For ECUs with submodules, **Read ECU ID** also fills the **Submodules** tab.
It shows each submodule's software part number, revision, component description,
short coding, and WSC/importer/equipment; selecting a row exposes its raw reply.
The parent remains in the ECU information table and controls LBL matching.
Submodule numbers are record indices, not independently selectable TP2 addresses.
The supplied BCM capture at TP2 address `20` identifies wiper `2K1955119C`
(`0501`) and rain/light sensor `1K0955559AF` (`0204`).
The LWR capture at TP2 address `06` identifies parent `5M0907357A` (`0001`)
and left/right AFS modules `1K0941329` (`0002`). These modules use the normal
`03` short-coding marker rather than the BCM's `21`/`22` markers; sequence
position distinguishes them even though their part numbers are identical.
These fields are read-only; submodule coding writes are not supported.

Unrecognized submodule layouts remain visible as **Unrecognized layout**, with
their raw reply selectable; they do not erase the parent or other submodules.
For live connections, unrecognized identification layouts and reply-parsing
failures are automatically appended to `~/.doble/unknown-replies.jsonl`
(`~` is your home directory). Each JSON line contains the UTC timestamp,
selected ECU name and TP2 address, request bytes, reason, helper response kind,
and its exact response text, including the complete parent/submodule sequence
received by the app. No CAN capture or additional diagnostic request is needed.
The footer shows the save path or an explicit file-write error. Identical
failures are saved once per app session; distinct replies and later sessions
append to the same file. Normal ECU negative responses and demo data are not
logged. These files stay local; inspect their diagnostic contents before sharing.

Multi-record reads require the updated KW36 or ESP32 firmware **and** PC BLE
helper (on macOS, rebuild with `sh App/macos/build.sh`). Firmware only starts
the diagnostic session, then forwards the PC-requested identification records
without caching them. An interrupted or malformed sequence is reported as an
error, not as a complete list. Older firmware only returns the parent record.

Use the top **Diag session (`0x10`)** bar to switch KWP2000 diagnostic sessions
(`0x89` VAG Standard Diagnostic, `0x81` Standard/Default, `0x83` End-of-Line,
`0x84` Special/Memory Read, `0x85` Programming, `0x86` Extended/Engineering, or
any custom hex byte `00–FF`), or click **End (`0x20`)** to stop the active
session. **Load LBL...** is also available in the persistent ECU header across
all tabs.

Open the **Coding** tab after reading the ECU ID to decode the current short
coding (`Cxx` records) or long coding (`LC` records when present in a plaintext
LBL), edit **New coding** and packed **WSC / Importer / Equipment** values (or
use the interactive **LBL Coding Assistant** controls), preview the exact
`3B 9A` PDU, and click **Write Coding (3B 9A)...**. After confirmation and a
`7B 9A` reply, the tester waits 3 seconds for ECU re-initialization and
automatically re-reads `1A 9B` to verify the stored coding.

For gateway `1K0 907 530 P`, enter `1F` as the TP2.0 address (not VCDS
address `19`) and click **Read ECU ID**. When the ID indicates long coding,
the tester reads `1A 9A` for the nine coding bytes and WSC. Open **Coding**
to inspect hex and binary values without an LBL (or decode `LC` entries when a
plaintext LBL has them). The plaintext `1K-19.lbl`
is a redirect index: it confirms the nine-byte format for this part and
points to `1K0-907-530-V3.clb`, but contains no bit descriptions. The tester
does not read encrypted CLB files.
After a gateway ID read, the tester also requests its `1A 9F` installation list.
The selector then shows coded modules using the TP2 IDs supplied by the gateway;
these reflect gateway coding, not a live presence check. Unknown workshop
addresses are shown as `Address XX`. If the read fails or the reply is malformed,
the last successful list is retained, or the A3-capture-based default is used
if no list has been read. An unexpected disconnect retains the list for
reconnecting to the same vehicle; an intentional disconnect restores the defaults.
Manual TP2 address entry remains available. Demo mode simulates the list and
replays the gateway identification capture at `1F`; live gateway operation
has not been verified.

On the **Error codes** tab, **Read DTCs** shows the stored codes and their status bytes in hex. Save the
results before clearing. **Clear DTCs...** is always available; confirm the
target in the prompt. Clearing can
erase fault history and associated records. After a matching acknowledgment,
the tester automatically reads the faults again. Active faults may still be
reported. A failed readback does not mean there are no faults. Only a complete
response received through the bridge is presented as a DTC list.
Read, clear and readback were verified on cluster `07` (`8P0920932G`, `0090`).
Engine `01` has not been tested live. The service bytes are for VW KWP2000 over
TP2.0, not the K-line protocol used by [KLineKWP1281Lib](https://github.com/domnulvlad/KLineKWP1281Lib/).
Flash/ROM/EEPROM programming services are not implemented.

On the **Security access** tab, a single **Unlock** button sends the KWP2000
SecurityAccess seed request and, immediately on its reply, sends the login key
(seed + pre-filled **Addend**, as four big-endian bytes) — no second press, so
the seed cannot time out. An all-zero seed means the level is already unlocked
and no key is sent. Supported levels are adaptation/readout (`03`/`04`, addend
`13861` / `0x3625`), table 2 (`05`/`06`, state `0x14`, addend `53646` / `0xD18E`,
per `docs/seedandkey.md`) and programming (`01`/`02`). The addend defaults per
level but can be edited in the **Addend** field. When
the loaded LBL file lists security or login records (`Sxx` / `Lxx`),
the tester displays them with quick-apply buttons next to the manual input.

The **Adaptation**, **Basic settings**, and **Output tests** tabs implement the
VAG KWP2000 `0x31 B8/B9/BA/BB` and `0x32 B8` routine family:
- **Adaptation (`01 03`)**: Lists `A<ch>` channels and documentation from the
  loaded LBL, reads any channel `0–255` (`31 B8 00 00` → `31 B8 01 03` →
  `31 B9 01 03 <ch>` → `31 BA 01 03`) including optional `0x04` live measurement
  triples, tests temporary values (`31 B9 01 03 <val16>`), saves values with
  packed 6-byte WSC (`31 BB 01 03 <val16> <wsc6>`) after confirmation, and exits
  via `32 B8 01 03`. Unlock Security Access first on channels that require it.
- **Basic settings (`00 <grp>`)**: Lists `B<grp>` groups and specifications from
  the loaded LBL, enters and reads any group `0–255` (`31 B8 00 <grp>` +
  `31 BA 00 <grp>`) with optional live polling, supports **ON / OFF / Next**
  (`31 B9 00 <grp>`) and **Write / Save** (`31 BB 00 <grp>`) with optional hex
  parameter bytes, and exits via `32 B8 00 <grp>`.
- **Output tests (`01 02` / `01 07`)**: Lists `T<code>` actuator names from the
  loaded LBL, starts sequential output testing (`31 B8 01 02`), steps the 2-press
  actuator cycle (`31 B9 01 02`), supports selective component activation via
  `31 B8 01 07 <code16>` / `31 B9 01 07`, reads/polls both component-selection
  replies (`09 03 <code16> FF`) and active-actuation replies (`02 25 00 00`,
  detecting the `0x04AB` end sentinel), and stops via `32 B8 01 02` / `01 07`.

The Engine (`01`) and Instrument Cluster (`07`) presets and suggested
blocks are based on the 8P bench setup. Other ECUs may not support all
blocks. The tester decodes KWP measurement fields, including numeric values,
status/bit fields, and text pairs. Time values use `h:mm` (for example, `2:05`).
Mileage fields of type `0x24` report distance in 10 km steps, so the final
odometer digit is not available from that field. Unknown encodings are shown as
hex. Selected blocks appear as live rows with four readings and their labels.
Complete raw payloads are available in the CSV log.

**Read ECU ID** selects an LBL by the ECU's software part number, not its
diagnostic address. It looks in the repository root, `LBL/`, and `App/profiles/`
for a part-number filename such as `8P0-920-932-G.lbl` (spaces, hyphens, and
case don't matter), `REDIRECT` index entries when present, and verified aliases:
the 8P `930` cluster family uses MY7, while `932` and `8P0 920 931 E`
use MY8. The 8P_Dash BMM engine (`03G 906 021 JH`) uses `03G-906-021-BMM.lbl`
if present, otherwise the bundled [8P_Dash BMM profile](profiles/03G-906-021-BMM-8P-Dash.lbl).

If there is no match, or you want a different file, use **Load LBL...**.
A manual selection overrides the automatic match for that software part
number during the current run. Loaded LBL files populate measurement blocks,
adaptation channels (`Axxx`), basic settings (`Bxxx`), coding (`Cxx`/`LC`),
security/login constants (`Sxx`/`Lxx`), and output test component names (`Txxxx`).

Demo mode works on any supported platform without Bluetooth:

```sh
python3 App/tester.py --demo
python3 -m unittest discover -s App
```

### Replay ASC identification captures

Replay one or more Vector ASC files without Bluetooth, CAN hardware, firmware
builds, or additional packages (Python 3.10+ with the app's Tkinter module):

```sh
python3 App/replay.py App/fixtures/ESP.asc App/fixtures/Door.asc App/fixtures/Steering.asc
python3 App/replay.py App/fixtures/Door.asc --ecu 22
python3 App/replay.py App/fixtures/Steering.asc --gui
```

Paths outside the repository work too, for example `~/Downloads/ESP.asc`.
The script discovers negotiated TP2 CAN IDs and all captured `1A 9B` reads,
including multiple ECUs per file. The CLI prints raw replies (including TP2
length/continuation flags and response-pending PDUs), decoded IDs, coding/WSC
where recognized, submodules, and explicit errors. `--ecu` filters by
hexadecimal **TP2 address**, not workshop address.

`--gui` also opens the actual PC tester with a capture/session selector and
raw-response preview. Selecting a read immediately displays it; **Read ECU ID**
repeats it. Live connection, polling, hardware-ID reads, DTC reads, and CSV
logging are disabled. No BLE helper is started, no diagnostic requests are
transmitted, and replay data is not added to the live unknown-reply log.

This is an offline **PC decoder replay**, not firmware/transport emulation:
original delays, ACK timing and setup retries are not replayed. It accepts
hexadecimal Vector CANFD rows carrying classic CAN data and classic CAN `d`
rows. A negotiated channel must be present before each read. Pending replies,
separators and exact repeated frames are handled, but unknown continuation
formats are preserved and flagged, not joined or decoded speculatively.
Incomplete sequences cannot be reported as a successful partial read.
Only identification exchanges are replayed; uncaptured follow-up requests
are explicitly unavailable.

Exit codes are **0** for fully decoded reads, **1** for unrecognized layouts
or incomplete reads, and **2** for input/GUI errors or no matching reads.
The three supplied files contain 12 reads; current decoders flag six,
including the ESP's `5A 54` continuation and steering-wheel marker `00`.
These reports intentionally expose existing decoder limitations rather
than changing the live parser as part of this script.

The platform helpers own the BLE handshake, L2CAP framing, and timeouts. Their
line-oriented standard I/O interface reports `DEVICES <JSON list>` when multiple
testers are found and accepts `SELECT <zero-based index>`, then reports
`READY <device name>` and accepts an ECU
address followed by the request bytes in space-separated hex. There is no KWP
whitelist: any SID and request length (ECU address plus 1–254 request bytes)
is forwarded, including security access `27 05`/`27 06` with a 4-byte key.
Replies are `OK <hex KWP reply>`, `IDS <JSON array of hex KWP replies>`
(parent first, then submodules), or `STATUS <decimal DoBLE status>`; a
transport or protocol error emits `ERR <message>` and exits.
On the BLE wire, diagnostic response status `7` carries an intermediate
`5A 9B` record, and status `0` carries the final record. Other status values
remain terminal errors. The TP2 length high bit indicates continuation for
`1A 9B`; one-byte `5A` separators are acknowledged but not forwarded.
The helpers collect at most 64 records within the existing request timeout.
