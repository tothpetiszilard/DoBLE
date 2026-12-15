#ifndef DIAG_DEBUG_H_
#define DIAG_DEBUG_H_

#include <stdint.h>

typedef struct
{
    volatile uint32_t requestCount;
    volatile uint32_t rxFrameCount;
    volatile uint32_t canErrorCount;
    volatile uint32_t connectRequestCount;
    volatile uint32_t connectResponseCount;
    volatile uint32_t tpParamsAttemptCount;
    volatile uint32_t tpParamsTxSuccessCount;
    volatile uint32_t closeCount;
    volatile uint32_t lastCloseAtRxCount;
    volatile uint16_t lastRxId;
    volatile uint8_t lastRxLength;
    volatile uint8_t lastRxData[8];
    volatile uint8_t lastRequestEcuId;
    volatile uint8_t lastRequestDid;
    volatile uint16_t lastConnectResponseId;
    volatile uint8_t lastConnectResponseLength;
    volatile uint8_t lastConnectResponse[8];
    volatile uint8_t lastConnectStatus;
    volatile uint16_t negotiatedRxId;
    volatile uint16_t negotiatedTxId;
    volatile uint16_t lastTxId;
    volatile uint8_t lastTxLength;
    volatile uint8_t lastTxData[8];
    volatile int32_t lastTxStatus;
    volatile uint16_t lastCloseRxId;
    volatile uint8_t lastCloseRxFirstByte;
    volatile uint8_t lastCloseRxState;
    volatile uint8_t lastCloseTxState;
    volatile uint16_t lastCloseTxId;
    volatile int32_t lastCloseTxStatus;
    volatile int32_t lastTpParamsTxStatus;
} diagDebugState_t;

extern volatile diagDebugState_t g_diagDebug;

#endif
