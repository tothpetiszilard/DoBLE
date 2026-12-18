#include "diagcore.h"

#include "can_boot_frame.h"
#include "diag_debug.h"
#include "fsl_flexcan.h"
#include "isotp.h"
#include "kwp.h"
#include "vwtp.h"
#include "fsl_os_abstraction.h"
#include "fsl_os_abstraction_free_rtos.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include <string.h>

#define DIAG_FAST_CYCLE_MS          (5U)
#define DIAG_SLOW_CYCLE_DIV         (10U)
#define DIAG_REQUEST_TIMEOUT        (600U) /* 600 * 50 ms = 30 s */
#define DIAG_UDS_MAX_REQUEST_MS     (30000U)
#define DIAG_TX_FLUSH_TIMEOUT_MS    (5U)
#define DIAG_DEINIT_WAIT_TIMEOUT_MS (10U)
#define DIAG_TASK_STACK_WORDS       (320U)

#define DIAG_EVT_CAN_RX             (1UL << 0)
#define DIAG_EVT_REQ_START          (1UL << 1)
#define DIAG_EVT_DEINIT             (1UL << 2)

typedef enum
{
    DIAG_IDLE,
    DIAG_REQUEST,
    DIAG_READ
} Diag_State;

typedef enum
{
    DIAG_PROTO_NONE = 0U,
    DIAG_PROTO_KWP = 1U,
    DIAG_PROTO_UDS = 2U
} Diag_ProtocolType;

static TaskHandle_t diagTaskHandle = NULL;
static SemaphoreHandle_t deinitDoneSem = NULL;
static volatile Diag_State state = DIAG_IDLE;
static volatile Diag_ProtocolType activeProtocol = DIAG_PROTO_NONE;
static volatile bool canActive = false;
static volatile bool deinitRequested = false;
static uint8_t actualEcuId = 0U;
static uint8_t actualRequest[DIAG_MAX_DATA_LEN];
static uint16_t actualRequestLength = 0U;
static uint16_t requestTicks = 0U;
static Diag_CallbackType *callback = NULL;

static IsoTp_ConfigType actualUdsCfg;
static uint8_t actualUdsRequest[DIAG_UDS_MAX_TX_LEN];
static uint16_t actualUdsRequestLength = 0U;
static uint32_t udsRequestElapsedMs = 0U;
static Diag_UdsCallbackType *udsCallback = NULL;

#if (DIAG_DEBUG_ENABLE != 0)
volatile diagDebugState_t g_diagDebug;
#endif

static IsoTp_TxStatusType Diag_IsoTpSendFrame(uint32_t canId, uint8_t length, const uint8_t *data, uint8_t flags);
static bool Diag_EnsureTaskResources(bool *needStartTask);
static bool Diag_StartTaskIfNeeded(bool needStartTask);
static void Diag_DrainCanRx(void);
static void Diag_ProcessImmediate(void);
static void Diag_AdvanceRequest(void);
static void Diag_AdvanceUdsRequest(void);
static void Diag_TickRequestTimeout(void);
static void Diag_ReleaseCan(void);
static void Diag_Complete(uint8_t status, const uint8_t *dataPtr, uint16_t dataLength);
static void Diag_CompleteUds(uint8_t status, const uint8_t *dataPtr, uint16_t dataLength);

static IsoTp_TxStatusType Diag_IsoTpSendFrame(uint32_t canId, uint8_t length, const uint8_t *data, uint8_t flags)
{
    status_t st = CAN_SendIsoTpFrame(canId, length, data, flags);

    if (st == kStatus_Success)
    {
        return ISOTP_TX_OK;
    }
    if (st == kStatus_FLEXCAN_TxBusy)
    {
        return ISOTP_TX_BUSY;
    }
    return ISOTP_TX_ERR;
}

