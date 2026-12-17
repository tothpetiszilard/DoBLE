#include "kwp.h"

#include "kwp_cfg.h"
#include <stddef.h>

#define KWP_SID_SESSION  (0x10U)
#define KWP_SID_RECUID   (0x1AU)
#define KWP_SID_POSRESP  (0x40U)
#define KWP_SID_NEGRESP  (0x7FU)
#define KWP_SID_RCRRP    (0x78U)
#define KWP_HEADER_LEN   (2U)
#define KWP_LENGTH_HIGH_MASK (0x7FU)

typedef enum
{
    KWP_IDLE,
    KWP_INPROGRESS,
    KWP_WAITRESULT,
    KWP_ERROR
} Kwp_StatusType;

typedef enum
{
    KWP_CONNECT = 0,
    KWP_INIT = 1,
    KWP_SESSION = 0x10U,
    KWP_REQUEST = 0x80U,
    KWP_READY = 0x81U,
    KWP_CLOSE = 0xFFU
} Kwp_StageType;

static Kwp_StatusType commandStatus = KWP_IDLE;
static Kwp_StageType diagStage = KWP_CONNECT;
static uint8_t reqBuffer[KWP_HEADER_LEN + KWP_MAX_DATA_LEN];
static uint16_t reqLength = 0U;
static uint8_t respBuffer[KWP_MAX_DATA_LEN];
static uint16_t respLength = 0U;
static uint8_t ecuId = 1U;
static uint8_t connectedEcuId = 0U;
static uint8_t retry = 0U;
static uint8_t active = 0U;
static uint8_t connectionRequested = 0U;
static uint8_t requestQueued = 0U;
static uint8_t requestFailed = 0U;
static uint8_t resultReady = 0U;
static uint8_t identContinuation = 0U;
static uint8_t kwpInitialized = 0U;
static uint8_t connectBackoff = 0U;
static uint16_t kwpTimeout = 0U;

static void Kwp_StartSession(uint8_t sessionId);
static void Kwp_SendRequest(void);

Kwp_ReturnType Kwp_Init(void)
{
    if (kwpInitialized != 0U)
    {
        return KWP_OK;
    }

    commandStatus = KWP_IDLE;
    diagStage = KWP_CONNECT;
    active = 0U;
    connectedEcuId = 0U;
    connectionRequested = 0U;
    requestQueued = 0U;
    requestFailed = 0U;
    resultReady = 0U;
    identContinuation = 0U;
    retry = 0U;
    connectBackoff = 0U;
    kwpTimeout = 0U;
    kwpInitialized = 1U;
    return KWP_OK;
}

Kwp_ReturnType Kwp_DeInit(void)
{
    connectionRequested = 0U;
    requestQueued = 0U;
    requestFailed = 0U;
    resultReady = 0U;
    identContinuation = 0U;
    commandStatus = KWP_IDLE;
    diagStage = KWP_CONNECT;
    active = 0U;
    connectedEcuId = 0U;
    retry = 0U;
    connectBackoff = 0U;
    kwpTimeout = 0U;

    /* VWTP decides from its own channel state whether a close frame is needed */
    Kwp_DisconnectTp();
    return KWP_OK;
}

Kwp_ReturnType Kwp_Request(uint8_t requestedEcuId, const uint8_t *reqPtr, uint16_t reqLen)
{
    Kwp_ReturnType retVal = KWP_PENDING;

    if ((kwpInitialized == 0U) || (NULL == reqPtr) || (0U == reqLen) || (reqLen > KWP_MAX_DATA_LEN))
    {
        return KWP_ERR;
    }

    if (requestQueued == 0U)
    {
        requestQueued = 1U;
        requestFailed = 0U;
        resultReady = 0U;
        identContinuation = 0U;
        respLength = 0U;
        reqBuffer[0] = (uint8_t)(reqLen >> 8U);
        reqBuffer[1] = (uint8_t)reqLen;
        for (uint16_t i = 0U; i < reqLen; i++)
        {
            reqBuffer[KWP_HEADER_LEN + i] = reqPtr[i];
        }
        reqLength = reqLen;
        connectionRequested = 1U;
        retry = 0U;
        connectBackoff = 0U;

        if (active != 0U)
        {
            if (connectedEcuId != requestedEcuId)
            {
                ecuId = requestedEcuId;
                diagStage = KWP_CLOSE;
            }
            else if (diagStage == KWP_READY)
            {
                ecuId = requestedEcuId;
                diagStage = KWP_REQUEST;
            }
            else if (commandStatus == KWP_IDLE)
            {
                ecuId = requestedEcuId;
                diagStage = KWP_CLOSE;
            }
        }
        else
        {
            ecuId = requestedEcuId;
            diagStage = KWP_CONNECT;
        }
    }
    else if ((ecuId != requestedEcuId) || (reqLength != reqLen))
    {
        retVal = KWP_ERR;
    }

    if ((retVal != KWP_ERR) && (active != 0U) &&
        (diagStage == KWP_READY) && (commandStatus == KWP_IDLE))
    {
        diagStage = KWP_REQUEST;
    }

    if ((retVal != KWP_ERR) && (active != 0U) &&
        (diagStage == KWP_REQUEST) && (commandStatus == KWP_IDLE))
    {
        retVal = KWP_OK;
    }

    return retVal;
}

