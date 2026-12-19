#include "vwtp.h"

#include "diag_debug.h"
#include "vwtp_cfg.h"
#include <stddef.h>

#define VWTP_CHANNEL_COUNT (sizeof(vwtp_channels) / sizeof(vwtp_channels[0]))

static uint16_t VwTp_DecodeTimeoutTicks(uint8_t encoded);
static void VwTp_ArmTxDelay(VwTp_ChannelType *const chPtr);
static void VwTp_HandleTx(VwTp_ChannelType *const chPtr);
static void VwTp_HandleTxTimeout(VwTp_ChannelType *const chPtr);
static void VwTp_HandleRx(VwTp_ChannelType *chPtr, uint8_t dlc, const uint8_t *dataPtr);
static void VwTp_HandleRxTimeout(VwTp_ChannelType *const chPtr);
static void VwTp_HandleConnect(VwTp_ChannelType *chPtr, const uint8_t *dataPtr);
static void VwTp_HandleCallbacks(VwTp_ChannelType *const chPtr);
static void VwTp_SendTpParams(VwTp_ChannelType *const chPtr, uint8_t response);
static void VwTp_SendClose(VwTp_ChannelType *const chPtr);
static void VwTp_SendAck(VwTp_ChannelType *const chPtr);
static void VwTp_SendBreak(VwTp_ChannelType *const chPtr);

static esp_err_t VwTp_TransmitFrame(uint16_t canId, uint8_t length, const uint8_t *dataPtr)
{
    esp_err_t result = VWTP_SENDMESSAGE(canId, length, dataPtr);

    DIAG_DBG_RECORD_TX(canId, length, dataPtr, result);
    return result;
}

VwTp_ReturnType VwTp_Init(void)
{
    for (uint8_t i = 0U; i < VWTP_CHANNEL_COUNT; i++)
    {
        vwtp_channels[i].txState = VWTP_CONNECT;
        vwtp_channels[i].rxState = VWTP_CONNECT;
        vwtp_channels[i].seqCntTx = 0U;
        vwtp_channels[i].ackSeqCntTx = 0U;
        vwtp_channels[i].seqCntRx = 0x0FU; /* 0 is expected in the first frame */
        vwtp_channels[i].ackSeqCntRx = 0U;
        vwtp_channels[i].rxSize = 0U;
        vwtp_channels[i].txSize = 0U;
        vwtp_channels[i].txOffset = 0U;
        vwtp_channels[i].txTimeout = 0U;
        vwtp_channels[i].txDelayTicks = 0U;
        vwtp_channels[i].peerIpsTicks = 0U;
        vwtp_channels[i].peerBlockSize = vwtp_channels[i].cfg.blockSize;
        vwtp_channels[i].peerAckTimeout = vwtp_channels[i].cfg.ackTimeout;
        vwtp_channels[i].txBlockCnt = 0U;
        vwtp_channels[i].txRetryCnt = 0U;
        vwtp_channels[i].txAckOffset = 0U;
        vwtp_channels[i].rxTimeout = 0U;
        vwtp_channels[i].txFlags.ack = 0U;
        vwtp_channels[i].txFlags.params = 0U;
        vwtp_channels[i].txFlags.brk = 0U;
    }

    return VWTP_OK;
}

VwTp_ReturnType VwTp_Connect(uint8_t ecuId)
{
    uint8_t msg[7];
    VwTp_ChannelType *chPtr = NULL;

    for (uint8_t i = 0U; i < VWTP_CHANNEL_COUNT; i++)
    {
        if (0x200U == vwtp_channels[i].cfg.txId)
        {
            chPtr = &vwtp_channels[i];
            break;
        }
    }

    if ((NULL == chPtr) || (chPtr->txState != VWTP_CONNECT))
    {
        return VWTP_ERR;
    }

    msg[0] = ecuId;
    msg[1] = 0xC0U; /* Channel setup request */
    msg[2] = 0x00U; /* rxId LSB */
    msg[3] = 0x10U; /* rxId MSB (invalid, ECU assigns) */
    msg[4] = 0x00U; /* txId LSB */
    msg[5] = 0x03U; /* txId MSB (valid: tester RX = 0x300) */
    msg[6] = 0x01U; /* Application type = KWP2000 */

    DIAG_DBG_INC(connectRequestCount);
    if (CAN_OK != VwTp_TransmitFrame(chPtr->cfg.txId, sizeof(msg), msg))
    {
        return VWTP_ERR;
    }

    chPtr->cfg.rxId = (uint16_t)(0x200U | ecuId);
    chPtr->rxState = VWTP_CONNECT;
    chPtr->rxSize = 0U;
    chPtr->seqCntRx = 0x0FU;
    return VWTP_OK;
}

