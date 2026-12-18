#include "isotp.h"

#include <stddef.h>
#include <string.h>

#define ISOTP_PCI_TYPE_MASK     (0xF0U)
#define ISOTP_PCI_SF            (0x00U)
#define ISOTP_PCI_FF            (0x10U)
#define ISOTP_PCI_CF            (0x20U)
#define ISOTP_PCI_FC            (0x30U)

#define ISOTP_FC_CTS            (0x00U)
#define ISOTP_FC_WAIT           (0x01U)
#define ISOTP_FC_OVFLW          (0x02U)

#define UDS_SID_NEGATIVE_RESP   (0x7FU)
#define UDS_NRC_RESP_PENDING    (0x78U)

typedef enum
{
    ISOTP_STATE_IDLE = 0U,
    ISOTP_STATE_TX_START,
    ISOTP_STATE_TX_WAIT_FC,
    ISOTP_STATE_TX_SEND_CF,
    ISOTP_STATE_RX_WAIT_RESP,
    ISOTP_STATE_RX_WAIT_CF,
    ISOTP_STATE_COMPLETE,
    ISOTP_STATE_ERROR,
    ISOTP_STATE_TIMEOUT
} IsoTp_StateType;

static IsoTp_SendFrameFn s_sendFrame = NULL;
static IsoTp_StateType s_state = ISOTP_STATE_IDLE;
static IsoTp_ConfigType s_cfg;

static uint8_t s_txBuf[ISOTP_MAX_TX_LEN];
static uint16_t s_txLen = 0U;
static uint16_t s_txOffset = 0U;
static uint8_t s_txSn = 1U;
static uint8_t s_txBlockSize = 0U;
static uint8_t s_txBlockCount = 0U;
static uint8_t s_txStMinMs = 0U;
static uint32_t s_txStMinRemainMs = 0U;
static uint8_t s_txWftCount = 0U;
static uint8_t s_reqSid = 0U;

static uint8_t s_rxBuf[ISOTP_MAX_RX_LEN];
static uint16_t s_rxTotalLen = 0U;
static uint16_t s_rxOffset = 0U;
static uint8_t s_rxExpectedSn = 1U;
static uint8_t s_rxBlockCount = 0U;

static bool s_fcPending = false;
static uint8_t s_fcPendingStatus = ISOTP_FC_CTS;
static bool s_fcOverflowFatal = false;

static uint32_t s_timerMs = 0U;

static uint8_t IsoTp_TxFlags(void)
{
    uint8_t flags = 0U;

    if (s_cfg.isFd)
    {
        flags |= ISOTP_CAN_FLAG_FD;
        if (s_cfg.brs)
        {
            flags |= ISOTP_CAN_FLAG_BRS;
        }
    }
    if (s_cfg.extId)
    {
        flags |= ISOTP_CAN_FLAG_EXT;
    }
    return flags;
}

uint8_t IsoTp_RoundUpCanLength(uint8_t length, bool isFd)
{
    if (!isFd || (length <= 8U))
    {
        return 8U;
    }
    if (length <= 12U)
    {
        return 12U;
    }
    if (length <= 16U)
    {
        return 16U;
    }
    if (length <= 20U)
    {
        return 20U;
    }
    if (length <= 24U)
    {
        return 24U;
    }
    if (length <= 32U)
    {
        return 32U;
    }
    if (length <= 48U)
    {
        return 48U;
    }
    return 64U;
}

static uint8_t IsoTp_DecodeStMinMs(uint8_t stMin)
{
    if (stMin <= 0x7FU)
    {
        return stMin;
    }
    if ((stMin >= 0xF1U) && (stMin <= 0xF9U))
    {
        /* 100..900 us: round up to 1 ms on a 1 ms tick so STmin is never violated */
        return 1U;
    }
    /* ISO 15765-2: reserved STmin values use maximum separation time (127 ms) */
    return 0x7FU;
}