Kwp_ReturnType Kwp_GetResponse(const uint8_t **dataPtr, uint16_t *lenPtr)
{
    Kwp_ReturnType retVal = KWP_PENDING;

    if ((NULL == dataPtr) || (NULL == lenPtr))
    {
        return KWP_ERR;
    }

    if (resultReady != 0U)
    {
        *dataPtr = respBuffer;
        *lenPtr = respLength;
        retVal = (resultReady == 2U) ? KWP_MORE : KWP_OK;
        resultReady = 0U;
        if (retVal == KWP_OK)
        {
            requestQueued = 0U;
        }
    }
    else if (requestFailed != 0U)
    {
        requestFailed = 0U;
        requestQueued = 0U;
        retVal = KWP_ERR;
    }

    return retVal;
}

void Kwp_CancelRequest(void)
{
    (void)Kwp_DeInit();
}

void Kwp_Process(void)
{
    if (commandStatus == KWP_ERROR)
    {
        commandStatus = KWP_IDLE;
        requestFailed = 1U;
        if (diagStage == KWP_REQUEST)
        {
            diagStage = KWP_READY;
        }
        else
        {
            diagStage = KWP_CLOSE;
            connectionRequested = 0U;
        }
    }

    for (uint8_t step = 0U; step < 3U; step++)
    {
        Kwp_StageType prevStage = diagStage;

        if ((commandStatus != KWP_IDLE) ||
            ((diagStage != KWP_CLOSE) && (connectionRequested == 0U)))
        {
            break;
        }

        kwpTimeout = 0U;
        switch (diagStage)
        {
            case KWP_CONNECT:
                if (connectBackoff == 0U)
                {
                    if (KWP_OK == Kwp_ConnectTp(ecuId))
                    {
                        commandStatus = KWP_INPROGRESS;
                    }
                    else
                    {
                        connectBackoff = 1U;
                    }
                }
                break;

            case KWP_INIT:
                Kwp_StartSession(0x89U);
                break;

            case KWP_SESSION:
                diagStage = KWP_READY;
                break;

            case KWP_REQUEST:
                Kwp_SendRequest();
                break;

            case KWP_CLOSE:
                if (active != 0U)
                {
                    Kwp_DisconnectTp();
                }
                active = 0U;
                connectedEcuId = 0U;
                commandStatus = KWP_IDLE;
                diagStage = KWP_CONNECT;
                retry = 0U;
                connectBackoff = 0U;
                break;

            default:
                break;
        }

        if ((commandStatus != KWP_IDLE) || (diagStage == prevStage))
        {
            break;
        }
    }
}

void Kwp_Tick(void)
{
    if ((commandStatus == KWP_IDLE) && (diagStage == KWP_CONNECT) && (connectBackoff != 0U))
    {
        connectBackoff = 0U;
        if (++retry > 10U)
        {
            retry = 0U;
            connectionRequested = 0U;
            requestFailed = 1U;
        }
    }
    else if (commandStatus == KWP_INPROGRESS)
    {
        if (++kwpTimeout >= KWP_TIMEOUT_1SEC)
        {
            kwpTimeout = 0U;
            commandStatus = KWP_IDLE;
            if (diagStage == KWP_CONNECT)
            {
                if (++retry > 10U)
                {
                    retry = 0U;
                    connectionRequested = 0U;
                    requestFailed = 1U;
                }
            }
            else
            {
                diagStage = KWP_CLOSE;
                connectionRequested = 0U;
                requestFailed = 1U;
            }
        }
    }
    else if (commandStatus == KWP_WAITRESULT)
    {
        if (++kwpTimeout >= KWP_TIMEOUT_5SECS)
        {
            kwpTimeout = 0U;
            identContinuation = 0U;
            commandStatus = KWP_IDLE;
            diagStage = KWP_CLOSE;
            connectionRequested = 0U;
            requestFailed = 1U;
        }
    }
}