void VwTp_Process(void)
{
    for (uint8_t chId = 0U; chId < VWTP_CHANNEL_COUNT; chId++)
    {
        VwTp_ChannelType *chPtr = &vwtp_channels[chId];
        VwTp_HandleTx(chPtr);
        VwTp_HandleCallbacks(chPtr);
    }
}

void VwTp_Tick(void)
{
    for (uint8_t chId = 0U; chId < VWTP_CHANNEL_COUNT; chId++)
    {
        VwTp_ChannelType *chPtr = &vwtp_channels[chId];
        if (chPtr->txDelayTicks > 0U)
        {
            chPtr->txDelayTicks--;
        }
        VwTp_HandleTxTimeout(chPtr);
        VwTp_HandleRxTimeout(chPtr);
    }
}

VwTp_ReturnType VwTp_Send(uint8_t chId, const uint8_t *buffer, uint16_t len)
{
    VwTp_ChannelType *chPtr;

    if ((NULL == buffer) || (0U == len) || (len > VWTP_TXBUFFERSIZE) ||
        (chId >= VWTP_CHANNEL_COUNT))
    {
        return VWTP_ERR;
    }

    chPtr = &vwtp_channels[chId];
    if (chPtr->txState == VWTP_IDLE)
    {
        chPtr->txSize = len;
        chPtr->txOffset = 0U;
        chPtr->txAckOffset = 0U;
        chPtr->txBlockCnt = 0U;
        chPtr->txRetryCnt = 0U;
        for (uint16_t i = 0U; i < len; i++)
        {
            chPtr->txBuffer[i] = buffer[i];
        }
        chPtr->txState = VWTP_WAIT;
        return VWTP_OK;
    }

    if ((chPtr->txState == VWTP_CONNECT) && (chPtr->cfg.mode != VWTP_DIAG))
    {
        chPtr->txFlags.params = VWTP_TPPARAMS_REQUEST;
        chPtr->rxState = VWTP_IDLE;
        return VWTP_PENDING;
    }

    return VWTP_ERR;
}

void VwTp_Receive(uint16_t canId, uint8_t dlc, const uint8_t *dataPtr)
{
    VwTp_ChannelType *chPtr = NULL;

    if ((NULL == dataPtr) || (0U == dlc) || (8U < dlc))
    {
        return;
    }

    for (uint8_t i = 0U; i < VWTP_CHANNEL_COUNT; i++)
    {
        if (canId == vwtp_channels[i].cfg.rxId)
        {
            chPtr = &vwtp_channels[i];
            break;
        }
    }

    if (NULL == chPtr)
    {
        return;
    }

    if (((chPtr->rxState == VWTP_CONNECT) || (chPtr->txState == VWTP_CONNECT)) &&
        (chPtr->cfg.mode == VWTP_DIAG))
    {
        if (6U <= dlc)
        {
            VwTp_HandleConnect(chPtr, dataPtr);
        }
    }
    else
    {
        VwTp_HandleRx(chPtr, dlc, dataPtr);
    }
}

void VwTp_Disconnect(uint8_t chId)
{
    if (chId < VWTP_CHANNEL_COUNT)
    {
        VwTp_ChannelType *chPtr = &vwtp_channels[chId];

        if ((VWTP_CONNECT != chPtr->txState) || (VWTP_CONNECT != chPtr->rxState))
        {
            VwTp_SendClose(chPtr);
        }
    }
}

