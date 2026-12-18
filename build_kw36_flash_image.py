#!/usr/bin/env python3
"""Build and merge the KW36 bootloader and DoBLE application flash image."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


FLASH_SIZE = 0x80000
BOOTLOADER_END = 0x2000
DEFAULT_BOOTLOADER_PROJECT = Path(
    "/Users/tothpetiszilard/Documents/MCUXpressoIDE_25.6.136/workspace/"
    "frdmkw36_wireless_examples_framework_bootloader_otap_bm"
)


def parse_intel_hex(path: Path) -> dict[int, int]:
    memory: dict[int, int] = {}
    address_base = 0
    saw_eof = False

    for line_number, line in enumerate(path.read_text(encoding="ascii").splitlines(), 1):
        if not line.startswith(":"):
            raise ValueError(f"{path}:{line_number}: invalid Intel HEX record")

        try:
            record = bytes.fromhex(line[1:])
        except ValueError as error:
            raise ValueError(f"{path}:{line_number}: invalid Intel HEX data") from error

        if len(record) < 5 or len(record) != record[0] + 5:
            raise ValueError(f"{path}:{line_number}: invalid Intel HEX record length")
        if sum(record) & 0xFF:
            raise ValueError(f"{path}:{line_number}: invalid Intel HEX checksum")

        count = record[0]
        address = int.from_bytes(record[1:3], "big")
        record_type = record[3]
        data = record[4 : 4 + count]

        if record_type == 0x00:
            for offset, value in enumerate(data):
                absolute_address = address_base + address + offset
                if absolute_address in memory:
                    raise ValueError(
                        f"{path}:{line_number}: overlapping data at "
                        f"0x{absolute_address:05X}"
                    )
                memory[absolute_address] = value
        elif record_type == 0x01:
            saw_eof = True
            break
        elif record_type == 0x02:
            if count != 2:
                raise ValueError(f"{path}:{line_number}: invalid segment address record")
            address_base = int.from_bytes(data, "big") << 4
        elif record_type == 0x04:
            if count != 2:
                raise ValueError(f"{path}:{line_number}: invalid linear address record")
            address_base = int.from_bytes(data, "big") << 16
        elif record_type not in (0x03, 0x05):
            raise ValueError(
                f"{path}:{line_number}: unsupported Intel HEX record type "
                f"0x{record_type:02X}"
            )

    if not saw_eof:
        raise ValueError(f"{path}: missing Intel HEX end-of-file record")
    if not memory:
        raise ValueError(f"{path}: contains no flash data")
    return memory


def find_toolchain() -> tuple[str, Path | None]:
    gcc = shutil.which("arm-none-eabi-gcc")
    objcopy = shutil.which("arm-none-eabi-objcopy")
    if gcc and objcopy:
        return objcopy, None

    ide_plugins = Path(
        os.environ.get(
            "MCUXPRESSO_IDE_ROOT",
            "/Applications/MCUXpressoIDE_25.6.136/ide/plugins",
        )
    )
    for candidate in sorted(ide_plugins.glob("*/tools/bin/arm-none-eabi-gcc")):
        tool_dir = candidate.parent
        objcopy_path = tool_dir / "arm-none-eabi-objcopy"
        if objcopy_path.is_file():
            return str(objcopy_path), tool_dir

    raise FileNotFoundError(
        "Could not find arm-none-eabi-gcc and arm-none-eabi-objcopy. "
        "Add the MCUXpresso tools/bin directory to PATH or set "
        "MCUXPRESSO_IDE_ROOT to the IDE's ide/plugins directory."
    )


def run(command: list[str], *, env: dict[str, str] | None = None) -> None:
    subprocess.run(command, check=True, env=env)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bootloader-project",
        type=Path,
        default=Path(
            os.environ.get(
                "KW36_BOOTLOADER_PROJECT", str(DEFAULT_BOOTLOADER_PROJECT)
            )
        ),
        help="MCUXpresso bootloader project directory",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent
        / "build"
        / "kw36_doble_tester_merged.bin",
        help="output raw binary path (flashing address is 0x00000000)",
    )
    args = parser.parse_args()

    repository = Path(__file__).resolve().parent
    application_project = repository / "Firmware" / "KW36"
    bootloader_project = args.bootloader_project.expanduser().resolve()
    app_axf = application_project / "Debug" / "kw36_doble_tester.axf"
    bootloader_axf = (
        bootloader_project
        / "Debug"
        / "frdmkw36_wireless_examples_framework_bootloader_otap_bm.axf"
    )
    for required in (
        application_project / "Debug" / "makefile",
        bootloader_project / "Debug" / "makefile",
    ):
        if not required.is_file():
            raise FileNotFoundError(f"MCUXpresso build file not found: {required}")

    objcopy, tool_dir = find_toolchain()
    make = shutil.which("make")
    if not make:
        raise FileNotFoundError("make is required to build the MCUXpresso projects")
    env = os.environ.copy()
    if tool_dir:
        env["PATH"] = str(tool_dir) + os.pathsep + env.get("PATH", "")

    run([make, "-C", str(application_project / "Debug"), "all"], env=env)
    run([make, "-C", str(bootloader_project / "Debug"), "all"], env=env)
    if not app_axf.is_file() or not bootloader_axf.is_file():
        raise FileNotFoundError("A build completed without producing its expected AXF")

    with tempfile.TemporaryDirectory(prefix="kw36-flash-image-") as temporary:
        temporary_dir = Path(temporary)
        app_hex = temporary_dir / "application.hex"
        bootloader_hex = temporary_dir / "bootloader.hex"
        run([objcopy, "-O", "ihex", str(app_axf), str(app_hex)])
        run([objcopy, "-O", "ihex", str(bootloader_axf), str(bootloader_hex)])

        app_memory = parse_intel_hex(app_hex)
        bootloader_memory = parse_intel_hex(bootloader_hex)

    invalid_bootloader = [
        address
        for address in bootloader_memory
        if address < 0 or address >= BOOTLOADER_END
    ]
    if invalid_bootloader:
        raise ValueError(
            "Bootloader data is outside its expected flash region "
            f"0x00000-0x{BOOTLOADER_END - 1:05X}"
        )
    if 0 not in bootloader_memory:
        raise ValueError("Bootloader image does not start at flash address 0x00000")

    invalid_application = [
        address
        for address in app_memory
        if address < BOOTLOADER_END or address >= FLASH_SIZE
    ]
    if invalid_application:
        raise ValueError(
            "Application data is outside its expected flash region "
            f"0x{BOOTLOADER_END:05X}-0x{FLASH_SIZE - 1:05X}"
        )
    if BOOTLOADER_END not in app_memory:
        raise ValueError(
            f"Application image does not start at flash address 0x{BOOTLOADER_END:05X}"
        )

    overlaps = bootloader_memory.keys() & app_memory.keys()
    if overlaps:
        first_overlap = min(overlaps)
        raise ValueError(f"Bootloader and application overlap at 0x{first_overlap:05X}")

    image = bytearray(b"\xFF") * (max(app_memory) + 1)
    for address, value in bootloader_memory.items():
        image[address] = value
    for address, value in app_memory.items():
        image[address] = value

    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary_output: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{output.name}.", dir=output.parent, delete=False
        ) as file:
            temporary_output = Path(file.name)
            file.write(image)
        temporary_output.replace(output)
    finally:
        if temporary_output and temporary_output.exists():
            temporary_output.unlink()

    print(
        f"Created {output} ({len(image)} bytes; bootloader at 0x00000, "
        f"application at 0x{BOOTLOADER_END:05X})"
    )


if __name__ == "__main__":
    main()
