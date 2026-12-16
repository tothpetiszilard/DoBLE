# ESP32-S DoBLE Firmware (CAN 2.0 · VWTP 2.0 · KWP2000)

BLE L2CAP CoC (`PSM 0x004F`, device name `ESP32_DOBLE`) diagnostic adapter for classic CAN 2.0 (500 kbps) using NimBLE and ESP-IDF's `esp_driver_twai`.

## Hardware Wiring (ESP32-S + SIT1051AT/3, VIO = 3.3V)

| Signal | ESP32 GPIO | Notes |
|---|---|---|
| CAN TXD | `GPIO 21` | TWAI TX (`DOBLE_CAN_TX_GPIO`) |
| CAN RXD | `GPIO 32` | TWAI RX (`DOBLE_CAN_RX_GPIO`) |
| Transceiver STB | `GPIO 33` | `LOW` = Normal mode (active during diagnostics), `HIGH` = Standby |

## Build & Flash

```sh
source /Users/tothpetiszilard/Data/ESP32/esp-idf/export.sh
cd Firmware/ESP32
idf.py set-target esp32
idf.py build flash monitor
```

## Debug Options (`main/diag_config.h`)

- `DIAG_DEBUG_ENABLE` (`1` by default): enables `g_diagDebug` counters/state. Set to `0` to strip all diagnostic & CAN debug overhead.
- `CAN_DEBUG_STATS_ENABLE`: enables `g_canDebug` ISR/ring/pool counters.
- `DIAG_DEBUG_TRACE_FRAMES`: enables copying the last 8-byte RX/TX/Connect payloads into `g_diagDebug`.
- `DIAG_DEBUG_LOG_ENABLE`: enables L2CAP connect/disconnect `ESP_LOGI` messages.