static uint16_t VwTp_DecodeTimeoutTicks(uint8_t encoded)
{
    const uint16_t value = (uint16_t)(encoded & 0x3FU);
    const uint8_t scale = encoded & 0xC0U;
    uint32_t timeoutMs = 0U;

    if (scale == 0x00U)
    {
        timeoutMs = ((uint32_t)value + 9U) / 10U; /* 0.1 ms unit, round up before tick conversion */
    }
    else if (scale == 0x40U)
    {
        timeoutMs = (uint32_t)value; /* 1 ms unit */
    }
    else if (scale == 0x80U)
    {
        timeoutMs = (uint32_t)value * 10U; /* 10 ms unit */
    }
    else
    {
        timeoutMs = (uint32_t)value * 100U; /* 100 ms unit */
    }

    return (uint16_t)((timeoutMs + (VWTP_TICK_PERIOD_MS - 1U)) / VWTP_TICK_PERIOD_MS);
}

static void VwTp_ArmTxDelay(VwTp_ChannelType *const chPtr)
{
    if (chPtr->peerIpsTicks > 0U)
    {
        /* Add 1 guard tick so the elapsed gap is always >= negotiated T3 */
        chPtr->txDelayTicks = (uint16_t)(chPtr->peerIpsTicks + 1U);
    }
}

static void VwTp_HandleTxTimeout(VwTp_ChannelType *const chPtr)
{
    if (VWTP_ACK == chPtr->txState)
    {
        const uint16_t localAckTicks = VwTp_DecodeTimeoutTicks(chPtr->cfg.ackTimeout);
        const uint16_t peerAckTicks = VwTp_DecodeTimeoutTicks(chPtr->peerAckTimeout);
        const uint16_t ackTicks = (peerAckTicks > localAckTicks) ? peerAckTicks : localAckTicks;

        if (chPtr->txTimeout >= ackTicks)
        {
            chPtr->txBlockCnt = 0U;
            if (chPtr->txSize > 0U)
            {
                chPtr->txOffset = chPtr->txAckOffset;
                chPtr->seqCntTx = chPtr->ackSeqCntTx;
                chPtr->txState = VWTP_WAIT;
            }
            else
            {
                chPtr->txOffset = 0U;
                chPtr->txAckOffset = 0U;
                chPtr->txState = VWTP_IDLE;
            }
            chPtr->txTimeout = 0U;
        }
        else
        {
            chPtr->txTimeout++;
        }
    }
    else
    {
        chPtr->txTimeout = 0U;
    }
}

static void VwTp_HandleRxTimeout(VwTp_ChannelType *const chPtr)
{
    if (VWTP_WAIT == chPtr->rxState)
    {
        if (20U <= chPtr->rxTimeout)
        {
            chPtr->txFlags.brk = 1U;
            chPtr->rxState = VWTP_IDLE;
            chPtr->seqCntRx = chPtr->ackSeqCntRx;
            chPtr->rxTimeout = 0U;
        }
        else
        {
            chPtr->rxTimeout++;
        }
    }
    else
    {
        chPtr->rxTimeout = 0U;
    }
}

static void VwTp_HandleConnect(VwTp_ChannelType *chPtr, const uint8_t *dataPtr)
{
    DIAG_DBG_RECORD_CONNECT(dataPtr);

    if ((0x00U == dataPtr[0]) && (0xD0U == dataPtr[1]) &&
        (0U == (dataPtr[3] & 0xF0U)) && (0U == (dataPtr[5] & 0xF0U)))
    {
        chPtr->cfg.rxId = (uint16_t)(dataPtr[2] | ((uint16_t)dataPtr[3] << 8U));
        chPtr->cfg.txId = (uint16_t)(dataPtr[4] | ((uint16_t)dataPtr[5] << 8U));
        if (((chPtr->cfg.rxId > 0u) && (chPtr->cfg.rxId <= 0x7FFu)) && ((chPtr->cfg.txId > 0u) && (chPtr->cfg.txId <= 0x7FFu)))
        {
            chPtr->rxState = VWTP_IDLE;
            chPtr->txState = VWTP_IDLE;
            chPtr->txDelayTicks = 0U;
            chPtr->peerIpsTicks = 0U;
            chPtr->peerBlockSize = chPtr->cfg.blockSize;
            chPtr->peerAckTimeout = chPtr->cfg.ackTimeout;
            chPtr->txBlockCnt = 0U;
            chPtr->txRetryCnt = 0U;
            chPtr->txAckOffset = 0U;
            chPtr->txFlags.params = VWTP_TPPARAMS_REQUEST;
            CAN_SetDiagnosticDataRxId(chPtr->cfg.rxId);

            DIAG_DBG_SET(lastConnectStatus, 1U);
            DIAG_DBG_SET(negotiatedRxId, chPtr->cfg.rxId);
            DIAG_DBG_SET(negotiatedTxId, chPtr->cfg.txId);
        }
    }
}