static bool Diag_EnsureTaskResources(bool *needStartTask)
{
    *needStartTask = (diagTaskHandle == NULL);
    if (!(*needStartTask))
    {
        return true;
    }

    if ((VwTp_Init() != VWTP_OK) || (Kwp_Init() != KWP_OK))
    {
        return false;
    }
    IsoTp_Init(Diag_IsoTpSendFrame);

    if (deinitDoneSem == NULL)
    {
        deinitDoneSem = xSemaphoreCreateBinary();
        if (deinitDoneSem == NULL)
        {
            return false;
        }
    }
    return true;
}

static bool Diag_StartTaskIfNeeded(bool needStartTask)
{
    if (!needStartTask)
    {
        return true;
    }

    if (pdPASS != xTaskCreate(Diag_Cyclic,
                              "DiagCore",
                              DIAG_TASK_STACK_WORDS,
                              NULL,
                              PRIORITY_OSA_TO_RTOS(gDiagTaskPriority_c),
                              &diagTaskHandle))
    {
        diagTaskHandle = NULL;
        return false;
    }
    return true;
}

Diag_ReturnType Diag_Request(uint8_t ecuId, const uint8_t *reqPtr, uint16_t reqLen)
{
    bool startTask = false;
    bool configureCan = false;
    bool needTeardown = false;

    if ((NULL == reqPtr) || (0U == reqLen) || (reqLen > DIAG_MAX_DATA_LEN) || (reqLen > KWP_MAX_DATA_LEN))
    {
        return DIAG_ERR;
    }

    taskENTER_CRITICAL();
    if (NULL == callback)
    {
        taskEXIT_CRITICAL();
        return DIAG_ERR;
    }
    if (state != DIAG_IDLE)
    {
        taskEXIT_CRITICAL();
        return DIAG_BUSY;
    }
    needTeardown = canActive && (activeProtocol != DIAG_PROTO_KWP);
    taskEXIT_CRITICAL();

    if (needTeardown)
    {
        (void)Diag_DeInit();
    }

    taskENTER_CRITICAL();
    if (state != DIAG_IDLE)
    {
        taskEXIT_CRITICAL();
        return DIAG_BUSY;
    }
    actualEcuId = ecuId;
    (void)memcpy(actualRequest, reqPtr, reqLen);
    actualRequestLength = reqLen;
    requestTicks = 0U;
    activeProtocol = DIAG_PROTO_KWP;
    state = DIAG_REQUEST;
    configureCan = !canActive;
    taskEXIT_CRITICAL();

    if (!Diag_EnsureTaskResources(&startTask))
    {
        taskENTER_CRITICAL();
        state = DIAG_IDLE;
        taskEXIT_CRITICAL();
        return DIAG_ERR;
    }

    if (configureCan)
    {
        if (CAN_ConfigureForDiagnostics() != kStatus_Success)
        {
            taskENTER_CRITICAL();
            state = DIAG_IDLE;
            taskEXIT_CRITICAL();
            return DIAG_CAN_ERROR;
        }
    }

    if (!Diag_StartTaskIfNeeded(startTask))
    {
        taskENTER_CRITICAL();
        state = DIAG_IDLE;
        taskEXIT_CRITICAL();
        if (configureCan)
        {
            CAN_ReleaseDiagnostics();
        }
        return DIAG_ERR;
    }

    DIAG_DBG_RESET_REQUEST(ecuId, reqPtr[0]);
    CAN_SetDiagnosticNotifyTask(diagTaskHandle, DIAG_EVT_CAN_RX);
    canActive = true;
    (void)xTaskNotify(diagTaskHandle, DIAG_EVT_REQ_START, eSetBits);

    return DIAG_OK;
}

