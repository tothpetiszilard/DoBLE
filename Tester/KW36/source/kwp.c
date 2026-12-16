#include "kwp.h"

#include "kwp_cfg.h"
#include <stddef.h>

#define KWP_SID_SESSION  (0x10U)
#define KWP_SID_RID      (0x31U)
#define KWP_SID_RDID     (0x21U)
#define KWP_SID_RECUID   (0x1AU)
#define KWP_SID_POSRESP  (0x40U)
#define KWP_SID_NEGRESP  (0x7FU)
#define KWP_SID_RCRRP    (0x78U)
#define KWP_DID_DATA_LEN (12U)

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
    KWP_ECUID = 0x1AU,
    KWP_ROUTINE = 0x31U,
    KWP_READDID = 0x21U,
    KWP_READY = 0x81U,
    KWP_CLOSE = 0xFFU
} Kwp_StageType;

static Kwp_StatusType commandStatus = KWP_IDLE;
static Kwp_StageType diagStage = KWP_CONNECT;
static uint8_t didBuffer[KWP_DID_DATA_LEN];
static uint8_t dataId = 1U;
static uint8_t ecuId = 1U;
static uint8_t connectedEcuId = 0U;
static uint8_t retry = 0U;
static uint8_t active = 0U;
static uint8_t connectionRequested = 0U;
static uint8_t requestQueued = 0U;
static uint8_t requestFailed = 0U;
static uint8_t resultReady = 0U;
static uint8_t kwpInitialized = 0U;
static uint8_t connectBackoff = 0U;
static uint16_t kwpTimeout = 0U;

static void Kwp_StartSession(uint8_t sessionId);
static void Kwp_ReadEcuId(uint8_t idOption);
static void Kwp_StartRoutine(uint8_t rid, uint16_t rEntOpt);
static void Kwp_ReadData(uint8_t did);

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

Kwp_ReturnType Kwp_RequestData(uint8_t requestedEcuId, uint8_t did)
{
    Kwp_ReturnType retVal = KWP_PENDING;

    if (kwpInitialized == 0U)
    {
        return KWP_ERR;
    }

    if (requestQueued == 0U)
    {
        requestQueued = 1U;
        requestFailed = 0U;
        resultReady = 0U;
        dataId = did;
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
                diagStage = KWP_READDID;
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
    else if ((ecuId != requestedEcuId) || (dataId != did))
    {
        retVal = KWP_ERR;
    }

    if ((retVal != KWP_ERR) && (active != 0U) &&
        (diagStage == KWP_READY) && (commandStatus == KWP_IDLE))
    {
        diagStage = KWP_READDID;
    }

    if ((retVal != KWP_ERR) && (active != 0U) &&
        (diagStage == KWP_READDID) && (commandStatus == KWP_IDLE))
    {
        retVal = KWP_OK;
    }

    return retVal;
}

Kwp_ReturnType Kwp_GetDataFromECU(uint8_t *const dataPtr)
{
    Kwp_ReturnType retVal = KWP_PENDING;

    if (NULL == dataPtr)
    {
        return KWP_ERR;
    }

    if (resultReady != 0U)
    {
        for (uint8_t i = 0U; i < KWP_DID_DATA_LEN; i++)
        {
            dataPtr[i] = didBuffer[i];
        }
        resultReady = 0U;
        requestQueued = 0U;
        retVal = KWP_OK;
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
        if (diagStage == KWP_READDID)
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
                Kwp_ReadEcuId(0x9BU);
                break;

            case KWP_ECUID:
                Kwp_StartRoutine(0xB8U, 0x0000U);
                break;

            case KWP_ROUTINE:
                diagStage = KWP_READY;
                break;

            case KWP_READDID:
                Kwp_ReadData(dataId);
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
            commandStatus = KWP_IDLE;
            diagStage = KWP_CLOSE;
            connectionRequested = 0U;
            requestFailed = 1U;
        }
    }
}

void Kwp_Receive(uint8_t *dataPtr, uint16_t len)
{
    if ((NULL == dataPtr) || (len < 3U) || (commandStatus != KWP_WAITRESULT))
    {
        return;
    }

    if ((uint16_t)dataPtr[1] > (len - 2U))
    {
        commandStatus = KWP_ERROR;
        return;
    }

    if (dataPtr[2] == (uint8_t)(KWP_SID_POSRESP + diagStage))
    {
        if (diagStage == KWP_READDID)
        {
            if ((len < (4U + KWP_DID_DATA_LEN)) || (dataPtr[3U] != dataId))
            {
                commandStatus = KWP_ERROR;
                return;
            }
            for (uint8_t i = 0U; i < KWP_DID_DATA_LEN; i++)
            {
                didBuffer[i] = dataPtr[4U + i];
            }
            resultReady = 1U;
            diagStage = KWP_READY;
        }
        commandStatus = KWP_IDLE;
    }
    else if ((dataPtr[2U] == KWP_SID_NEGRESP) && (len >= 5U))
    {
        if ((dataPtr[3U] == (uint8_t)diagStage) && (dataPtr[4U] == KWP_SID_RCRRP))
        {
            return;
        }
        commandStatus = KWP_ERROR;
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

static void Kwp_ReadEcuId(uint8_t idOption)
{
    uint8_t msg[4] = {0x00U, 0x02U, KWP_SID_RECUID, idOption};

    if (KWP_TP_OK == Kwp_SendTp(msg))
    {
        commandStatus = KWP_INPROGRESS;
        diagStage = KWP_ECUID;
    }
}

static void Kwp_StartRoutine(uint8_t rid, uint16_t rEntOpt)
{
    uint8_t msg[6] = {
        0x00U, 0x04U, KWP_SID_RID, rid,
        (uint8_t)rEntOpt, (uint8_t)(rEntOpt >> 8U)
    };

    if (KWP_TP_OK == Kwp_SendTp(msg))
    {
        commandStatus = KWP_INPROGRESS;
        diagStage = KWP_ROUTINE;
    }
}

static void Kwp_ReadData(uint8_t did)
{
    uint8_t msg[4] = {0x00U, 0x02U, KWP_SID_RDID, did};

    if (KWP_TP_OK == Kwp_SendTp(msg))
    {
        commandStatus = KWP_INPROGRESS;
        diagStage = KWP_READDID;
    }
}
