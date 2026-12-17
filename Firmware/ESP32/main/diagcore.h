#ifndef DIAGCORE_H_
#define DIAGCORE_H_

#include <stdint.h>

#define DIAG_OK                 (0U)
#define DIAG_ERR                (1U)
#define DIAG_BUSY               (2U)
#define DIAG_CAN_ERROR          (3U)
#define DIAG_PENDING            (4U)

#define DIAG_STATUS_OK          (0U)
#define DIAG_STATUS_BUSY        (1U)
#define DIAG_STATUS_CAN         (2U)
#define DIAG_STATUS_ECU         (3U)
#define DIAG_STATUS_TIMEOUT     (4U)
#define DIAG_STATUS_MORE        (5U)

#define DIAG_MAX_DATA_LEN       (254U)

typedef uint8_t Diag_ReturnType;
/* DIAG_STATUS_MORE delivers an intermediate identification record; a final callback follows. */
/* status, ecuId, complete KWP response (SID first, may be a 0x7F negative response), length */
typedef void (Diag_CallbackType)(uint8_t status, uint8_t ecuId,
                                 const uint8_t *dataPtr, uint16_t dataLength);

extern Diag_ReturnType Diag_Init(Diag_CallbackType *cb);
extern Diag_ReturnType Diag_DeInit(void);
extern void Diag_Cyclic(void *pvParameters);
extern Diag_ReturnType Diag_Request(uint8_t ecuId, const uint8_t *reqPtr, uint16_t reqLen);

#endif /* DIAGCORE_H_ */
