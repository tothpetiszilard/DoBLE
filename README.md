# DoBLE
Diagnostics over BLE:

The idea:
- Implement a simple diagnostic tester for VAG cars which runs on Linux and MacOS
- No wires, they are always failing... (BLE is now widely available, and new ESP32-S/Cx chips only have BLE, no classic anymore)
- At least be able to read error codes and show measurement groups -> Already outperformed
- Support LBL files, since everyone has many LBL files already, right? :)

<sub>
 Background:<br>
  I had two old, but never unboxed KW36-FRDM boards sitting in the drawer for years waiting to use them for something useful.<br>
  I also have several ESP32 boards and chips, they are great for many tasks, but unfortunately they only support simple CAN2.0. (works fine with older cars, pre ~2014) <br>
  I have 2 old VAG cars at home, and few more in the family. <br>
  I also have several diagnostic tester options already, but none of them are working ony any OS other than Windows... <br>
  I have a great experience in automotive area, and already available open-sourced KWP/VWTP code (see redFIS). <br>
</sub>

<br>
<b> Picture about the current status:</b><br>
<img src="https://github.com/tothpetiszilard/DoBLE/blob/main/media/screenshot1_macOS.jpg" alt="picture">

For ECU identification and live measurement blocks, see the
[portable diagnostic tester](App/README.md).

## Build a flashable KW36 image

Build and merge the DoBLE application with the MCUXpresso OTAP bootloader:

```sh
python3 build_kw36_flash_image.py
```

The script rebuilds both projects and creates `build/kw36_doble_tester_merged.bin`.
The raw binary starts at flash address `0x00000000`, with the bootloader in
`0x00000000-0x00001FFF` and the application starting at `0x00002000`. Flash this
single file at address `0x00000000` using your KW36 programming tool (or just drag and drop into the USB drive KW36-FRDM creates for you and wait).

The default bootloader project is
`/~/Documents/MCUXpressoIDE_25.6.136/workspace/frdmkw36_wireless_examples_framework_bootloader_otap_bm`.
Use `--bootloader-project /path/to/project` (or set `KW36_BOOTLOADER_PROJECT`)
to select a different workspace location. Use `--output /path/to/image.bin` to
choose another output path. The MCUXpresso ARM GCC toolchain and `make` must be
available; if the toolchain is not on `PATH`, the script looks under
`/Applications/MCUXpressoIDE_25.6.136/ide/plugins` by default. Set
`MCUXPRESSO_IDE_ROOT` to a different IDE `ide/plugins` directory if needed.

## Test KWP response-pending and submodule handling

Run the host regression test from the repository root. It uses a mock TP2.0
transport and the supplied [BCM capture](App/fixtures/BCM.asc); no adapter or
ECU is needed. It checks PC-only identification, streamed parent/submodule
records, separators, and timeouts.

```sh
mkdir -p build
cc -std=c99 -Wall -Wextra -Werror -I Firmware/KW36/source \
  Firmware/KW36/source/kwp.c Firmware/KW36/tests/kwp_response_pending_test.c \
  -o build/kwp_response_pending_test
build/kwp_response_pending_test

cc -std=c99 -Wall -Wextra -Werror -I Firmware/ESP32/main \
  Firmware/ESP32/main/kwp.c Firmware/KW36/tests/kwp_response_pending_test.c \
  -o build/esp32_kwp_response_pending_test
build/esp32_kwp_response_pending_test
```
