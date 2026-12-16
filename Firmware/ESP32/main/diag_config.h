#ifndef DIAG_CONFIG_H_
#define DIAG_CONFIG_H_

/*
 * ESP32-S Hardware Pinout (SIT1051AT/3 CAN transceiver, VIO = 3.3V)
 *   STB = LOW  (0): Normal mode (TX & RX active)
 *   STB = HIGH (1): Standby/Silent mode
 */
#define DOBLE_CAN_TX_GPIO               (21)
#define DOBLE_CAN_RX_GPIO               (32)
#define DOBLE_CAN_STB_GPIO              (33)
#define DOBLE_CAN_BITRATE_HZ            (500000U)

/* BLE L2CAP CoC settings */
#define DOBLE_BLE_DEVICE_NAME           "ESP32_DOBLE"
#define DOBLE_L2CAP_PSM                 (0x004FU)
#define DOBLE_L2CAP_MTU                 (512U)

/*
 * ESP32 FreeRTOS Task Priority Table (higher number = higher priority, max = 25):
 *   BLE Controller : 23 (ESP-IDF default)
 *   NimBLE Host    : 21 (ESP-IDF default)
 *   DiagCore       : 10 (event-driven CAN / VWTP2.0 / KWP2000 engine)
 *   app_main       :  1 (exits after init)
 *   IDLE           :  0
 */
#define DOBLE_DIAG_TASK_PRIORITY        (10U)
#define DOBLE_DIAG_TASK_STACK_BYTES     (3072U)

/*
 * Diagnostics & CAN Debug Instrumentation Options
 * Override via compiler flags (-DDIAG_DEBUG_ENABLE=0) or edit defaults below.
 */
#ifndef DIAG_DEBUG_ENABLE
#define DIAG_DEBUG_ENABLE               (1)
#endif

#ifndef CAN_DEBUG_STATS_ENABLE
#define CAN_DEBUG_STATS_ENABLE          (DIAG_DEBUG_ENABLE)
#endif

#ifndef DIAG_DEBUG_TRACE_FRAMES
#define DIAG_DEBUG_TRACE_FRAMES         (DIAG_DEBUG_ENABLE)
#endif

#ifndef DIAG_DEBUG_LOG_ENABLE
#define DIAG_DEBUG_LOG_ENABLE           (DIAG_DEBUG_ENABLE)
#endif

#endif /* DIAG_CONFIG_H_ */
