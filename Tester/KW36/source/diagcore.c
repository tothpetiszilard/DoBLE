#include "diagcore.h"

#include "can_boot_frame.h"
#include "diag_debug.h"
#include "kwp.h"
#include "vwtp.h"
#include "fsl_os_abstraction.h"
#include "fsl_os_abstraction_free_rtos.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define DIAG_REQUEST_TIMEOUT  (600U)

typedef enum
{
    DIAG_IDLE,
    DIAG_REQUEST,
    DIAG_READ
} Diag_State;

static TaskHandle_t diagTaskHandle = NULL;
static volatile Diag_State state = DIAG_IDLE;
static uint8_t actualEcuId = 0U;
static uint8_t actualDid = 0U;
static uint16_t requestTicks = 0U;
static Diag_CallbackType *callback = NULL;

volatile diagDebugState_t g_diagDebug;

static void Diag_ProcessRequest(void);
static void Diag_Complete(uint8_t status, const uint8_t *dataPtr, uint8_t dataLength);

Diag_ReturnType Diag_ReqDid(uint8_t ecuId, uint8_t did)
{
    bool startTask = (diagTaskHandle == NULL);

    if (state != DIAG_IDLE)
    {
        return DIAG_BUSY;
    }

    if (startTask)
    {
        if ((VwTp_Init() != VWTP_OK) || (Kwp_Init() != KWP_OK))
        {
            return DIAG_ERR;
        }
    }

    if (CAN_ConfigureForDiagnostics() != kStatus_Success)
    {
        return DIAG_CAN_ERROR;
    }

    g_diagDebug.requestCount++;
    g_diagDebug.rxFrameCount = 0U;
    g_diagDebug.canErrorCount = 0U;
    g_diagDebug.connectRequestCount = 0U;
    g_diagDebug.connectResponseCount = 0U;
    g_diagDebug.tpParamsAttemptCount = 0U;
    g_diagDebug.tpParamsTxSuccessCount = 0U;
    g_diagDebug.closeCount = 0U;
    g_diagDebug.lastCloseAtRxCount = 0U;
    g_diagDebug.lastRequestEcuId = ecuId;
    g_diagDebug.lastRequestDid = did;
    g_diagDebug.lastRxId = 0U;
    g_diagDebug.lastRxLength = 0U;
    g_diagDebug.lastConnectResponseId = 0U;
    g_diagDebug.lastConnectResponseLength = 0U;
    g_diagDebug.lastConnectStatus = 0U;
    g_diagDebug.negotiatedRxId = 0U;
    g_diagDebug.negotiatedTxId = 0U;
    g_diagDebug.lastTxId = 0U;
    g_diagDebug.lastTxLength = 0U;
    g_diagDebug.lastTxStatus = 0;
    g_diagDebug.lastCloseRxId = 0U;
    g_diagDebug.lastCloseTxId = 0U;
    g_diagDebug.lastCloseTxStatus = 0;
    g_diagDebug.lastTpParamsTxStatus = 0;
    for (uint8_t i = 0U; i < sizeof(g_diagDebug.lastRxData); i++)
    {
        g_diagDebug.lastRxData[i] = 0U;
        g_diagDebug.lastConnectResponse[i] = 0U;
        g_diagDebug.lastTxData[i] = 0U;
    }

    taskENTER_CRITICAL();
    if ((state != DIAG_IDLE) || (NULL == callback))
    {
        taskEXIT_CRITICAL();
        return (NULL == callback) ? DIAG_ERR : DIAG_BUSY;
    }
    actualEcuId = ecuId;
    actualDid = did;
    requestTicks = 0U;
    state = DIAG_REQUEST;
    taskEXIT_CRITICAL();

    if (startTask)
    {
        if (KWP_ERR == Kwp_RequestData(ecuId, did))
        {
            taskENTER_CRITICAL();
            state = DIAG_IDLE;
            requestTicks = 0U;
            taskEXIT_CRITICAL();
            CAN_ReleaseDiagnostics();
            return DIAG_ERR;
        }

        if (pdPASS != xTaskCreate(Diag_Cyclic,
                                  "DiagCore",
                                  256U,
                                  NULL,
                                  PRIORITY_OSA_TO_RTOS(OSA_PRIORITY_BELOW_NORMAL),
                                  &diagTaskHandle))
        {
            diagTaskHandle = NULL;
            taskENTER_CRITICAL();
            state = DIAG_IDLE;
            requestTicks = 0U;
            taskEXIT_CRITICAL();
            Kwp_CancelRequest();
            CAN_ReleaseDiagnostics();
            return DIAG_ERR;
        }

        Kwp_Cyclic(NULL);
    }

    return DIAG_OK;
}