static void VwTp_HandleRx(VwTp_ChannelType *chPtr, uint8_t dlc, const uint8_t *dataPtr)
{
    const uint8_t pci = dataPtr[0];
    const uint8_t pciType = pci & 0xF0U;

    if ((0xA3U == pci) || (0xA0U == pci))
    {
        if (chPtr->txState == VWTP_CONNECT)
        {
            chPtr->txState = VWTP_IDLE;
        }
        chPtr->txFlags.params = VWTP_TPPARAMS_RESPONSE;
    }
    else if (0xA1U == pci)
    {
        if (dlc >= 6U)
        {
            if ((dataPtr[1] >= 1U) && (dataPtr[1] <= 15U))
            {
                chPtr->peerBlockSize = dataPtr[1];
            }
            if (dataPtr[2] != 0xFFU)
            {
                chPtr->peerAckTimeout = dataPtr[2];
            }
            if (dataPtr[4] != 0xFFU)
            {
                chPtr->peerIpsTicks = VwTp_DecodeTimeoutTicks(dataPtr[4]);
            }
        }
        if ((VWTP_IDLE == chPtr->txState) || (VWTP_CONNECT == chPtr->txState))
        {
            chPtr->txState = VWTP_FINISHED;
        }
    }
    else if (0x10U == pciType)
    {
        const uint8_t payloadLen = (uint8_t)(dlc - 1U);

        if ((VWTP_WAIT == chPtr->rxState) &&
            ((uint16_t)(sizeof(chPtr->rxBuffer) - chPtr->rxSize) < payloadLen))
        {
            VwTp_SendClose(chPtr);
            return;
        }

        if ((pci & 0x0FU) == ((chPtr->seqCntRx + 1U) & 0x0FU))
        {
            chPtr->seqCntRx = pci & 0x0FU;
            chPtr->rxTimeout = 0U;

            if (VWTP_IDLE == chPtr->rxState)
            {
                chPtr->rxSize = payloadLen;
                for (uint8_t i = 0U; i < payloadLen; i++)
                {
                    chPtr->rxBuffer[i] = dataPtr[i + 1U];
                }
                chPtr->txFlags.ack = VWTP_TXTASK_ACK_READY;
                chPtr->rxState = VWTP_ACK;
            }
            else if (VWTP_WAIT == chPtr->rxState)
            {
                for (uint8_t i = 0U; i < payloadLen; i++)
                {
                    chPtr->rxBuffer[chPtr->rxSize + i] = dataPtr[i + 1U];
                }
                chPtr->rxSize += payloadLen;
                chPtr->txFlags.ack = VWTP_TXTASK_ACK_READY;
                chPtr->rxState = VWTP_ACK;
            }
            else
            {
                VwTp_SendClose(chPtr);
            }
        }
        else if (VWTP_IDLE == chPtr->rxState)
        {
            chPtr->seqCntRx = (uint8_t)((pci - 1U) & 0x0FU);
        }
    }
    else if ((0x20U == pciType) || (0x00U == pciType))
    {
        const uint8_t payloadLen = (uint8_t)(dlc - 1U);

        if ((VWTP_IDLE == chPtr->rxState) || (VWTP_WAIT == chPtr->rxState))
        {
            if ((uint16_t)(sizeof(chPtr->rxBuffer) - chPtr->rxSize) < payloadLen)
            {
                VwTp_SendClose(chPtr);
                return;
            }

            if ((pci & 0x0FU) == ((chPtr->seqCntRx + 1U) & 0x0FU))
            {
                chPtr->seqCntRx = pci & 0x0FU;
                chPtr->rxTimeout = 0U;
                chPtr->rxState = VWTP_WAIT;
                for (uint8_t i = 0U; i < payloadLen; i++)
                {
                    chPtr->rxBuffer[chPtr->rxSize + i] = dataPtr[i + 1U];
                }
                chPtr->rxSize += payloadLen;
                if (0x00U == pciType)
                {
                    chPtr->txFlags.ack = VWTP_TXTASK_ACK_READY;
                }
            }
        }
        else
        {
            VwTp_SendClose(chPtr);
        }
    }
    else if ((0xB0U == pciType) || (0x90U == pciType))
    {
        if (VWTP_ACK == chPtr->txState)
        {
            const uint8_t ackSeq = (uint8_t)(pci & 0x0FU);
            const uint8_t expectedNextSeq = (uint8_t)((chPtr->seqCntTx + 1U) & 0x0FU);
            const uint16_t waitTicks = (uint16_t)((100U + VWTP_TICK_PERIOD_MS - 1U) /
                                                  VWTP_TICK_PERIOD_MS);

            if (ackSeq == expectedNextSeq)
            {
                chPtr->txTimeout = 0U;
                chPtr->txBlockCnt = 0U;
                chPtr->txRetryCnt = 0U;
                chPtr->seqCntTx = ackSeq;
                chPtr->ackSeqCntTx = ackSeq;
                if ((chPtr->txSize >= chPtr->txOffset) && ((chPtr->txSize - chPtr->txOffset) >= 8U))
                {
                    /* More data remains: continue the next block */
                    chPtr->txOffset += 7U;
                    chPtr->txAckOffset = chPtr->txOffset;
                    if (0x90U == pciType)
                    {
                        /* ACK (Not Ready): wait T_WAIT (100 ms) before next frame */
                        chPtr->txDelayTicks = waitTicks;
                    }
                    chPtr->txState = VWTP_WAIT;
                }
                else
                {
                    chPtr->txSize = 0U;
                    chPtr->txOffset = 0U;
                    chPtr->txAckOffset = 0U;
                    chPtr->txState = VWTP_FINISHED;
                }
            }
            else
            {
                const uint8_t framesBack = (uint8_t)((chPtr->seqCntTx - ackSeq) & 0x0FU);

                if (framesBack <= chPtr->txBlockCnt)
                {
                    if (chPtr->txRetryCnt >= VWTP_MAX_TX_RETRIES)
                    {
                        VwTp_SendClose(chPtr);
                    }
                    else
                    {
                        const uint16_t rewindBytes = (uint16_t)framesBack * 7U;

                        chPtr->txRetryCnt++;
                        chPtr->txTimeout = 0U;
                        chPtr->txBlockCnt = 0U;
                        chPtr->seqCntTx = ackSeq;
                        chPtr->ackSeqCntTx = ackSeq;
                        chPtr->txOffset = (rewindBytes <= chPtr->txOffset)
                                              ? (uint16_t)(chPtr->txOffset - rewindBytes)
                                              : 0U;
                        chPtr->txAckOffset = chPtr->txOffset;
                        if (0x90U == pciType)
                        {
                            /* ACK (Not Ready): wait T_WAIT (100 ms) before replay */
                            chPtr->txDelayTicks = waitTicks;
                        }
                        else if (chPtr->peerIpsTicks > 0U)
                        {
                            VwTp_ArmTxDelay(chPtr);
                        }
                        else
                        {
                            chPtr->txDelayTicks = 4U; /* 20 ms fallback backoff */
                        }
                        chPtr->txState = (chPtr->txSize > 0U) ? VWTP_WAIT : VWTP_IDLE;
                    }
                }
            }
        }
    }
    else if (0xA8U == pci)
    {
        if (VWTP_CONNECT != chPtr->txState)
        {
            VwTp_SendClose(chPtr);
        }
    }
    else if (0xA4U == pci)
    {
        if ((VWTP_WAIT == chPtr->txState) || (VWTP_ACK == chPtr->txState))
        {
            chPtr->txTimeout = 0U;
            chPtr->txBlockCnt = 0U;
            if (chPtr->txSize > 0U)
            {
                chPtr->txOffset = chPtr->txAckOffset;
                chPtr->seqCntTx = chPtr->ackSeqCntTx;
                chPtr->txState = VWTP_WAIT;
            }
            else
            {
                chPtr->txOffset = 0U;
                chPtr->txAckOffset = 0U;
                chPtr->txState = VWTP_IDLE;
            }
        }
    }
    else
    {
        VwTp_SendClose(chPtr);
    }
}

