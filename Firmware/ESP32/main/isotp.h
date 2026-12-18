#ifndef ISOTP_H_
#define ISOTP_H_

#include <stdbool.h>
#include <stdint.h>

/* Frame flags shared with CAN driver (matches CAN_RX_FLAG_* in can_boot_frame.h) */
#define ISOTP_CAN_FLAG_FD           (0x01U)
#define ISOTP_CAN_FLAG_BRS          (0x02U)
#define ISOTP_CAN_FLAG_OVERRUN      (0x04U)
#define ISOTP_CAN_FLAG_EXT          (0x08U)

/* ISO 15765-2 framing constants */
#define ISOTP_CLASSIC_FRAME_SIZE    (8U)
#define ISOTP_FD_FRAME_SIZE         (64U)
#define ISOTP_PADDING_BYTE          (0x55U)

/* Buffer limits */
#define ISOTP_MAX_TX_LEN            (360U)
#define ISOTP_MAX_RX_LEN            (2048U)

/* ISO 15765-2 / ISO 14229-1 default timings (milliseconds) */
#define ISOTP_TIMEOUT_N_BS_MS       (1000U)
#define ISOTP_TIMEOUT_N_CR_MS       (1000U)
#define ISOTP_UDS_P2_TIMEOUT_MS     (2000U)
#define ISOTP_UDS_P2_STAR_TIMEOUT_MS (5000U)
#define ISOTP_MAX_WFT               (10U)

/* Flow Control parameters advertised by this tester on RX */
#define ISOTP_RX_BLOCK_SIZE         (0U)
#define ISOTP_RX_STMIN              (0U)

typedef enum
{
    ISOTP_TX_OK = 0U,
    ISOTP_TX_BUSY = 1U,
    ISOTP_TX_ERR = 2U
} IsoTp_TxStatusType;

typedef enum
{
    ISOTP_RESULT_IDLE = 0U,
    ISOTP_RESULT_PENDING = 1U,
    ISOTP_RESULT_OK = 2U,
    ISOTP_RESULT_ERR = 3U,
    ISOTP_RESULT_TIMEOUT = 4U
} IsoTp_ResultType;

typedef struct
{
    uint32_t txCanId;
    uint32_t rxCanId;
    uint8_t frameSize; /* ISOTP_CLASSIC_FRAME_SIZE (8) or ISOTP_FD_FRAME_SIZE (64) */
    bool isFd;
    bool brs;
    bool extId;
} IsoTp_ConfigType;

typedef IsoTp_TxStatusType (*IsoTp_SendFrameFn)(uint32_t canId,
                                                uint8_t length,
                                                const uint8_t *data,
                                                uint8_t flags);

void IsoTp_Init(IsoTp_SendFrameFn sendFn);
void IsoTp_Reset(void);

bool IsoTp_StartUdsRequest(const IsoTp_ConfigType *cfg,
                           const uint8_t *reqData,
                           uint16_t reqLen);
void IsoTp_Receive(uint32_t canId, uint8_t length, const uint8_t *data, uint8_t flags);
void IsoTp_Tick(uint32_t elapsedMs);
void IsoTp_Process(void);

IsoTp_ResultType IsoTp_GetResult(const uint8_t **respData, uint16_t *respLen);
uint32_t IsoTp_GetNextWaitMs(void);

uint8_t IsoTp_RoundUpCanLength(uint8_t length, bool isFd);

#endif /* ISOTP_H_ */