void Diag_Cyclic(void *pvParameters)
{
    uint8_t slowCycleCount = 0U;
    const TickType_t cycleTicks = pdMS_TO_TICKS(5U);
    TickType_t lastCycleTime = xTaskGetTickCount();
    canRxFrame_t frame;
    bool hasFrame;
    status_t canStatus;
    (void)pvParameters;

    for (;;)
    {
        const TickType_t now = xTaskGetTickCount();
        const TickType_t elapsed = now - lastCycleTime;
        const TickType_t waitTicks = (elapsed < cycleTicks) ? (cycleTicks - elapsed) : 0U;

        canStatus = CAN_WaitReadDiagnosticFrame(&frame,
                                                waitTicks * portTICK_PERIOD_MS,
                                                &hasFrame);
        if (canStatus != kStatus_Success)
        {
            g_diagDebug.canErrorCount++;
            if (state != DIAG_IDLE)
            {
                Kwp_CancelRequest();
                CAN_ReleaseDiagnostics();
                Diag_Complete(DIAG_STATUS_CAN, NULL, 0U);
            }
        }
        else if (hasFrame && ((frame.flags & CAN_RX_FLAG_OVERRUN) != 0U))
        {
            g_diagDebug.canErrorCount++;
            if (state != DIAG_IDLE)
            {
                Kwp_CancelRequest();
                CAN_ReleaseDiagnostics();
                Diag_Complete(DIAG_STATUS_CAN, NULL, 0U);
            }
        }
        else if (hasFrame && (frame.length > 0U))
        {
            g_diagDebug.rxFrameCount++;
            g_diagDebug.lastRxId = (uint16_t)frame.identifier;
            g_diagDebug.lastRxLength = frame.length;
            for (uint8_t i = 0U; i < sizeof(g_diagDebug.lastRxData); i++)
            {
                g_diagDebug.lastRxData[i] = (i < frame.length) ? frame.data[i] : 0U;
            }
            VwTp_Receive((uint16_t)frame.identifier, frame.length, frame.data);
        }

        if ((xTaskGetTickCount() - lastCycleTime) >= cycleTicks)
        {
            lastCycleTime = xTaskGetTickCount();
            VwTp_Cyclic(NULL);
            if (++slowCycleCount >= 10U)
            {
                slowCycleCount = 0U;
                Kwp_Cyclic(NULL);
                Diag_ProcessRequest();
            }
        }
    }
}

static void Diag_ProcessRequest(void)
{
    uint8_t dataBuffer[12U];
    Kwp_ReturnType result;

    if (state == DIAG_IDLE)
    {
        return;
    }

    if (++requestTicks >= DIAG_REQUEST_TIMEOUT)
    {
        Kwp_CancelRequest();
        Diag_Complete(DIAG_STATUS_TIMEOUT, NULL, 0U);
        return;
    }

    if (state == DIAG_REQUEST)
    {
        result = Kwp_RequestData(actualEcuId, actualDid);
        if (result == KWP_OK)
        {
            state = DIAG_READ;
        }
        else if (result == KWP_ERR)
        {
            Diag_Complete(DIAG_STATUS_ECU, NULL, 0U);
        }
        else if (KWP_ERR == Kwp_GetDataFromECU(dataBuffer))
        {
            Diag_Complete(DIAG_STATUS_ECU, NULL, 0U);
        }
    }
    else if (state == DIAG_READ)
    {
        result = Kwp_GetDataFromECU(dataBuffer);
        if (result == KWP_OK)
        {
            Diag_Complete(DIAG_STATUS_OK, dataBuffer, sizeof(dataBuffer));
        }
        else if (result == KWP_ERR)
        {
            Diag_Complete(DIAG_STATUS_ECU, NULL, 0U);
        }
    }
}

Diag_ReturnType Diag_Init(Diag_CallbackType *cb)
{
    if (NULL == cb)
    {
        return DIAG_ERR;
    }

    if (diagTaskHandle != NULL)
    {
        callback = cb;
        return DIAG_OK;
    }

    callback = cb;
    return DIAG_OK;
}

Diag_ReturnType Diag_DeInit(void)
{
    taskENTER_CRITICAL();
    state = DIAG_IDLE;
    requestTicks = 0U;
    taskEXIT_CRITICAL();

    (void)Kwp_DeInit();
    CAN_ReleaseDiagnostics();
    return DIAG_OK;
}

static void Diag_Complete(uint8_t status, const uint8_t *dataPtr, uint8_t dataLength)
{
    Diag_CallbackType *cb;
    uint8_t ecuId;
    uint8_t did;

    taskENTER_CRITICAL();
    cb = callback;
    ecuId = actualEcuId;
    did = actualDid;
    state = DIAG_IDLE;
    requestTicks = 0U;
    taskEXIT_CRITICAL();

    if (NULL != cb)
    {
        cb(status, ecuId, did, dataPtr, dataLength);
    }
}