static void VwTp_SendAck(VwTp_ChannelType *const chPtr)
{
    const uint8_t ackSeq = (uint8_t)((chPtr->seqCntRx + 1U) & 0x0FU);
    const uint8_t msg[1] = {(uint8_t)(0xB0U | ackSeq)};

    if (CAN_OK == VwTp_TransmitFrame(chPtr->cfg.txId, sizeof(msg), msg))
    {
        VwTp_ArmTxDelay(chPtr);
        chPtr->ackSeqCntRx = chPtr->seqCntRx;
        chPtr->txFlags.ack = 0U;
        if (VWTP_ACK == chPtr->rxState)
        {
            chPtr->rxState = VWTP_FINISHED;
        }
    }
}

static void VwTp_SendClose(VwTp_ChannelType *const chPtr)
{
    const uint8_t tpClose[1] = {0xA8U};
    const uint16_t closeTxId = chPtr->cfg.txId;
    esp_err_t txStatus;

    DIAG_DBG_RECORD_CLOSE(chPtr->rxState, chPtr->txState, closeTxId);

    chPtr->seqCntTx = 0U;
    chPtr->ackSeqCntTx = 0U;
    chPtr->seqCntRx = 0x0FU;
    chPtr->ackSeqCntRx = 0U;
    chPtr->rxSize = 0U;
    chPtr->txSize = 0U;
    chPtr->txOffset = 0U;
    chPtr->txAckOffset = 0U;
    chPtr->txBlockCnt = 0U;
    chPtr->txRetryCnt = 0U;
    chPtr->txTimeout = 0U;
    chPtr->txDelayTicks = 0U;
    chPtr->peerIpsTicks = 0U;
    chPtr->peerBlockSize = chPtr->cfg.blockSize;
    chPtr->peerAckTimeout = chPtr->cfg.ackTimeout;
    chPtr->txFlags.ack = 0U;
    chPtr->txFlags.params = 0U;
    chPtr->txFlags.brk = 0U;

    if (VWTP_DIAG == chPtr->cfg.mode)
    {
        chPtr->rxState = VWTP_CONNECT;
        chPtr->txState = VWTP_CONNECT;
        chPtr->cfg.txId = 0x200U;
        chPtr->cfg.rxId = 0U;
    }
    else
    {
        chPtr->rxState = VWTP_IDLE;
        chPtr->txState = VWTP_CONNECT;
    }

    txStatus = VwTp_TransmitFrame(closeTxId, sizeof(tpClose), tpClose);
    DIAG_DBG_SET(lastCloseTxStatus, (int32_t)txStatus);
    (void)txStatus;

    if (NULL != chPtr->cfg.txConfirmation)
    {
        chPtr->cfg.txConfirmation(VWTP_ERR);
    }
}