void Kwp_Receive(uint8_t *dataPtr, uint16_t len)
{
    uint16_t msgLen;
    uint8_t expectedSid;

    if ((NULL == dataPtr) || (len < 3U) || (commandStatus != KWP_WAITRESULT))
    {
        return;
    }

    /* Some ECUs set bit 7 of the high length byte on response-pending frames. */
    msgLen = (uint16_t)(((uint16_t)(dataPtr[0] & KWP_LENGTH_HIGH_MASK) << 8U) | dataPtr[1]);
    if ((msgLen == 0U) || (msgLen > (len - KWP_HEADER_LEN)) || (msgLen > KWP_MAX_DATA_LEN))
    {
        commandStatus = KWP_ERROR;
        return;
    }

    expectedSid = (diagStage == KWP_REQUEST) ? reqBuffer[KWP_HEADER_LEN] : (uint8_t)diagStage;

    if ((dataPtr[2U] == KWP_SID_NEGRESP) && (msgLen >= 3U) &&
        (dataPtr[3U] == expectedSid) && (dataPtr[4U] == KWP_SID_RCRRP))
    {
        /* Response pending: the ECU needs more time, restart the wait */
        kwpTimeout = 0U;
        return;
    }

    if (diagStage == KWP_REQUEST)
    {
        const uint8_t identification = (uint8_t)((reqLength == 2U) &&
            (expectedSid == KWP_SID_RECUID) && (reqBuffer[KWP_HEADER_LEN + 1U] == 0x9BU));

        if ((identification != 0U) && (msgLen == 1U) && (dataPtr[2] == 0x5AU) &&
            ((dataPtr[0] & 0x80U) != 0U))
        {
            kwpTimeout = 0U;
            return;
        }
        if (dataPtr[2] == (uint8_t)(KWP_SID_POSRESP + expectedSid))
        {
            if ((expectedSid == KWP_SID_RECUID) && (reqLength >= 2U) &&
                ((msgLen < 2U) ||
                 ((dataPtr[3] != reqBuffer[KWP_HEADER_LEN + 1U]) &&
                  ((identification == 0U) || (identContinuation == 0U)))))
            {
                return;
            }
        }
        else if (!((dataPtr[2] == KWP_SID_NEGRESP) && (msgLen >= 3U) &&
                   (dataPtr[3] == expectedSid)))
        {
            return;
        }

        if (resultReady != 0U)
        {
            identContinuation = 0U;
            commandStatus = KWP_ERROR;
            return;
        }
        for (uint16_t i = 0U; i < msgLen; i++)
        {
            respBuffer[i] = dataPtr[KWP_HEADER_LEN + i];
        }
        respLength = msgLen;
        if ((identification != 0U) && (dataPtr[2] == 0x5AU) &&
            ((dataPtr[0] & 0x80U) != 0U))
        {
            identContinuation = 1U;
            resultReady = 2U; /* Forward this record while waiting for the next one. */
            kwpTimeout = 0U;
            return;
        }
        identContinuation = 0U;
        resultReady = 1U;
        diagStage = KWP_READY;
        commandStatus = KWP_IDLE;
    }
    else if (dataPtr[2] == (uint8_t)(KWP_SID_POSRESP + expectedSid))
    {
        commandStatus = KWP_IDLE;
        if (diagStage == KWP_SESSION)
        {
            diagStage = KWP_REQUEST;
        }
    }
    else
    {
        commandStatus = KWP_ERROR;
    }
}

void Kwp_TxConfirmation(uint8_t result)
{
    if (KWP_TP_ERR == result)
    {
        commandStatus = KWP_IDLE;
        retry = 0U;
        connectBackoff = 0U;
        active = 0U;
        connectedEcuId = 0U;
        diagStage = KWP_CONNECT;
        return;
    }

    if (commandStatus != KWP_INPROGRESS)
    {
        return;
    }

    if (diagStage == KWP_CONNECT)
    {
        diagStage = KWP_INIT;
        commandStatus = KWP_IDLE;
        active = 1U;
        connectedEcuId = ecuId;
        retry = 0U;
        connectBackoff = 0U;
    }
    else
    {
        commandStatus = KWP_WAITRESULT;
    }
}

static void Kwp_StartSession(uint8_t sessionId)
{
    uint8_t msg[4] = {0x00U, 0x02U, KWP_SID_SESSION, sessionId};

    if (KWP_TP_OK == Kwp_SendTp(msg))
    {
        commandStatus = KWP_INPROGRESS;
        diagStage = KWP_SESSION;
    }
}

static void Kwp_SendRequest(void)
{
    if (KWP_TP_OK == Kwp_SendTpLen(reqBuffer, (uint16_t)(KWP_HEADER_LEN + reqLength)))
    {
        commandStatus = KWP_INPROGRESS;
        diagStage = KWP_REQUEST;
    }
}