static IsoTp_TxStatusType IsoTp_SendPaddedFrame(const uint8_t *payload, uint8_t payloadLen)
{
    uint8_t frame[ISOTP_FD_FRAME_SIZE];
    uint8_t wireLen = IsoTp_RoundUpCanLength(payloadLen, s_cfg.isFd);

    if ((s_sendFrame == NULL) || (payloadLen > s_cfg.frameSize) || (wireLen > s_cfg.frameSize))
    {
        return ISOTP_TX_ERR;
    }

    (void)memcpy(frame, payload, payloadLen);
    if (wireLen > payloadLen)
    {
        (void)memset(&frame[payloadLen], ISOTP_PADDING_BYTE, (size_t)(wireLen - payloadLen));
    }

    return s_sendFrame(s_cfg.txCanId, wireLen, frame, IsoTp_TxFlags());
}

static IsoTp_TxStatusType IsoTp_SendFlowControl(uint8_t flowStatus)
{
    uint8_t fc[3];

    fc[0] = (uint8_t)(ISOTP_PCI_FC | (flowStatus & 0x0FU));
    fc[1] = ISOTP_RX_BLOCK_SIZE;
    fc[2] = ISOTP_RX_STMIN;

    return IsoTp_SendPaddedFrame(fc, sizeof(fc));
}

static void IsoTp_HandleCompleteRxMessage(void)
{
    /* UDS NRC 0x78 (Response Pending): extend timeout to P2* and keep listening */
    if ((s_rxTotalLen == 3U) &&
        (s_rxBuf[0] == UDS_SID_NEGATIVE_RESP) &&
        (s_rxBuf[1] == s_reqSid) &&
        (s_rxBuf[2] == UDS_NRC_RESP_PENDING))
    {
        s_rxTotalLen = 0U;
        s_rxOffset = 0U;
        s_rxExpectedSn = 1U;
        s_rxBlockCount = 0U;
        s_timerMs = ISOTP_UDS_P2_STAR_TIMEOUT_MS;
        s_state = ISOTP_STATE_RX_WAIT_RESP;
        return;
    }

    s_timerMs = 0U;
    s_state = ISOTP_STATE_COMPLETE;
}

