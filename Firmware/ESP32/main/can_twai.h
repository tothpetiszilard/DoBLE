#ifndef CAN_TWAI_H_
#define CAN_TWAI_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define CAN_RX_FLAG_OVERRUN  (0x04U)
#define CAN_RX_FLAG_EXT      (0x08U)
#define CAN_CLASSIC_DATA_MAX (8U)

typedef struct
{
    uint32_t identifier;
    uint8_t length;
    uint8_t flags;
    uint8_t data[CAN_CLASSIC_DATA_MAX];
} canRxFrame_t;

void CAN_InitHardware(void);
esp_err_t CAN_ConfigureForDiagnostics(void);
esp_err_t CAN_ConfigureForIsoTp(uint32_t rxId, bool extId);
void CAN_ReleaseDiagnostics(void);
void CAN_SetDiagnosticNotifyTask(void *taskHandle, uint32_t notifyBit);
void CAN_SetDiagnosticDataRxId(uint16_t rxId);
esp_err_t CAN_SendDiagnosticFrame(uint16_t identifier, uint8_t length, const uint8_t *data);
esp_err_t CAN_SendIsoTpFrame(uint32_t identifier, uint8_t length, const uint8_t *data, uint8_t flags);
esp_err_t CAN_PopDiagnosticFrame(canRxFrame_t *frame, bool *hasFrame);
esp_err_t CAN_FlushDiagnosticTx(uint32_t timeoutMs);

#endif /* CAN_TWAI_H_ */
