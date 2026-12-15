#ifndef DIAGCORE_H_
#define DIAGCORE_H_

#include "stdint.h"

#define DIAG_OK       (0u)
#define DIAG_ERR      (1u)
#define DIAG_BUSY     (2u)
#define DIAG_CAN_ERROR (3u)
#define DIAG_PENDING  (4u)

#define DIAG_STATUS_OK          (0U)
#define DIAG_STATUS_BUSY        (1U)
#define DIAG_STATUS_CAN         (2U)
#define DIAG_STATUS_ECU         (3U)
#define DIAG_STATUS_TIMEOUT     (4U)

typedef uint8_t Diag_ReturnType;
typedef void (Diag_CallbackType)(uint8_t, uint8_t, uint8_t, const uint8_t *, uint8_t);

extern Diag_ReturnType Diag_Init(Diag_CallbackType *cb);
extern Diag_ReturnType Diag_DeInit(void);
extern void Diag_Cyclic(void *pvParameters);
extern Diag_ReturnType Diag_ReqDid(uint8_t ecuId, uint8_t did);

#endif // DIAGCORE_H_