Diag_ReturnType Diag_UdsRequest(const Diag_UdsConfigType *cfg, const uint8_t *reqPtr, uint16_t reqLen)
{
    bool startTask = false;
    bool needTeardown = false;
    canMode_t canMode;
    bool brs;
    bool extId;

    if ((NULL == cfg) || (NULL == reqPtr) || (0U == reqLen) || (reqLen > DIAG_UDS_MAX_TX_LEN))
    {
        return DIAG_ERR;
    }

    if ((cfg->frameSize != ISOTP_CLASSIC_FRAME_SIZE) && (cfg->frameSize != ISOTP_FD_FRAME_SIZE))
    {
        return DIAG_ERR;
    }

    if ((cfg->options & (uint8_t)~(DIAG_UDS_OPT_BRS | DIAG_UDS_OPT_EXT_ID)) != 0U)
    {
        return DIAG_ERR;
    }

    canMode = (cfg->frameSize == ISOTP_FD_FRAME_SIZE) ? kCanModeFd_c : kCanModeClassic_c;
    brs = ((cfg->options & DIAG_UDS_OPT_BRS) != 0U);
    extId = ((cfg->options & DIAG_UDS_OPT_EXT_ID) != 0U);

    if ((canMode == kCanModeClassic_c) && brs)
    {
        return DIAG_ERR;
    }

    if (extId)
    {
        if ((cfg->txCanId > 0x1FFFFFFFUL) || (cfg->rxCanId > 0x1FFFFFFFUL))
        {
            return DIAG_ERR;
        }
    }
    else
    {
        if ((cfg->txCanId > 0x7FFUL) || (cfg->rxCanId > 0x7FFUL))
        {
            return DIAG_ERR;
        }
    }

    taskENTER_CRITICAL();
    if (NULL == udsCallback)
    {
        taskEXIT_CRITICAL();
        return DIAG_ERR;
    }
    if (state != DIAG_IDLE)
    {
        taskEXIT_CRITICAL();
        return DIAG_BUSY;
    }
    needTeardown = canActive && (activeProtocol != DIAG_PROTO_UDS);
    taskEXIT_CRITICAL();

    if (needTeardown)
    {
        (void)Diag_DeInit();
    }

    taskENTER_CRITICAL();
    if (state != DIAG_IDLE)
    {
        taskEXIT_CRITICAL();
        return DIAG_BUSY;
    }
    actualUdsCfg.txCanId = cfg->txCanId;
    actualUdsCfg.rxCanId = cfg->rxCanId;
    actualUdsCfg.frameSize = cfg->frameSize;
    actualUdsCfg.isFd = (canMode == kCanModeFd_c);
    actualUdsCfg.brs = brs;
    actualUdsCfg.extId = extId;
    (void)memcpy(actualUdsRequest, reqPtr, reqLen);
    actualUdsRequestLength = reqLen;
    udsRequestElapsedMs = 0U;
    activeProtocol = DIAG_PROTO_UDS;
    state = DIAG_REQUEST;
    taskEXIT_CRITICAL();

    if (!Diag_EnsureTaskResources(&startTask))
    {
        taskENTER_CRITICAL();
        state = DIAG_IDLE;
        taskEXIT_CRITICAL();
        return DIAG_ERR;
    }

    if (CAN_ConfigureForIsoTp(canMode, brs, cfg->rxCanId, extId) != kStatus_Success)
    {
        taskENTER_CRITICAL();
        state = DIAG_IDLE;
        taskEXIT_CRITICAL();
        return DIAG_CAN_ERROR;
    }

    if (!Diag_StartTaskIfNeeded(startTask))
    {
        taskENTER_CRITICAL();
        state = DIAG_IDLE;
        taskEXIT_CRITICAL();
        CAN_ReleaseDiagnostics();
        return DIAG_ERR;
    }

    CAN_SetDiagnosticNotifyTask(diagTaskHandle, DIAG_EVT_CAN_RX);
    canActive = true;
    (void)xTaskNotify(diagTaskHandle, DIAG_EVT_REQ_START, eSetBits);

    return DIAG_OK;
}

