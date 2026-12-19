#ifndef VWTP_20_CFG_H_
#define VWTP_20_CFG_H_

#include <stddef.h>
#include <stdint.h>

#include "can_boot_frame.h"

#define VWTP_TXBUFFERSIZE        (256U)
#define VWTP_RXBUFFERSIZE        (256U)
#define VWTP_TICK_PERIOD_MS      (5U)
#define VWTP_MAX_TX_RETRIES      (5U)

#define CAN_OK                   (kStatus_Success)
#define VWTP_SENDMESSAGE(id, len, dataPtr) CAN_SendDiagnosticFrame((id), (len), (dataPtr))

#define VWTP_TPPARAMS_MASK       (1U)
#define VWTP_TPPARAMS_REQUEST    (2U)
#define VWTP_TPPARAMS_RESPONSE   (3U)

#define VWTP_TXTASK_ACK_READY    (1U)

typedef enum
{
    VWTP_CONNECT = 0U,
    VWTP_IDLE,
    VWTP_WAIT,
    VWTP_ACK,
    VWTP_FINISHED
} VwTp_StatesType;

typedef enum
{
    VWTP_DIAG = 0U,
    VWTP_NONDIAG
} VwTp_ModeType;

typedef struct
{
    uint8_t ack : 2;
    uint8_t params : 2;
    uint8_t brk : 1;
} VwTp_TxTasks;

typedef struct
{
    uint16_t rxId;
    uint16_t txId;
    uint8_t blockSize;
    uint8_t ackTimeout;
    uint8_t ips;
    VwTp_ModeType mode;
    void (*rxIndication)(uint8_t *data, uint16_t len);
    void (*txConfirmation)(uint8_t result);
} VwTp_ChannelCfgType;

typedef struct
{
    uint8_t seqCntTx;
    uint8_t ackSeqCntTx;
    uint8_t seqCntRx;
    uint8_t ackSeqCntRx;
    uint8_t rxBuffer[VWTP_RXBUFFERSIZE];
    uint8_t txBuffer[VWTP_TXBUFFERSIZE];
    uint16_t txTimeout;
    uint16_t txDelayTicks;
    uint16_t peerIpsTicks;
    uint8_t peerBlockSize;
    uint8_t peerAckTimeout;
    uint8_t txBlockCnt;
    uint8_t txRetryCnt;
    uint8_t rxTimeout;
    uint16_t rxSize;
    uint16_t txSize;
    uint16_t txOffset;
    uint16_t txAckOffset;
    VwTp_StatesType txState;
    VwTp_StatesType rxState;
    VwTp_TxTasks txFlags;
    VwTp_ChannelCfgType cfg;
} VwTp_ChannelType;

extern VwTp_ChannelType vwtp_channels[1];

#endif /* VWTP_20_CFG_H_ */
