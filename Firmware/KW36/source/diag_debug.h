#ifndef DIAG_DEBUG_H_
#define DIAG_DEBUG_H_

#include <stdint.h>

#ifndef DIAG_DEBUG_ENABLE
#define DIAG_DEBUG_ENABLE (0)
#endif

#ifndef CAN_DEBUG_STATS_ENABLE
#define CAN_DEBUG_STATS_ENABLE (DIAG_DEBUG_ENABLE)
#endif

#ifndef DIAG_DEBUG_TRACE_FRAMES
#define DIAG_DEBUG_TRACE_FRAMES (DIAG_DEBUG_ENABLE)
#endif

#if (DIAG_DEBUG_ENABLE != 0)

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
#if (DIAG_DEBUG_TRACE_FRAMES != 0)
    volatile uint8_t lastRxData[8];
#endif
    volatile uint8_t lastRequestEcuId;
    volatile uint8_t lastRequestDid;
    volatile uint16_t lastConnectResponseId;
    volatile uint8_t lastConnectResponseLength;
#if (DIAG_DEBUG_TRACE_FRAMES != 0)
    volatile uint8_t lastConnectResponse[8];
#endif
    volatile uint8_t lastConnectStatus;
    volatile uint16_t negotiatedRxId;
    volatile uint16_t negotiatedTxId;
    volatile uint16_t lastTxId;
    volatile uint8_t lastTxLength;
#if (DIAG_DEBUG_TRACE_FRAMES != 0)
    volatile uint8_t lastTxData[8];
#endif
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

#define DIAG_DBG_INC(field)          do { g_diagDebug.field++; } while (0)
#define DIAG_DBG_SET(field, val)     do { g_diagDebug.field = (val); } while (0)

#if (DIAG_DEBUG_TRACE_FRAMES != 0)
#define DIAG_DBG_COPY_BYTES(dst, src, len)                                          \
    do                                                                              \
    {                                                                               \
        uint8_t dbgLen_ = (uint8_t)(len);                                           \
        if (dbgLen_ > (uint8_t)sizeof(dst))                                         \
        {                                                                           \
            dbgLen_ = (uint8_t)sizeof(dst);                                         \
        }                                                                           \
        for (uint8_t dbgIdx_ = 0U; dbgIdx_ < (uint8_t)sizeof(dst); dbgIdx_++)       \
        {                                                                           \
            (dst)[dbgIdx_] = (dbgIdx_ < dbgLen_) ? (src)[dbgIdx_] : 0U;             \
        }                                                                           \
    } while (0)
#define DIAG_DBG_CLEAR_TRACES()                                                     \
    do                                                                              \
    {                                                                               \
        for (uint8_t dbgIdx_ = 0U; dbgIdx_ < 8U; dbgIdx_++)                         \
        {                                                                           \
            g_diagDebug.lastRxData[dbgIdx_] = 0U;                                   \
            g_diagDebug.lastConnectResponse[dbgIdx_] = 0U;                          \
            g_diagDebug.lastTxData[dbgIdx_] = 0U;                                   \
        }                                                                           \
    } while (0)
#define DIAG_DBG_LAST_RX_FIRST_BYTE() (g_diagDebug.lastRxData[0])
#else
#define DIAG_DBG_COPY_BYTES(dst, src, len) ((void)0)
#define DIAG_DBG_CLEAR_TRACES()            ((void)0)
#define DIAG_DBG_LAST_RX_FIRST_BYTE()      (0U)
#endif

#define DIAG_DBG_RESET_REQUEST(ecuId, did)          \
    do                                              \
    {                                               \
        g_diagDebug.requestCount++;                 \
        g_diagDebug.rxFrameCount = 0U;              \
        g_diagDebug.canErrorCount = 0U;             \
        g_diagDebug.connectRequestCount = 0U;       \
        g_diagDebug.connectResponseCount = 0U;      \
        g_diagDebug.tpParamsAttemptCount = 0U;      \
        g_diagDebug.tpParamsTxSuccessCount = 0U;    \
        g_diagDebug.closeCount = 0U;                \
        g_diagDebug.lastCloseAtRxCount = 0U;        \
        g_diagDebug.lastRequestEcuId = (ecuId);     \
        g_diagDebug.lastRequestDid = (did);         \
        g_diagDebug.lastRxId = 0U;                  \
        g_diagDebug.lastRxLength = 0U;              \
        g_diagDebug.lastConnectResponseId = 0U;     \
        g_diagDebug.lastConnectResponseLength = 0U; \
        g_diagDebug.lastConnectStatus = 0U;         \
        g_diagDebug.negotiatedRxId = 0U;            \
        g_diagDebug.negotiatedTxId = 0U;            \
        g_diagDebug.lastTxId = 0U;                  \
        g_diagDebug.lastTxLength = 0U;              \
        g_diagDebug.lastTxStatus = 0;               \
        g_diagDebug.lastCloseRxId = 0U;             \
        g_diagDebug.lastCloseRxFirstByte = 0U;      \
        g_diagDebug.lastCloseRxState = 0U;          \
        g_diagDebug.lastCloseTxState = 0U;          \
        g_diagDebug.lastCloseTxId = 0U;             \
        g_diagDebug.lastCloseTxStatus = 0;          \
        g_diagDebug.lastTpParamsTxStatus = 0;       \
        DIAG_DBG_CLEAR_TRACES();                    \
    } while (0)

