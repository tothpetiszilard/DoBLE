#include "diagcore.h"

#include "can_boot_frame.h"
#include "diag_debug.h"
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
#define DIAG_TX_FLUSH_TIMEOUT_MS    (5U)
#define DIAG_DEINIT_WAIT_TIMEOUT_MS (10U)
#define DIAG_TASK_STACK_WORDS       (256U)

#define DIAG_EVT_CAN_RX             (1UL << 0)
#define DIAG_EVT_REQ_START          (1UL << 1)
#define DIAG_EVT_DEINIT             (1UL << 2)

typedef enum
{
    DIAG_IDLE,
    DIAG_REQUEST,
    DIAG_READ
} Diag_State;

static TaskHandle_t diagTaskHandle = NULL;
static SemaphoreHandle_t deinitDoneSem = NULL;
static volatile Diag_State state = DIAG_IDLE;
static volatile bool canActive = false;
static volatile bool deinitRequested = false;
static uint8_t actualEcuId = 0U;
static uint8_t actualRequest[DIAG_MAX_DATA_LEN];
static uint16_t actualRequestLength = 0U;
static uint16_t requestTicks = 0U;
static Diag_CallbackType *callback = NULL;

#if (DIAG_DEBUG_ENABLE != 0)
volatile diagDebugState_t g_diagDebug;
#endif

static void Diag_DrainCanRx(void);
static void Diag_ProcessImmediate(void);
static void Diag_AdvanceRequest(void);
static void Diag_TickRequestTimeout(void);
static void Diag_ReleaseCan(void);
static void Diag_Complete(uint8_t status, const uint8_t *dataPtr, uint16_t dataLength);

Diag_ReturnType Diag_Request(uint8_t ecuId, const uint8_t *reqPtr, uint16_t reqLen)
{
    bool startTask = false;
    bool configureCan = false;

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
    actualEcuId = ecuId;
    (void)memcpy(actualRequest, reqPtr, reqLen);
    actualRequestLength = reqLen;
    requestTicks = 0U;
    state = DIAG_REQUEST;
    startTask = (diagTaskHandle == NULL);
    configureCan = !canActive;
    taskEXIT_CRITICAL();

    if (startTask)
    {
        if ((VwTp_Init() != VWTP_OK) || (Kwp_Init() != KWP_OK))
        {
            taskENTER_CRITICAL();
            state = DIAG_IDLE;
            taskEXIT_CRITICAL();
            return DIAG_ERR;
        }

        if (deinitDoneSem == NULL)
        {
            deinitDoneSem = xSemaphoreCreateBinary();
            if (deinitDoneSem == NULL)
            {
                taskENTER_CRITICAL();
                state = DIAG_IDLE;
                taskEXIT_CRITICAL();
                return DIAG_ERR;
            }
        }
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

    if (startTask)
    {
        if (pdPASS != xTaskCreate(Diag_Cyclic,
                                  "DiagCore",
                                  DIAG_TASK_STACK_WORDS,
                                  NULL,
                                  PRIORITY_OSA_TO_RTOS(gDiagTaskPriority_c),
                                  &diagTaskHandle))
        {
            diagTaskHandle = NULL;
            taskENTER_CRITICAL();
            state = DIAG_IDLE;
            taskEXIT_CRITICAL();
            if (configureCan)
            {
                CAN_ReleaseDiagnostics();
            }
            return DIAG_ERR;
        }
    }

    DIAG_DBG_RESET_REQUEST(ecuId, reqPtr[0]);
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
    uint32_t events = 0U;
    (void)pvParameters;

    for (;;)
    {
        if (!canActive && !deinitRequested)
        {
            (void)xTaskNotifyWait(0U, 0xFFFFFFFFUL, &events, portMAX_DELAY);
            lastCycleTime = xTaskGetTickCount();
            slowCycleCount = 0U;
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
            (void)Kwp_DeInit();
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

        /* Drain incoming CAN frames and advance protocol state immediately */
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
                Kwp_CancelRequest();
                (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
                Diag_ReleaseCan();
                Diag_Complete(DIAG_STATUS_CAN, NULL, 0U);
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
                Kwp_CancelRequest();
                (void)CAN_FlushDiagnosticTx(DIAG_TX_FLUSH_TIMEOUT_MS);
                Diag_ReleaseCan();
                Diag_Complete(DIAG_STATUS_CAN, NULL, 0U);
            }
            return;
        }

        if (frame.length > 0U)
        {
            DIAG_DBG_RECORD_RX(frame.identifier, frame.length, frame.data);
            VwTp_Receive((uint16_t)frame.identifier, frame.length, frame.data);
            VwTp_Process();
            Diag_AdvanceRequest();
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

Diag_ReturnType Diag_DeInit(void)
{
    bool waitForTask = false;

    taskENTER_CRITICAL();
    state = DIAG_IDLE;
    requestTicks = 0U;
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
        CAN_ReleaseDiagnostics();
    }

    return DIAG_OK;
}

static void Diag_ReleaseCan(void)
{
    canActive = false;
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

