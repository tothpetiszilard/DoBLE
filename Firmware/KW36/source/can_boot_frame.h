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
#define CAN_RX_FLAG_EXT      (0x08U)
#define CAN_RX_DATA_MAX      (64U)

typedef struct _can_rx_frame
{
    uint32_t identifier;
    uint8_t length;
    uint8_t flags;
    uint8_t data[CAN_RX_DATA_MAX];
} canRxFrame_t;

/* Classic / CAN FD standalone test mode */
status_t CAN_SetModeAndTransmit(canMode_t mode);
status_t CAN_TryReadResponse(canRxFrame_t *frame, bool *hasFrame);

/* Interrupt-driven diagnostic mode (VWTP Classic CAN 500 kbps + ISO-TP Classic/CAN FD) */
status_t CAN_ConfigureForDiagnostics(void);
status_t CAN_ConfigureForIsoTp(canMode_t mode, bool brs, uint32_t rxId, bool extId);
void CAN_ReleaseDiagnostics(void);
void CAN_SetDiagnosticNotifyTask(void *taskHandle, uint32_t notifyBit);
void CAN_SetDiagnosticDataRxId(uint16_t rxId);
status_t CAN_SendDiagnosticFrame(uint16_t identifier, uint8_t length, const uint8_t *data);
status_t CAN_SendIsoTpFrame(uint32_t identifier, uint8_t length, const uint8_t *data, uint8_t flags);
status_t CAN_PopDiagnosticFrame(canRxFrame_t *frame, bool *hasFrame);
status_t CAN_FlushDiagnosticTx(uint32_t timeoutMs);

#endif /* CAN_BOOT_FRAME_H */