static void IsoTp_TrySendStart(void)
{
    uint8_t frame[ISOTP_FD_FRAME_SIZE];
    IsoTp_TxStatusType status;

    if (!s_cfg.isFd)
    {
        /* Classic CAN 2.0: 8-byte padded frames */
        if (s_txLen <= 7U)
        {
            frame[0] = (uint8_t)(ISOTP_PCI_SF | (uint8_t)s_txLen);
            (void)memcpy(&frame[1], s_txBuf, s_txLen);
            status = IsoTp_SendPaddedFrame(frame, (uint8_t)(1U + s_txLen));
            if (status == ISOTP_TX_OK)
            {
                s_txOffset = s_txLen;
                s_timerMs = ISOTP_UDS_P2_TIMEOUT_MS;
                s_state = ISOTP_STATE_RX_WAIT_RESP;
            }
            else if (status == ISOTP_TX_ERR)
            {
                s_state = ISOTP_STATE_ERROR;
            }
            return;
        }
    }
    else
    {
        /* CAN FD: SF_DL <= 7 uses 1-byte PCI (padded to 8B); SF_DL 8..62 uses 2-byte PCI */
        if (s_txLen <= 7U)
        {
            frame[0] = (uint8_t)(ISOTP_PCI_SF | (uint8_t)s_txLen);
            (void)memcpy(&frame[1], s_txBuf, s_txLen);
            status = IsoTp_SendPaddedFrame(frame, (uint8_t)(1U + s_txLen));
            if (status == ISOTP_TX_OK)
            {
                s_txOffset = s_txLen;
                s_timerMs = ISOTP_UDS_P2_TIMEOUT_MS;
                s_state = ISOTP_STATE_RX_WAIT_RESP;
            }
            else if (status == ISOTP_TX_ERR)
            {
                s_state = ISOTP_STATE_ERROR;
            }
            return;
        }
        if (s_txLen <= (uint16_t)(s_cfg.frameSize - 2U))
        {
            frame[0] = ISOTP_PCI_SF;
            frame[1] = (uint8_t)s_txLen;
            (void)memcpy(&frame[2], s_txBuf, s_txLen);
            status = IsoTp_SendPaddedFrame(frame, (uint8_t)(2U + s_txLen));
            if (status == ISOTP_TX_OK)
            {
                s_txOffset = s_txLen;
                s_timerMs = ISOTP_UDS_P2_TIMEOUT_MS;
                s_state = ISOTP_STATE_RX_WAIT_RESP;
            }
            else if (status == ISOTP_TX_ERR)
            {
                s_state = ISOTP_STATE_ERROR;
            }
            return;
        }
    }

    /* Multi-frame First Frame (12-bit length; ISOTP_MAX_TX_LEN <= 4095) */
    {
        const uint8_t chunkLen = (uint8_t)(s_cfg.frameSize - 2U);

        frame[0] = (uint8_t)(ISOTP_PCI_FF | ((s_txLen >> 8U) & 0x0FU));
        frame[1] = (uint8_t)(s_txLen & 0xFFU);
        (void)memcpy(&frame[2], s_txBuf, chunkLen);

        status = IsoTp_SendPaddedFrame(frame, s_cfg.frameSize);
        if (status == ISOTP_TX_OK)
        {
            s_txOffset = chunkLen;
            s_txSn = 1U;
            s_txWftCount = 0U;
            s_timerMs = ISOTP_TIMEOUT_N_BS_MS;
            s_state = ISOTP_STATE_TX_WAIT_FC;
        }
        else if (status == ISOTP_TX_ERR)
        {
            s_state = ISOTP_STATE_ERROR;
        }
    }
}

static void IsoTp_TrySendCf(void)
{
    while ((s_state == ISOTP_STATE_TX_SEND_CF) && (s_txStMinRemainMs == 0U))
    {
        uint8_t frame[ISOTP_FD_FRAME_SIZE];
        const uint16_t remaining = (uint16_t)(s_txLen - s_txOffset);
        const uint8_t maxPayload = (uint8_t)(s_cfg.frameSize - 1U);
        const uint8_t chunkLen = (remaining < maxPayload) ? (uint8_t)remaining : maxPayload;
        IsoTp_TxStatusType status;

        frame[0] = (uint8_t)(ISOTP_PCI_CF | (s_txSn & 0x0FU));
        (void)memcpy(&frame[1], &s_txBuf[s_txOffset], chunkLen);

        status = IsoTp_SendPaddedFrame(frame, (uint8_t)(1U + chunkLen));
        if (status == ISOTP_TX_BUSY)
        {
            return;
        }
        if (status != ISOTP_TX_OK)
        {
            s_state = ISOTP_STATE_ERROR;
            return;
        }

        s_txOffset = (uint16_t)(s_txOffset + chunkLen);
        s_txSn = (uint8_t)((s_txSn + 1U) & 0x0FU);
        s_txBlockCount++;

        if (s_txOffset >= s_txLen)
        {
            s_timerMs = ISOTP_UDS_P2_TIMEOUT_MS;
            s_state = ISOTP_STATE_RX_WAIT_RESP;
            return;
        }

        if ((s_txBlockSize != 0U) && (s_txBlockCount >= s_txBlockSize))
        {
            s_txBlockCount = 0U;
            s_txWftCount = 0U;
            s_timerMs = ISOTP_TIMEOUT_N_BS_MS;
            s_state = ISOTP_STATE_TX_WAIT_FC;
            return;
        }

        if (s_txStMinMs > 0U)
        {
            s_txStMinRemainMs = s_txStMinMs;
            return;
        }
    }
}

