Overview
========
The application advertises a BLE peripheral and accepts an LE credit-based
L2CAP connection for a raw byte-echo test. It does not implement OTA updates.

Toolchain supported
===================
- IAR Embedded Workbench 8.32.4
- MCUXpresso IDE 10.3.1

Hardware requirements
=====================
- Mini/micro USB cable
- FRDM-KW36 board

Board settings
==============
No special board setting.

Prepare the Demo
================
1.  Connect a mini/micro USB cable between the PC host and the OpenSDA USB port on the board.
3.  Download the program to the target board.
4.  Press reset, then press PB1 (PTB18, active low) to start advertising.
    PTC2 is PB2 and does not start advertising in this example.
    The red OpenSDA LED marked LED1 is reset-related, not an advertising indicator.

Running the demo
================
Use the macOS L2CAP echo tester in tools/macos_l2cap_tester.

Connecting to the L2CAP channel from macOS
==========================================
After pressing PB1, connect to the advertising peripheral (KW36_ECHO) with the
macOS tester. It opens the LE credit-based L2CAP channel on PSM 0x004F (decimal
79), sends a 64-byte binary probe, and reports PASS only if the KW36 echoes the
same bytes back.
