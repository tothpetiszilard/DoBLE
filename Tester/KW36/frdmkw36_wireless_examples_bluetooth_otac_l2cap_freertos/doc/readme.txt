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

CAN startup and runtime mode selection
======================================
At startup the application configures classic CAN 2.0 at 500 kbps and queues
one standard frame: ID 0x321, DLC 8, payload A0 A1 A2 A3 A4 A5 A6 A7.
Classic mode uses an explicit 16-time-quantum timing configuration (87.5%
sample point); the SDK's classic timing calculator does not find a valid
prescaler for this bitrate and source clock.

The board routes CAN0 TX/RX to PTC3/PTC4, exposed through the FRDM-KW36 CAN
connector. The FlexCAN example's hardware instructions require a 12 V supply
at J32 on each FRDM-KW36 board; USB power alone may not power the CAN
transceiver. Follow the board's specified J32 voltage and polarity, and keep
the CAN bus properly terminated.

After connecting with the macOS tester and passing the L2CAP echo check, use
the CAN 2.0 or CAN FD button to switch the board at runtime. The FD setting is
500 kbps nominal and 2 Mbps data rate with bit-rate switching enabled. At the
16 MHz CAN clock (62.5 ns per TQ), nominal timing is SJW 7, SEG1 7, SEG2 7,
PROPSEG 17 (32 TQ, 78.13% sample point); data timing is SJW 2, SEG1 5, SEG2 2,
PROPSEG 0 (8 TQ, 75% sample point). Transceiver delay compensation is enabled
for BRS. The FD frame uses BRS and carries 64 bytes (A0 through DF, DLC 15);
the classic frame remains 8 bytes. Each command reconfigures CAN0 and queues
one frame with ID 0x321. Set CANoe to the selected bus mode before expecting an
ACK or a decoded frame.
After a mode is selected, the tester polls the KW36 over L2CAP for a standard
data frame received on CAN ID 0x432. The latest response's format, flags, and
payload bytes are shown in the tester. Classic payloads up to 8 bytes and CAN
FD payloads up to 64 bytes are supported.

The command is a five-byte L2CAP SDU: `43 41 4E 01 00` for classic CAN or
`43 41 4E 01 01` for CAN FD. The six-byte response starts with `43 41 4E 01`,
then echoes the mode and provides a status byte (0 success, 1 invalid command,
2 configuration/transmit-mailbox failure). The tester polls with
`43 41 4E 01 02`; non-command L2CAP data continues to be echoed unchanged.