void IsoTp_Init(IsoTp_SendFrameFn sendFn)
{
    s_sendFrame = sendFn;
    IsoTp_Reset();
}

void IsoTp_Reset(void)
{
    s_state = ISOTP_STATE_IDLE;
    s_txLen = 0U;
    s_txOffset = 0U;
    s_txSn = 1U;
    s_txBlockSize = 0U;
    s_txBlockCount = 0U;
    s_txStMinMs = 0U;
    s_txStMinRemainMs = 0U;
    s_txWftCount = 0U;
    s_reqSid = 0U;
    s_rxTotalLen = 0U;
    s_rxOffset = 0U;
    s_rxExpectedSn = 1U;
    s_rxBlockCount = 0U;
    s_fcPending = false;
    s_fcPendingStatus = ISOTP_FC_CTS;
    s_fcOverflowFatal = false;
    s_timerMs = 0U;
}

bool IsoTp_StartUdsRequest(const IsoTp_ConfigType *cfg,
                           const uint8_t *reqData,
                           uint16_t reqLen)
{
    if ((s_sendFrame == NULL) || (cfg == NULL) || (reqData == NULL) ||
        (reqLen == 0U) || (reqLen > ISOTP_MAX_TX_LEN))
    {
        return false;
    }

    if ((cfg->frameSize != ISOTP_CLASSIC_FRAME_SIZE) &&
        (cfg->frameSize != ISOTP_FD_FRAME_SIZE))
    {
        return false;
    }

    if (!cfg->isFd && ((cfg->frameSize != ISOTP_CLASSIC_FRAME_SIZE) || cfg->brs))
    {
        return false;
    }

    if (cfg->extId)
    {
        if ((cfg->txCanId > 0x1FFFFFFFUL) || (cfg->rxCanId > 0x1FFFFFFFUL))
        {
            return false;
        }
    }
    else
    {
        if ((cfg->txCanId > 0x7FFUL) || (cfg->rxCanId > 0x7FFUL))
        {
            return false;
        }
    }

    IsoTp_Reset();
    s_cfg = *cfg;
    (void)memcpy(s_txBuf, reqData, reqLen);
    s_txLen = reqLen;
    s_reqSid = reqData[0];
    s_state = ISOTP_STATE_TX_START;
    return true;
}