static void VwTp_SendTpParams(VwTp_ChannelType *const chPtr, uint8_t response)
{
    if (response < 2U)
    {
        const uint8_t tpParams[6] = {
            (uint8_t)(0xA0U | response),
            chPtr->cfg.blockSize,
            chPtr->cfg.ackTimeout,
            0xFFU,
            chPtr->cfg.ips,
            0xFFU
        };
        esp_err_t txStatus;

        DIAG_DBG_INC(tpParamsAttemptCount);
        txStatus = VwTp_TransmitFrame(chPtr->cfg.txId, sizeof(tpParams), tpParams);
        DIAG_DBG_SET(lastTpParamsTxStatus, (int32_t)txStatus);
        if (CAN_OK == txStatus)
        {
            VwTp_ArmTxDelay(chPtr);
            DIAG_DBG_INC(tpParamsTxSuccessCount);
            chPtr->txFlags.params = 0U;
        }
    }
}

static void VwTp_SendBreak(VwTp_ChannelType *const chPtr)
{
    const uint8_t msg[1] = {0xA4U};

    if (CAN_OK == VwTp_TransmitFrame(chPtr->cfg.txId, sizeof(msg), msg))
    {
        VwTp_ArmTxDelay(chPtr);
        chPtr->txFlags.brk = 0U;
    }
}

