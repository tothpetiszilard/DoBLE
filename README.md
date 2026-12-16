# DoBLE
Diagnostics over BLE

For ECU identification and live measurement blocks, see the
[portable diagnostic tester](DiagnosticTester/README.md).

## Build a flashable KW36 image

Build and merge the DoBLE application with the MCUXpresso OTAP bootloader:

```sh
python3 build_kw36_flash_image.py
```

The script rebuilds both projects and creates `build/kw36_doble_tester_merged.bin`.
The raw binary starts at flash address `0x00000000`, with the bootloader in
`0x00000000-0x00001FFF` and the application starting at `0x00002000`. Flash this
single file at address `0x00000000` using your KW36 programming tool.

The default bootloader project is
`/Users/tothpetiszilard/Documents/MCUXpressoIDE_25.6.136/workspace/frdmkw36_wireless_examples_framework_bootloader_otap_bm`.
Use `--bootloader-project /path/to/project` (or set `KW36_BOOTLOADER_PROJECT`)
to select a different workspace location. Use `--output /path/to/image.bin` to
choose another output path. The MCUXpresso ARM GCC toolchain and `make` must be
available; if the toolchain is not on `PATH`, the script looks under
`/Applications/MCUXpressoIDE_25.6.136/ide/plugins` by default. Set
`MCUXPRESSO_IDE_ROOT` to a different IDE `ide/plugins` directory if needed.

## Test KWP response-pending handling

Run the host regression test from the repository root. It uses a mock TP2.0
transport; no KW36 or ECU is needed.

```sh
mkdir -p build
cc -std=c99 -Wall -Wextra -Werror -I Tester/KW36/source \
  Tester/KW36/source/kwp.c Tester/KW36/tests/kwp_response_pending_test.c \
  -o build/kwp_response_pending_test
build/kwp_response_pending_test
```