void IsoTp_Receive(uint32_t canId, uint8_t length, const uint8_t *data, uint8_t flags)
{
    uint8_t pciType;

    if ((data == NULL) || (length == 0U))
    {
        return;
    }

    if (canId != s_cfg.rxCanId)
    {
        return;
    }

    if (((flags & ISOTP_CAN_FLAG_EXT) != 0U) != s_cfg.extId)
    {
        return;
    }

    pciType = (uint8_t)(data[0] & ISOTP_PCI_TYPE_MASK);

    if (s_state == ISOTP_STATE_TX_WAIT_FC)
    {
        if (pciType != ISOTP_PCI_FC)
        {
            return;
        }
        if (length < 3U)
        {
            s_state = ISOTP_STATE_ERROR;
            return;
        }

        switch (data[0] & 0x0FU)
        {
            case ISOTP_FC_CTS:
                s_txBlockSize = data[1];
                s_txBlockCount = 0U;
                s_txStMinMs = IsoTp_DecodeStMinMs(data[2]);
                s_txStMinRemainMs = 0U;
                s_txWftCount = 0U;
                s_timerMs = 0U;
                s_state = ISOTP_STATE_TX_SEND_CF;
                break;

            case ISOTP_FC_WAIT:
                if (++s_txWftCount > ISOTP_MAX_WFT)
                {
                    s_state = ISOTP_STATE_ERROR;
                }
                else
                {
                    s_timerMs = ISOTP_TIMEOUT_N_BS_MS;
                }
                break;

            case ISOTP_FC_OVFLW:
            default:
                s_state = ISOTP_STATE_ERROR;
                break;
        }
        return;
    }

    if (s_state == ISOTP_STATE_RX_WAIT_RESP)
    {
        if (pciType == ISOTP_PCI_SF)
        {
            uint8_t sfLen = (uint8_t)(data[0] & 0x0FU);
            uint8_t dataOffset = 1U;

            if (sfLen == 0U)
            {
                /* ISO 15765-2:2016 CAN FD 2-byte SF_PCI escape */
                if ((length <= 8U) || (length < 3U))
                {
                    return;
                }
                sfLen = data[1];
                dataOffset = 2U;
                if ((sfLen < 7U) || ((uint16_t)(dataOffset + sfLen) > length))
                {
                    return;
                }
            }
            else
            {
                if ((uint16_t)(dataOffset + sfLen) > length)
                {
                    return;
                }
            }

            (void)memcpy(s_rxBuf, &data[dataOffset], sfLen);
            s_rxTotalLen = sfLen;
            s_rxOffset = sfLen;
            IsoTp_HandleCompleteRxMessage();
        }
        else if (pciType == ISOTP_PCI_FF)
        {
            uint32_t ffLen;
            uint8_t dataOffset;
            uint8_t firstChunk;

            if (length < 3U)
            {
                return;
            }

            ffLen = ((uint32_t)(data[0] & 0x0FU) << 8U) | (uint32_t)data[1];
            if (ffLen == 0U)
            {
                /* ISO 15765-2:2016 32-bit FF_DL escape */
                if (length < 7U)
                {
                    return;
                }
                ffLen = ((uint32_t)data[2] << 24U) |
                        ((uint32_t)data[3] << 16U) |
                        ((uint32_t)data[4] << 8U) |
                        (uint32_t)data[5];
                dataOffset = 6U;
            }
            else
            {
                dataOffset = 2U;
            }

            if (ffLen > ISOTP_MAX_RX_LEN)
            {
                s_fcPending = true;
                s_fcPendingStatus = ISOTP_FC_OVFLW;
                s_fcOverflowFatal = true;
                return;
            }

            if (length <= dataOffset)
            {
                return;
            }

            firstChunk = (uint8_t)(length - dataOffset);
            if (firstChunk >= ffLen)
            {
                /* Malformed FF that claims to fit in a single frame */
                return;
            }

            (void)memcpy(s_rxBuf, &data[dataOffset], firstChunk);
            s_rxTotalLen = (uint16_t)ffLen;
            s_rxOffset = firstChunk;
            s_rxExpectedSn = 1U;
            s_rxBlockCount = 0U;
            s_fcPending = true;
            s_fcPendingStatus = ISOTP_FC_CTS;
            s_fcOverflowFatal = false;
            s_timerMs = ISOTP_TIMEOUT_N_CR_MS;
            s_state = ISOTP_STATE_RX_WAIT_CF;
        }
        return;
    }

    if (s_state == ISOTP_STATE_RX_WAIT_CF)
    {
        if (pciType != ISOTP_PCI_CF)
        {
            return;
        }

        if ((data[0] & 0x0FU) != s_rxExpectedSn)
        {
            s_state = ISOTP_STATE_ERROR;
            return;
        }

        {
            const uint16_t remaining = (uint16_t)(s_rxTotalLen - s_rxOffset);
            const uint8_t available = (uint8_t)(length - 1U);
            const uint16_t copyLen = (available < remaining) ? (uint16_t)available : remaining;

            (void)memcpy(&s_rxBuf[s_rxOffset], &data[1], copyLen);
            s_rxOffset = (uint16_t)(s_rxOffset + copyLen);
            s_rxExpectedSn = (uint8_t)((s_rxExpectedSn + 1U) & 0x0FU);
            s_rxBlockCount++;
        }

        if (s_rxOffset >= s_rxTotalLen)
        {
            IsoTp_HandleCompleteRxMessage();
        }
        else
        {
            s_timerMs = ISOTP_TIMEOUT_N_CR_MS;
#if (ISOTP_RX_BLOCK_SIZE != 0U)
            if (s_rxBlockCount >= ISOTP_RX_BLOCK_SIZE)
            {
                s_rxBlockCount = 0U;
                s_fcPending = true;
                s_fcPendingStatus = ISOTP_FC_CTS;
                s_fcOverflowFatal = false;
            }
#endif
        }
    }
}