static void VwTp_HandleCallbacks(VwTp_ChannelType *const chPtr)
{
    if (chPtr->rxState == VWTP_FINISHED)
    {
        const uint16_t rxLen = chPtr->rxSize;

        chPtr->rxSize = 0U;
        chPtr->rxState = VWTP_IDLE;
        if (NULL != chPtr->cfg.rxIndication)
        {
            chPtr->cfg.rxIndication(chPtr->rxBuffer, rxLen);
        }
    }

    if (chPtr->txState == VWTP_FINISHED)
    {
        chPtr->txState = VWTP_IDLE;
        if (NULL != chPtr->cfg.txConfirmation)
        {
            chPtr->cfg.txConfirmation(VWTP_OK);
        }
    }
}

static void VwTp_HandleTx(VwTp_ChannelType *const chPtr)
{
    uint8_t msg[8];

    if (chPtr->txDelayTicks > 0U)
    {
        return;
    }

    if (VWTP_WAIT == chPtr->txState)
    {
        const uint16_t remaining = (uint16_t)(chPtr->txSize - chPtr->txOffset);

        if (remaining < 8U)
        {
            const uint8_t dlc = (uint8_t)(remaining + 1U);

            if (dlc != 1U)
            {
                msg[0] = (uint8_t)(0x10U | chPtr->seqCntTx);
                for (uint8_t i = 0U; i < remaining; i++)
                {
                    msg[i + 1U] = chPtr->txBuffer[chPtr->txOffset + i];
                }
                if (CAN_OK == VwTp_TransmitFrame(chPtr->cfg.txId, dlc, msg))
                {
                    VwTp_ArmTxDelay(chPtr);
                    chPtr->txState = VWTP_ACK;
                }
            }
            else
            {
                msg[0] = 0xA3U; /* Alive check */
                if (CAN_OK == VwTp_TransmitFrame(chPtr->cfg.txId, dlc, msg))
                {
                    VwTp_ArmTxDelay(chPtr);
                    chPtr->txState = VWTP_FINISHED;
                }
            }
        }
        else
        {
            uint8_t blockSize = chPtr->peerBlockSize;
            uint8_t requestAck = 0U;

            if ((blockSize < 1U) || (blockSize > 15U))
            {
                blockSize = ((chPtr->cfg.blockSize >= 1U) && (chPtr->cfg.blockSize <= 15U))
                                ? chPtr->cfg.blockSize
                                : 0x0FU;
            }
            requestAck = ((uint8_t)(chPtr->txBlockCnt + 1U) >= blockSize) ? 1U : 0U;

            msg[0] = (0U != requestAck) ? (uint8_t)(0x00U | chPtr->seqCntTx)
                                        : (uint8_t)(0x20U | chPtr->seqCntTx);
            for (uint8_t i = 0U; i < 7U; i++)
            {
                msg[i + 1U] = chPtr->txBuffer[chPtr->txOffset + i];
            }
            if (CAN_OK == VwTp_TransmitFrame(chPtr->cfg.txId, 8U, msg))
            {
                VwTp_ArmTxDelay(chPtr);
                if (0U != requestAck)
                {
                    chPtr->txState = VWTP_ACK;
                }
                else
                {
                    chPtr->txOffset += 7U;
                    chPtr->txBlockCnt++;
                    chPtr->seqCntTx = (uint8_t)((chPtr->seqCntTx + 1U) & 0x0FU);
                }
            }
        }
    }
    else if ((VWTP_IDLE == chPtr->txState) && (0U != chPtr->txFlags.ack))
    {
        VwTp_SendAck(chPtr);
    }
    else if ((VWTP_IDLE == chPtr->txState) && (0U != chPtr->txFlags.brk))
    {
        VwTp_SendBreak(chPtr);
    }
    else if (((VWTP_IDLE == chPtr->txState) || (VWTP_CONNECT == chPtr->txState)) &&
             (0U != chPtr->txFlags.params))
    {
        VwTp_SendTpParams(chPtr, (uint8_t)(chPtr->txFlags.params & VWTP_TPPARAMS_MASK));
    }
}