#define DIAG_DBG_RECORD_RX(id, len, dataPtr)                                        \
    do                                                                              \
    {                                                                               \
        g_diagDebug.rxFrameCount++;                                                 \
        g_diagDebug.lastRxId = (uint16_t)(id);                                      \
        g_diagDebug.lastRxLength = (uint8_t)(len);                                  \
        DIAG_DBG_COPY_BYTES(g_diagDebug.lastRxData, (dataPtr), (len));              \
    } while (0)

#define DIAG_DBG_RECORD_TX(id, len, dataPtr, status)                                \
    do                                                                              \
    {                                                                               \
        g_diagDebug.lastTxId = (uint16_t)(id);                                      \
        g_diagDebug.lastTxLength = (uint8_t)(len);                                  \
        DIAG_DBG_COPY_BYTES(g_diagDebug.lastTxData, (dataPtr), (len));              \
        g_diagDebug.lastTxStatus = (int32_t)(status);                               \
    } while (0)

#define DIAG_DBG_RECORD_CONNECT(dataPtr)                                            \
    do                                                                              \
    {                                                                               \
        g_diagDebug.connectResponseCount++;                                         \
        g_diagDebug.lastConnectResponseId = g_diagDebug.lastRxId;                   \
        g_diagDebug.lastConnectResponseLength = g_diagDebug.lastRxLength;           \
        DIAG_DBG_COPY_BYTES(g_diagDebug.lastConnectResponse, (dataPtr),             \
                            g_diagDebug.lastRxLength);                              \
        g_diagDebug.lastConnectStatus = 2U;                                         \
    } while (0)

#define DIAG_DBG_RECORD_CLOSE(rxSt, txSt, txIdVal)                                  \
    do                                                                              \
    {                                                                               \
        g_diagDebug.closeCount++;                                                   \
        g_diagDebug.lastCloseAtRxCount = g_diagDebug.rxFrameCount;                  \
        g_diagDebug.lastCloseRxId = g_diagDebug.lastRxId;                           \
        g_diagDebug.lastCloseRxFirstByte = DIAG_DBG_LAST_RX_FIRST_BYTE();           \
        g_diagDebug.lastCloseRxState = (uint8_t)(rxSt);                             \
        g_diagDebug.lastCloseTxState = (uint8_t)(txSt);                             \
        g_diagDebug.lastCloseTxId = (uint16_t)(txIdVal);                            \
    } while (0)

#else /* DIAG_DEBUG_ENABLE == 0 */

#define DIAG_DBG_INC(field)                            ((void)0)
#define DIAG_DBG_SET(field, val)                       ((void)0)
#define DIAG_DBG_RESET_REQUEST(ecuId, did)             ((void)0)
#define DIAG_DBG_RECORD_RX(id, len, dataPtr)           ((void)0)
#define DIAG_DBG_RECORD_TX(id, len, dataPtr, status)   ((void)0)
#define DIAG_DBG_RECORD_CONNECT(dataPtr)               ((void)0)
#define DIAG_DBG_RECORD_CLOSE(rxSt, txSt, txIdVal)     ((void)0)

#endif /* DIAG_DEBUG_ENABLE */

#if (CAN_DEBUG_STATS_ENABLE != 0)

typedef struct
{
    volatile uint32_t rxIsrCount;
    volatile uint32_t rxFrameCount;
    volatile uint32_t rxFifoOverflowCount;
    volatile uint32_t rxRingOverflowCount;
    volatile uint32_t txDirectCount;
    volatile uint32_t txQueuedCount;
    volatile uint32_t txIsrCount;
    volatile uint32_t txBusyDropCount;
    volatile uint32_t txFlushTimeoutCount;
    volatile uint16_t lastRxId;
    volatile uint16_t lastTxId;
    volatile uint8_t rxRingHighWater;
    volatile uint8_t txRingHighWater;
} canDebugStats_t;

extern volatile canDebugStats_t g_canDebug;

#define CAN_DBG_RESET()                                     \
    do                                                      \
    {                                                       \
        g_canDebug.rxIsrCount = 0U;                         \
        g_canDebug.rxFrameCount = 0U;                       \
        g_canDebug.rxFifoOverflowCount = 0U;                \
        g_canDebug.rxRingOverflowCount = 0U;                \
        g_canDebug.txDirectCount = 0U;                      \
        g_canDebug.txQueuedCount = 0U;                      \
        g_canDebug.txIsrCount = 0U;                         \
        g_canDebug.txBusyDropCount = 0U;                    \
        g_canDebug.txFlushTimeoutCount = 0U;                \
        g_canDebug.lastRxId = 0U;                           \
        g_canDebug.lastTxId = 0U;                           \
        g_canDebug.rxRingHighWater = 0U;                    \
        g_canDebug.txRingHighWater = 0U;                    \
    } while (0)

#define CAN_DBG_INC(field)          do { g_canDebug.field++; } while (0)
#define CAN_DBG_SET(field, val)     do { g_canDebug.field = (val); } while (0)
#define CAN_DBG_HIGH_WATER(field, val)                      \
    do                                                      \
    {                                                       \
        uint8_t hwVal_ = (uint8_t)(val);                    \
        if (hwVal_ > g_canDebug.field)                      \
        {                                                   \
            g_canDebug.field = hwVal_;                      \
        }                                                   \
    } while (0)

#else /* CAN_DEBUG_STATS_ENABLE == 0 */

#define CAN_DBG_RESET()                ((void)0)
#define CAN_DBG_INC(field)             ((void)0)
#define CAN_DBG_SET(field, val)        ((void)0)
#define CAN_DBG_HIGH_WATER(field, val) ((void)0)

#endif /* CAN_DEBUG_STATS_ENABLE */

#endif /* DIAG_DEBUG_H_ */