void Diag_Cyclic(void *pvParameters)
{
    uint8_t slowCycleCount = 0U;
    const TickType_t cycleTicks = pdMS_TO_TICKS(DIAG_FAST_CYCLE_MS);
    TickType_t lastCycleTime = xTaskGetTickCount();
    TickType_t lastUdsTickTime = lastCycleTime;
    uint32_t events = 0U;
    (void)pvParameters;

    for (;;)
    {
        if (!canActive && !deinitRequested)
        {
            (void)xTaskNotifyWait(0U, 0xFFFFFFFFUL, &events, portMAX_DELAY);
            lastCycleTime = xTaskGetTickCount();
            lastUdsTickTime = lastCycleTime;
            slowCycleCount = 0U;
        }
        else if (activeProtocol == DIAG_PROTO_UDS)
        {
            const uint32_t nextWaitMs = IsoTp_GetNextWaitMs();
            const TickType_t waitTicks = pdMS_TO_TICKS((nextWaitMs > 0U) ? nextWaitMs : 1U);

            (void)xTaskNotifyWait(0U, 0xFFFFFFFFUL, &events, waitTicks);
        }
        else
        {
            const TickType_t now = xTaskGetTickCount();
            const TickType_t elapsed = now - lastCycleTime;
            const TickType_t waitTicks = (elapsed < cycleTicks) ? (cycleTicks - elapsed) : 0U;

            (void)xTaskNotifyWait(0U, 0xFFFFFFFFUL, &events, waitTicks);
        }

        if (deinitRequested || ((events & DIAG_EVT_DEINIT) != 0U))
        {
            deinitRequested = false;
            if (activeProtocol == DIAG_PROTO_KWP)
            {
                (void)Kwp_DeInit();
            }
            IsoTp_Reset();
            (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
            Diag_ReleaseCan();
            if (deinitDoneSem != NULL)
            {
                (void)xSemaphoreGive(deinitDoneSem);
            }
            continue;
        }

        if (!canActive)
        {
            continue;
        }

        if (activeProtocol == DIAG_PROTO_UDS)
        {
            const TickType_t now = xTaskGetTickCount();
            const uint32_t elapsedMs = (uint32_t)((now - lastUdsTickTime) * portTICK_PERIOD_MS);

            lastUdsTickTime = now;

            if ((events & DIAG_EVT_REQ_START) != 0U)
            {
                Diag_AdvanceUdsRequest();
            }

            if (canActive)
            {
                Diag_DrainCanRx();
            }

            if (canActive && (elapsedMs > 0U))
            {
                IsoTp_Tick(elapsedMs);
                if (state != DIAG_IDLE)
                {
                    udsRequestElapsedMs += elapsedMs;
                    if (udsRequestElapsedMs >= DIAG_UDS_MAX_REQUEST_MS)
                    {
                        IsoTp_Reset();
                        Diag_CompleteUds(DIAG_STATUS_TIMEOUT, NULL, 0U);
                    }
                }
            }

            if (canActive)
            {
                Diag_AdvanceUdsRequest();
            }
            continue;
        }

        /* Drain incoming CAN frames and advance KWP/VWTP protocol state immediately */
        Diag_DrainCanRx();
        if (canActive)
        {
            Diag_ProcessImmediate();
        }

        /* Periodic 5 ms (VWTP) and 50 ms (KWP/Diag) timeout ticks */
        if (canActive && ((xTaskGetTickCount() - lastCycleTime) >= cycleTicks))
        {
            lastCycleTime = xTaskGetTickCount();
            VwTp_Tick();
            if (++slowCycleCount >= DIAG_SLOW_CYCLE_DIV)
            {
                slowCycleCount = 0U;
                Kwp_Tick();
                Diag_TickRequestTimeout();
            }
            Diag_ProcessImmediate();
        }
    }
}

static void Diag_DrainCanRx(void)
{
    canRxFrame_t frame;
    bool hasFrame = false;

    for (;;)
    {
        status_t canStatus = CAN_PopDiagnosticFrame(&frame, &hasFrame);

        if (canStatus != kStatus_Success)
        {
            DIAG_DBG_INC(canErrorCount);
            if (state != DIAG_IDLE)
            {
                if (activeProtocol == DIAG_PROTO_UDS)
                {
                    IsoTp_Reset();
                    (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
                    Diag_ReleaseCan();
                    Diag_CompleteUds(DIAG_STATUS_CAN, NULL, 0U);
                }
                else
                {
                    Kwp_CancelRequest();
                    (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
                    Diag_ReleaseCan();
                    Diag_Complete(DIAG_STATUS_CAN, NULL, 0U);
                }
            }
            return;
        }

        if (!hasFrame)
        {
            return;
        }

        if ((frame.flags & CAN_RX_FLAG_OVERRUN) != 0U)
        {
            DIAG_DBG_INC(canErrorCount);
            if (state != DIAG_IDLE)
            {
                if (activeProtocol == DIAG_PROTO_UDS)
                {
                    IsoTp_Reset();
                    (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
                    Diag_ReleaseCan();
                    Diag_CompleteUds(DIAG_STATUS_CAN, NULL, 0U);
                }
                else
                {
                    Kwp_CancelRequest();
                    (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
                    Diag_ReleaseCan();
                    Diag_Complete(DIAG_STATUS_CAN, NULL, 0U);
                }
            }
            return;
        }

        if (frame.length > 0U)
        {
            DIAG_DBG_RECORD_RX(frame.identifier, frame.length, frame.data);
            if (activeProtocol == DIAG_PROTO_UDS)
            {
                IsoTp_Receive(frame.identifier, frame.length, frame.data, frame.flags);
                Diag_AdvanceUdsRequest();
            }
            else
            {
                VwTp_Receive((uint16_t)frame.identifier, frame.length, frame.data);
                VwTp_Process();
                Diag_AdvanceRequest();
            }
        }
    }
}

static void Diag_ProcessImmediate(void)
{
    VwTp_Process();
    Diag_AdvanceRequest();
    Kwp_Process();
    VwTp_Process();
    Diag_AdvanceRequest();
}

static void Diag_AdvanceRequest(void)
{
    const uint8_t *respPtr = NULL;
    uint16_t respLen = 0U;
    Kwp_ReturnType result;

    if (state == DIAG_IDLE)
    {
        return;
    }

    if (state == DIAG_REQUEST)
    {
        result = Kwp_Request(actualEcuId, actualRequest, actualRequestLength);
        if (result == KWP_OK)
        {
            state = DIAG_READ;
        }
        else if (result == KWP_ERR)
        {
            Diag_Complete(DIAG_STATUS_ECU, NULL, 0U);
            return;
        }
        else if (KWP_ERR == Kwp_GetResponse(&respPtr, &respLen))
        {
            Diag_Complete(DIAG_STATUS_ECU, NULL, 0U);
            return;
        }
    }

    if (state == DIAG_READ)
    {
        result = Kwp_GetResponse(&respPtr, &respLen);
        if (result == KWP_OK)
        {
            Diag_Complete(DIAG_STATUS_OK, respPtr, respLen);
        }
        else if (result == KWP_MORE)
        {
            Diag_Complete(DIAG_STATUS_MORE, respPtr, respLen);
        }
        else if (result == KWP_ERR)
        {
            Diag_Complete(DIAG_STATUS_ECU, NULL, 0U);
        }
    }
}

static void Diag_AdvanceUdsRequest(void)
{
    const uint8_t *respPtr = NULL;
    uint16_t respLen = 0U;
    IsoTp_ResultType result;

    if (state == DIAG_IDLE)
    {
        return;
    }

    if (state == DIAG_REQUEST)
    {
        if (!IsoTp_StartUdsRequest(&actualUdsCfg, actualUdsRequest, actualUdsRequestLength))
        {
            Diag_CompleteUds(DIAG_STATUS_ECU, NULL, 0U);
            return;
        }
        state = DIAG_READ;
    }

    if (state == DIAG_READ)
    {
        IsoTp_Process();
        result = IsoTp_GetResult(&respPtr, &respLen);
        if (result == ISOTP_RESULT_OK)
        {
            Diag_CompleteUds(DIAG_STATUS_OK, respPtr, respLen);
            IsoTp_Reset();
        }
        else if (result == ISOTP_RESULT_TIMEOUT)
        {
            IsoTp_Reset();
            Diag_CompleteUds(DIAG_STATUS_TIMEOUT, NULL, 0U);
        }
        else if (result == ISOTP_RESULT_ERR)
        {
            IsoTp_Reset();
            Diag_CompleteUds(DIAG_STATUS_ECU, NULL, 0U);
        }
    }
}

static void Diag_TickRequestTimeout(void)
{
    if (state == DIAG_IDLE)
    {
        return;
    }

    if (++requestTicks >= DIAG_REQUEST_TIMEOUT)
    {
        Kwp_CancelRequest();
        Diag_Complete(DIAG_STATUS_TIMEOUT, NULL, 0U);
    }
}

Diag_ReturnType Diag_Init(Diag_CallbackType *cb)
{
    if (NULL == cb)
    {
        return DIAG_ERR;
    }

    callback = cb;
    return DIAG_OK;
}

Diag_ReturnType Diag_InitUds(Diag_UdsCallbackType *cb)
{
    if (NULL == cb)
    {
        return DIAG_ERR;
    }

    udsCallback = cb;
    return DIAG_OK;
}

Diag_ReturnType Diag_DeInit(void)
{
    bool waitForTask = false;

    taskENTER_CRITICAL();
    state = DIAG_IDLE;
    requestTicks = 0U;
    udsRequestElapsedMs = 0U;
    if ((diagTaskHandle != NULL) && canActive)
    {
        deinitRequested = true;
        waitForTask = true;
    }
    taskEXIT_CRITICAL();

    if (waitForTask)
    {
        if (deinitDoneSem != NULL)
        {
            (void)xSemaphoreTake(deinitDoneSem, 0U);
        }
        (void)xTaskNotify(diagTaskHandle, DIAG_EVT_DEINIT, eSetBits);
        if (deinitDoneSem != NULL)
        {
            (void)xSemaphoreTake(deinitDoneSem, pdMS_TO_TICKS(DIAG_DEINIT_WAIT_TIMEOUT_MS));
        }
    }
    else
    {
        activeProtocol = DIAG_PROTO_NONE;
        CAN_ReleaseDiagnostics();
    }

    return DIAG_OK;
}

static void Diag_ReleaseCan(void)
{
    canActive = false;
    activeProtocol = DIAG_PROTO_NONE;
    CAN_ReleaseDiagnostics();
}

static void Diag_Complete(uint8_t status, const uint8_t *dataPtr, uint16_t dataLength)
{
    Diag_CallbackType *cb;
    uint8_t ecuId;

    taskENTER_CRITICAL();
    cb = callback;
    ecuId = actualEcuId;
    if (status != DIAG_STATUS_MORE)
    {
        state = DIAG_IDLE;
        requestTicks = 0U;
    }
    taskEXIT_CRITICAL();

    if (NULL != cb)
    {
        cb(status, ecuId, dataPtr, dataLength);
    }
}

static void Diag_CompleteUds(uint8_t status, const uint8_t *dataPtr, uint16_t dataLength)
{
    Diag_UdsCallbackType *cb;
    uint32_t rxCanId;
    uint8_t reqSid;

    taskENTER_CRITICAL();
    cb = udsCallback;
    rxCanId = actualUdsCfg.rxCanId;
    reqSid = (actualUdsRequestLength > 0U) ? actualUdsRequest[0] : 0U;
    state = DIAG_IDLE;
    udsRequestElapsedMs = 0U;
    taskEXIT_CRITICAL();

    if (NULL != cb)
    {
        cb(status, rxCanId, reqSid, dataPtr, dataLength);
    }
}

