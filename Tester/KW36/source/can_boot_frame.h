#ifndef CAN_BOOT_FRAME_H
#define CAN_BOOT_FRAME_H

#include "fsl_common.h"

typedef enum _can_mode
{
    kCanModeClassic_c = 0U,
    kCanModeFd_c = 1U
} canMode_t;

#define CAN_RX_FLAG_FD       (0x01U)
#define CAN_RX_FLAG_BRS      (0x02U)
#define CAN_RX_FLAG_OVERRUN  (0x04U)
#define CAN_RX_DATA_MAX      (64U)

typedef struct _can_rx_frame
{
    uint32_t identifier;
    uint8_t length;
    uint8_t flags;
    uint8_t data[CAN_RX_DATA_MAX];
} canRxFrame_t;

status_t CAN_SetModeAndTransmit(canMode_t mode);
status_t CAN_ConfigureForDiagnostics(void);
void CAN_ReleaseDiagnostics(void);
status_t CAN_SendDiagnosticFrame(uint16_t identifier, uint8_t length, const uint8_t *data);
status_t CAN_WaitReadDiagnosticFrame(canRxFrame_t *frame, uint32_t timeoutMs, bool *hasFrame);
status_t CAN_TryReadResponse(canRxFrame_t *frame, bool *hasFrame);

#endif