void IsoTp_Tick(uint32_t elapsedMs)
{
    if (elapsedMs == 0U)
    {
        return;
    }

    if ((s_state == ISOTP_STATE_TX_SEND_CF) && (s_txStMinRemainMs > 0U))
    {
        if (elapsedMs >= s_txStMinRemainMs)
        {
            s_txStMinRemainMs = 0U;
        }
        else
        {
            s_txStMinRemainMs -= elapsedMs;
        }
    }

    if (((s_state == ISOTP_STATE_TX_WAIT_FC) ||
         (s_state == ISOTP_STATE_RX_WAIT_RESP) ||
         (s_state == ISOTP_STATE_RX_WAIT_CF)) &&
        (s_timerMs > 0U))
    {
        if (elapsedMs >= s_timerMs)
        {
            s_timerMs = 0U;
            s_state = ISOTP_STATE_TIMEOUT;
        }
        else
        {
            s_timerMs -= elapsedMs;
        }
    }
}

void IsoTp_Process(void)
{
    if (s_fcPending)
    {
        IsoTp_TxStatusType status = IsoTp_SendFlowControl(s_fcPendingStatus);

        if (status == ISOTP_TX_OK)
        {
            s_fcPending = false;
            if (s_fcOverflowFatal)
            {
                s_fcOverflowFatal = false;
                s_state = ISOTP_STATE_ERROR;
                return;
            }
        }
        else if (status == ISOTP_TX_ERR)
        {
            s_fcPending = false;
            s_state = ISOTP_STATE_ERROR;
            return;
        }
        else
        {
            /* Busy: retry on next Process call */
            return;
        }
    }

    if (s_state == ISOTP_STATE_TX_START)
    {
        IsoTp_TrySendStart();
    }
    else if (s_state == ISOTP_STATE_TX_SEND_CF)
    {
        IsoTp_TrySendCf();
    }
}

IsoTp_ResultType IsoTp_GetResult(const uint8_t **respData, uint16_t *respLen)
{
    if (respData != NULL)
    {
        *respData = NULL;
    }
    if (respLen != NULL)
    {
        *respLen = 0U;
    }

    switch (s_state)
    {
        case ISOTP_STATE_IDLE:
            return ISOTP_RESULT_IDLE;

        case ISOTP_STATE_COMPLETE:
            if (respData != NULL)
            {
                *respData = s_rxBuf;
            }
            if (respLen != NULL)
            {
                *respLen = s_rxTotalLen;
            }
            return ISOTP_RESULT_OK;

        case ISOTP_STATE_ERROR:
            return ISOTP_RESULT_ERR;

        case ISOTP_STATE_TIMEOUT:
            return ISOTP_RESULT_TIMEOUT;

        default:
            return ISOTP_RESULT_PENDING;
    }
}

uint32_t IsoTp_GetNextWaitMs(void)
{
    if (s_fcPending || (s_state == ISOTP_STATE_TX_START))
    {
        return 1U;
    }
    if (s_state == ISOTP_STATE_TX_SEND_CF)
    {
        return (s_txStMinRemainMs > 0U) ? s_txStMinRemainMs : 1U;
    }
    if ((s_state == ISOTP_STATE_TX_WAIT_FC) ||
        (s_state == ISOTP_STATE_RX_WAIT_RESP) ||
        (s_state == ISOTP_STATE_RX_WAIT_CF))
    {
        return (s_timerMs < 5U) ? ((s_timerMs > 0U) ? s_timerMs : 1U) : 5U;
    }
    return 5U;
}
