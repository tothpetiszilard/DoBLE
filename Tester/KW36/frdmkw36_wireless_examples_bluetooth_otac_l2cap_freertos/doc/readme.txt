Overview
========
The application implements a custom GATT based OTAP Service.
To test the service/profile the Kinetis BLE Toolbox application can be used which is available for both Android and iOS.
For more information, please consult the "BLE Demo Applications User's Guide".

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
Interact with the device using the Kinetis BLE Toolbox or your custom application which supports the implemented BLE profile(s)

Connecting to the L2CAP channel from macOS
==========================================
After pressing PB1, connect to the advertising peripheral (NXP_OTAL) with a macOS CoreBluetooth central,
then open its LE credit-based L2CAP channel using PSM 0x004F (decimal 79). This is
the OTAP L2CAP PSM defined by the example. The example accepts incoming connections
on this registered PSM; the channel carries OTAP image data, not arbitrary application
bytes.
