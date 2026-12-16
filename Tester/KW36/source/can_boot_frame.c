#include "can_boot_frame.h"

#include "clock_config.h"
#include "diag_debug.h"
#include "fsl_clock.h"
#include "fsl_flexcan.h"
#include "fsl_os_abstraction.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

/* Standalone test mode mailboxes */
#define CAN_TEST_TX_MB                  (0U)
#define CAN_TEST_RX_MB                  (1U)
#define CAN_BOOT_FRAME_ID               (0x321U)
#define CAN_RESPONSE_ID                 (0x432U)

/* Diagnostic mode: Legacy 6-deep HW RX FIFO uses MB0..MB5 + 8-entry filter table in MB6..MB7.
 * MB8 is the first free mailbox and is dedicated to interrupt-driven diagnostic TX. */
#define CAN_DIAG_TX_MB                  (8U)
#define CAN_DIAG_TX_MB_MASK             ((uint32_t)1U << CAN_DIAG_TX_MB)
#define CAN_DIAG_RX_FIFO_FILTER_COUNT   (8U)
#define CAN_DIAG_CONNECT_BASE_ID        (0x200U)
#define CAN_DIAG_CONNECT_ID_MASK        (0x780U) /* Matches 0x200..0x27F (all 7-bit VWTP ECU IDs) */
#define CAN_DIAG_DATA_DEFAULT_ID        (0x300U)
#define CAN_STD_ID_EXACT_MASK           (0x7FFU)
#define CAN_DIAG_INT_MASK               (kFLEXCAN_RxFifoFrameAvlFlag | \
                                         kFLEXCAN_RxFifoOverflowFlag | \
                                         CAN_DIAG_TX_MB_MASK)

/* Power-of-2 ring depths for lock-free SPSC RX and IRQ-pumped TX */
#define CAN_DIAG_RX_RING_SIZE           (32U)
#define CAN_DIAG_RX_RING_MASK           (CAN_DIAG_RX_RING_SIZE - 1U)
#define CAN_DIAG_TX_RING_SIZE           (16U)
#define CAN_DIAG_TX_RING_MASK           (CAN_DIAG_TX_RING_SIZE - 1U)
#define CAN_ISR_MAX_RX_BATCH            (8U)

/* NVIC priority 2: same level as BLE Radio_0_IRQn, above SysTick/PendSV (3),
 * and legal for FreeRTOS FromISR APIs (>= configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY). */
#define CAN_MB_IRQ_PRIORITY             (configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY + 1U)

/* Classic CAN (500 kbps) and CAN FD (500 / 2000 kbps) bit timings */
#define CAN_CLASSIC_FRAME_LENGTH        (8U)
#define CAN_CLASSIC_BITRATE             (500000U)
#define CAN_CLASSIC_TQ_COUNT            (16U)
#define CAN_CLASSIC_PROPSEG             (4U)
#define CAN_CLASSIC_PHASE_SEG1          (7U)
#define CAN_CLASSIC_PHASE_SEG2          (1U)
#define CAN_CLASSIC_RJW                 (1U)

#define CAN_FD_NOMINAL_BITRATE          (500000U)
#define CAN_FD_NOMINAL_TQ_COUNT         (32U)
#define CAN_FD_NOMINAL_SJW_TQ           (7U)
#define CAN_FD_NOMINAL_SEG1_TQ          (7U)
#define CAN_FD_NOMINAL_SEG2_TQ          (7U)
#define CAN_FD_NOMINAL_PROPSEG_TQ       (17U)
#define CAN_FD_DATA_BITRATE             (2000000U)
#define CAN_FD_DATA_TQ_COUNT            (8U)
#define CAN_FD_DATA_SJW_TQ              (2U)
#define CAN_FD_DATA_SEG1_TQ             (5U)
#define CAN_FD_DATA_SEG2_TQ             (2U)
#define CAN_FD_DATA_PROPSEG_TQ          (0U)
#define CAN_FD_FRAME_DLC_64_BYTES       (15U)
#define CAN_FD_FRAME_WORD_COUNT         (16U)

#define CAN_SOURCE_CLOCK_HZ             (CLOCK_GetFreq(kCLOCK_Osc0ErClk) / 2U)

typedef struct
{
    uint16_t identifier;
    uint8_t length;
    uint8_t flags;
    uint8_t data[CAN_CLASSIC_FRAME_LENGTH];
} canClassicItem_t;

static bool s_canInitialized = false;
static canMode_t s_canMode = kCanModeClassic_c;
static volatile bool s_diagnosticMode = false;
static uint16_t s_diagDataRxId = CAN_DIAG_DATA_DEFAULT_ID;

/* Lock-free SPSC RX ring (producer: CAN0_MB_IRQHandler, consumer: DiagCore task) */
static canClassicItem_t s_rxRing[CAN_DIAG_RX_RING_SIZE];
static volatile uint32_t s_rxHead = 0U;
static volatile uint32_t s_rxTail = 0U;
static volatile bool s_diagnosticRxOverflow = false;
static TaskHandle_t volatile s_rxNotifyTask = NULL;
static volatile uint32_t s_rxNotifyBit = 0U;

/* Interrupt-pumped TX ring (producer: task via brief critical section, consumer: CAN0_MB_IRQHandler) */
static canClassicItem_t s_txRing[CAN_DIAG_TX_RING_SIZE];
static volatile uint32_t s_txHead = 0U;
static volatile uint32_t s_txTail = 0U;
static volatile bool s_txBusy = false;
static volatile bool s_txFlushWaiting = false;
static SemaphoreHandle_t s_txIdleSem = NULL;

#if (CAN_DEBUG_STATS_ENABLE != 0)
volatile canDebugStats_t g_canDebug;
#endif

static inline void CAN_PackClassicTxFrame(const canClassicItem_t *item, flexcan_frame_t *frame)
{
    frame->id = FLEXCAN_ID_STD(item->identifier);
    frame->format = kFLEXCAN_FrameFormatStandard;
    frame->type = kFLEXCAN_FrameTypeData;
    frame->length = item->length;
    frame->dataByte0 = item->data[0];
    frame->dataByte1 = item->data[1];
    frame->dataByte2 = item->data[2];
    frame->dataByte3 = item->data[3];
    frame->dataByte4 = item->data[4];
    frame->dataByte5 = item->data[5];
    frame->dataByte6 = item->data[6];
    frame->dataByte7 = item->data[7];
}

static inline void CAN_UnpackClassicRxFrame(const flexcan_frame_t *rxFrame, canClassicItem_t *item)
{
    item->identifier = (uint16_t)((rxFrame->id & CAN_ID_STD_MASK) >> CAN_ID_STD_SHIFT);
    item->length = (uint8_t)((rxFrame->length <= CAN_CLASSIC_FRAME_LENGTH)
                                 ? rxFrame->length
                                 : CAN_CLASSIC_FRAME_LENGTH);
    item->flags = 0U;
    item->data[0] = rxFrame->dataByte0;
    item->data[1] = rxFrame->dataByte1;
    item->data[2] = rxFrame->dataByte2;
    item->data[3] = rxFrame->dataByte3;
    item->data[4] = rxFrame->dataByte4;
    item->data[5] = rxFrame->dataByte5;
    item->data[6] = rxFrame->dataByte6;
    item->data[7] = rxFrame->dataByte7;
}

void CAN0_MB_IRQHandler(void)
{
    BaseType_t higherPriorityTaskWoken = pdFALSE;
    uint32_t flags = FLEXCAN_GetMbStatusFlags(CAN0, CAN_DIAG_INT_MASK);
    bool notifyRx = false;

    if (flags == 0U)
    {
        return;
    }

    if (!s_diagnosticMode)
    {
        FLEXCAN_ClearMbStatusFlags(CAN0, flags);
        return;
    }

    /* 1. TX mailbox completion: pump next queued frame directly to hardware MB */
    if ((flags & CAN_DIAG_TX_MB_MASK) != 0U)
    {
        FLEXCAN_ClearMbStatusFlags(CAN0, CAN_DIAG_TX_MB_MASK);
        CAN_DBG_INC(txIsrCount);

        if (s_txHead != s_txTail)
        {
            const canClassicItem_t *nextItem = &s_txRing[s_txTail & CAN_DIAG_TX_RING_MASK];
            flexcan_frame_t txFrame = {0};

            CAN_PackClassicTxFrame(nextItem, &txFrame);
            s_txTail++;
            if (FLEXCAN_WriteTxMb(CAN0, CAN_DIAG_TX_MB, &txFrame) == kStatus_Success)
            {
                CAN_DBG_SET(lastTxId, nextItem->identifier);
                s_txBusy = true;
            }
            else
            {
                s_txBusy = false;
            }
        }
        else
        {
            s_txBusy = false;
            if (s_txFlushWaiting && (s_txIdleSem != NULL))
            {
                s_txFlushWaiting = false;
                (void)xSemaphoreGiveFromISR(s_txIdleSem, &higherPriorityTaskWoken);
            }
        }
    }

    /* 2. Hardware RX FIFO overflow */
    if ((flags & kFLEXCAN_RxFifoOverflowFlag) != 0U)
    {
        FLEXCAN_ClearMbStatusFlags(CAN0, kFLEXCAN_RxFifoOverflowFlag);
        s_diagnosticRxOverflow = true;
        CAN_DBG_INC(rxFifoOverflowCount);
        notifyRx = true;
    }

    /* 3. Drain hardware 6-deep RX FIFO into lock-free SPSC ring (bounded per IRQ) */
    if ((flags & kFLEXCAN_RxFifoFrameAvlFlag) != 0U)
    {
        CAN_DBG_INC(rxIsrCount);

        for (uint8_t count = 0U; count < CAN_ISR_MAX_RX_BATCH; count++)
        {
            flexcan_frame_t rxFrame;
            uint32_t head;
            uint32_t used;

            if ((FLEXCAN_GetMbStatusFlags(CAN0, kFLEXCAN_RxFifoFrameAvlFlag) &
                 kFLEXCAN_RxFifoFrameAvlFlag) == 0U)
            {
                break;
            }

            if (FLEXCAN_ReadRxFifo(CAN0, &rxFrame) == kStatus_Success)
            {
                FLEXCAN_ClearMbStatusFlags(CAN0, kFLEXCAN_RxFifoFrameAvlFlag);

                head = s_rxHead;
                used = head - s_rxTail;
                if (used < CAN_DIAG_RX_RING_SIZE)
                {
                    canClassicItem_t *slot = &s_rxRing[head & CAN_DIAG_RX_RING_MASK];

                    CAN_UnpackClassicRxFrame(&rxFrame, slot);
                    __DMB();
                    s_rxHead = head + 1U;

                    CAN_DBG_INC(rxFrameCount);
                    CAN_DBG_SET(lastRxId, slot->identifier);
                    CAN_DBG_HIGH_WATER(rxRingHighWater, used + 1U);
                }
                else
                {
                    s_diagnosticRxOverflow = true;
                    CAN_DBG_INC(rxRingOverflowCount);
                }
                notifyRx = true;
            }
            else
            {
                FLEXCAN_ClearMbStatusFlags(CAN0, kFLEXCAN_RxFifoFrameAvlFlag);
                break;
            }
        }
    }

    if (notifyRx && (s_rxNotifyTask != NULL))
    {
        (void)xTaskNotifyFromISR(s_rxNotifyTask,
                                 s_rxNotifyBit,
                                 eSetBits,
                                 &higherPriorityTaskWoken);
    }

    portYIELD_FROM_ISR(higherPriorityTaskWoken);
}

static bool CAN_GetClassicTimingConfig(uint32_t sourceClockHz, flexcan_timing_config_t *timingConfig)
{
    const uint32_t bitTimeClockHz = CAN_CLASSIC_BITRATE * CAN_CLASSIC_TQ_COUNT;
    uint32_t prescalerDivisor;

    if ((sourceClockHz % bitTimeClockHz) != 0U)
    {
        return false;
    }

    prescalerDivisor = sourceClockHz / bitTimeClockHz;
    if ((prescalerDivisor == 0U) || (prescalerDivisor > 256U))
    {
        return false;
    }

    timingConfig->propSeg = CAN_CLASSIC_PROPSEG;
    timingConfig->phaseSeg1 = CAN_CLASSIC_PHASE_SEG1;
    timingConfig->phaseSeg2 = CAN_CLASSIC_PHASE_SEG2;
    timingConfig->rJumpwidth = CAN_CLASSIC_RJW;

    return true;
}

static bool CAN_GetFdNominalTimingConfig(uint32_t sourceClockHz, flexcan_timing_config_t *timingConfig)
{
    const uint32_t bitTimeClockHz = CAN_FD_NOMINAL_BITRATE * CAN_FD_NOMINAL_TQ_COUNT;
    uint32_t prescalerDivisor;

    if ((sourceClockHz % bitTimeClockHz) != 0U)
    {
        return false;
    }

    prescalerDivisor = sourceClockHz / bitTimeClockHz;
    if ((prescalerDivisor == 0U) || (prescalerDivisor > 256U))
    {
        return false;
    }

    timingConfig->phaseSeg1 = CAN_FD_NOMINAL_SEG1_TQ - 1U;
    timingConfig->phaseSeg2 = CAN_FD_NOMINAL_SEG2_TQ - 1U;
    timingConfig->propSeg = CAN_FD_NOMINAL_PROPSEG_TQ - 1U;
    timingConfig->rJumpwidth = CAN_FD_NOMINAL_SJW_TQ - 1U;

    return true;
}

static bool CAN_GetFdDataTimingConfig(uint32_t sourceClockHz, flexcan_timing_config_t *timingConfig)
{
    const uint32_t bitTimeClockHz = CAN_FD_DATA_BITRATE * CAN_FD_DATA_TQ_COUNT;
    uint32_t prescalerDivisor;

    if ((sourceClockHz % bitTimeClockHz) != 0U)
    {
        return false;
    }

    prescalerDivisor = sourceClockHz / bitTimeClockHz;
    if ((prescalerDivisor == 0U) || (prescalerDivisor > 256U))
    {
        return false;
    }

    timingConfig->fphaseSeg1 = CAN_FD_DATA_SEG1_TQ - 1U;
    timingConfig->fphaseSeg2 = CAN_FD_DATA_SEG2_TQ - 1U;
    timingConfig->fpropSeg = CAN_FD_DATA_PROPSEG_TQ;
    timingConfig->frJumpwidth = CAN_FD_DATA_SJW_TQ - 1U;

    return true;
}

static uint8_t CAN_GetFdPayloadLength(uint8_t dlc)
{
    static const uint8_t payloadLengths[16] = {0U, 1U, 2U, 3U, 4U, 5U, 6U, 7U,
                                               8U, 12U, 16U, 20U, 24U, 32U, 48U, 64U};

    return payloadLengths[dlc & 0x0FU];
}

static void CAN_ConfigureResponseMailbox(canMode_t mode)
{
    flexcan_rx_mb_config_t rxConfig = {0};

    rxConfig.id = FLEXCAN_ID_STD(CAN_RESPONSE_ID);
    rxConfig.format = kFLEXCAN_FrameFormatStandard;
    rxConfig.type = kFLEXCAN_FrameTypeData;
    FLEXCAN_SetRxIndividualMask(CAN0,
                                CAN_TEST_RX_MB,
                                FLEXCAN_RX_MB_STD_MASK(CAN_STD_ID_EXACT_MASK, 1U, 1U));

    if (mode == kCanModeFd_c)
    {
        FLEXCAN_SetFDRxMbConfig(CAN0, CAN_TEST_RX_MB, &rxConfig, true);
    }
    else
    {
        FLEXCAN_SetRxMbConfig(CAN0, CAN_TEST_RX_MB, &rxConfig, true);
    }
}

static void CAN_ConfigureDiagnosticRxFifo(uint16_t dataRxId)
{
    uint32_t rxFifoFilter[CAN_DIAG_RX_FIFO_FILTER_COUNT];
    flexcan_rx_fifo_config_t rxFifoConfig = {
        .idFilterTable = rxFifoFilter,
        .idFilterNum = CAN_DIAG_RX_FIFO_FILTER_COUNT,
        .idFilterType = kFLEXCAN_RxFifoFilterTypeA,
        .priority = kFLEXCAN_RxFifoPrioHigh,
    };

    rxFifoFilter[0] = FLEXCAN_RX_FIFO_STD_FILTER_TYPE_A(CAN_DIAG_CONNECT_BASE_ID, 0U, 0U);
    for (uint8_t i = 1U; i < CAN_DIAG_RX_FIFO_FILTER_COUNT; i++)
    {
        rxFifoFilter[i] = FLEXCAN_RX_FIFO_STD_FILTER_TYPE_A(dataRxId, 0U, 0U);
    }

    FLEXCAN_SetRxFifoConfig(CAN0, &rxFifoConfig, true);
    FLEXCAN_SetRxIndividualMask(CAN0,
                                0U,
                                FLEXCAN_RX_FIFO_STD_MASK_TYPE_A(CAN_DIAG_CONNECT_ID_MASK, 1U, 1U));
    for (uint8_t i = 1U; i < CAN_DIAG_RX_FIFO_FILTER_COUNT; i++)
    {
        FLEXCAN_SetRxIndividualMask(CAN0,
                                    i,
                                    FLEXCAN_RX_FIFO_STD_MASK_TYPE_A(CAN_STD_ID_EXACT_MASK, 1U, 1U));
    }

    s_diagDataRxId = dataRxId;
}

static void CAN_EnableDiagnosticInterrupts(void)
{
    OSA_InstallIntHandler((uint32_t)CAN0_MB_IRQn, CAN0_MB_IRQHandler);
    FLEXCAN_ClearMbStatusFlags(CAN0, CAN_DIAG_INT_MASK);
    FLEXCAN_EnableMbInterrupts(CAN0, CAN_DIAG_INT_MASK);
    NVIC_ClearPendingIRQ(CAN0_MB_IRQn);
    NVIC_SetPriority(CAN0_MB_IRQn, CAN_MB_IRQ_PRIORITY);
    NVIC_EnableIRQ(CAN0_MB_IRQn);
}

static status_t CAN_ConfigureTestMode(canMode_t mode)
{
    flexcan_config_t config;
    flexcan_timing_config_t timingConfig = {0};
    const uint32_t sourceClockHz = CAN_SOURCE_CLOCK_HZ;

    FLEXCAN_GetDefaultConfig(&config);
    config.enableIndividMask = true;

    if (mode == kCanModeClassic_c)
    {
        config.baudRate = CAN_CLASSIC_BITRATE;
        if (!CAN_GetClassicTimingConfig(sourceClockHz, &timingConfig))
        {
            return kStatus_Fail;
        }

        config.timingConfig = timingConfig;
        FLEXCAN_Init(CAN0, &config, sourceClockHz);
        FLEXCAN_SetTxMbConfig(CAN0, CAN_TEST_TX_MB, true);
        CAN_ConfigureResponseMailbox(mode);
    }
    else if (mode == kCanModeFd_c)
    {
        config.baudRate = CAN_FD_NOMINAL_BITRATE;
        config.baudRateFD = CAN_FD_DATA_BITRATE;
        if (!CAN_GetFdNominalTimingConfig(sourceClockHz, &timingConfig))
        {
            return kStatus_Fail;
        }
        if (!CAN_GetFdDataTimingConfig(sourceClockHz, &timingConfig))
        {
            return kStatus_Fail;
        }

        config.timingConfig = timingConfig;
        FLEXCAN_FDInit(CAN0, &config, sourceClockHz, kFLEXCAN_64BperMB, true);
        FLEXCAN_SetFDTxMbConfig(CAN0, CAN_TEST_TX_MB, true);
        CAN_ConfigureResponseMailbox(mode);
    }
    else
    {
        return kStatus_InvalidArgument;
    }

    s_canInitialized = true;
    s_canMode = mode;
    return kStatus_Success;
}

static status_t CAN_TransmitClassicBootFrame(void)
{
    flexcan_frame_t frame = {0};

    frame.id = FLEXCAN_ID_STD(CAN_BOOT_FRAME_ID);
    frame.format = kFLEXCAN_FrameFormatStandard;
    frame.type = kFLEXCAN_FrameTypeData;
    frame.length = CAN_CLASSIC_FRAME_LENGTH;
    frame.dataByte0 = 0xA0U;
    frame.dataByte1 = 0xA1U;
    frame.dataByte2 = 0xA2U;
    frame.dataByte3 = 0xA3U;
    frame.dataByte4 = 0xA4U;
    frame.dataByte5 = 0xA5U;
    frame.dataByte6 = 0xA6U;
    frame.dataByte7 = 0xA7U;

    return FLEXCAN_WriteTxMb(CAN0, CAN_TEST_TX_MB, &frame);
}

static status_t CAN_TransmitFdBootFrame(void)
{
    flexcan_fd_frame_t frame = {0};

    frame.id = FLEXCAN_ID_STD(CAN_BOOT_FRAME_ID);
    frame.format = kFLEXCAN_FrameFormatStandard;
    frame.type = kFLEXCAN_FrameTypeData;
    frame.length = CAN_FD_FRAME_DLC_64_BYTES;
    frame.brs = 1U;
    for (uint32_t i = 0U; i < CAN_FD_FRAME_WORD_COUNT; i++)
    {
        const uint32_t firstByte = 0xA0U + (i * 4U);
        frame.dataWord[i] = (firstByte << 24U) | ((firstByte + 1U) << 16U) |
                            ((firstByte + 2U) << 8U) | (firstByte + 3U);
    }

    return FLEXCAN_WriteFDTxMb(CAN0, CAN_TEST_TX_MB, &frame);
}

status_t CAN_SetModeAndTransmit(canMode_t mode)
{
    status_t result;

    if (s_diagnosticMode)
    {
        return kStatus_Fail;
    }

    if ((mode != kCanModeClassic_c) && (mode != kCanModeFd_c))
    {
        return kStatus_InvalidArgument;
    }

    if (s_canInitialized)
    {
        FLEXCAN_Deinit(CAN0);
        s_canInitialized = false;
    }

    result = CAN_ConfigureTestMode(mode);
    if (result != kStatus_Success)
    {
        return result;
    }

    if (mode == kCanModeClassic_c)
    {
        return CAN_TransmitClassicBootFrame();
    }

    return CAN_TransmitFdBootFrame();
}

void CAN_SetDiagnosticNotifyTask(void *taskHandle, uint32_t notifyBit)
{
    taskENTER_CRITICAL();
    s_rxNotifyTask = (TaskHandle_t)taskHandle;
    s_rxNotifyBit = notifyBit;
    taskEXIT_CRITICAL();
}

void CAN_SetDiagnosticDataRxId(uint16_t rxId)
{
    if (!s_diagnosticMode || !s_canInitialized || (rxId > 0x7FFU) || (rxId == s_diagDataRxId))
    {
        return;
    }

    NVIC_DisableIRQ(CAN0_MB_IRQn);
    CAN_ConfigureDiagnosticRxFifo(rxId);
    FLEXCAN_ClearMbStatusFlags(CAN0, kFLEXCAN_RxFifoFrameAvlFlag | kFLEXCAN_RxFifoOverflowFlag);
    NVIC_ClearPendingIRQ(CAN0_MB_IRQn);
    NVIC_EnableIRQ(CAN0_MB_IRQn);
}

status_t CAN_ConfigureForDiagnostics(void)
{
    flexcan_config_t config;
    flexcan_timing_config_t timingConfig = {0};
    const uint32_t sourceClockHz = CAN_SOURCE_CLOCK_HZ;

    if (s_txIdleSem == NULL)
    {
        s_txIdleSem = xSemaphoreCreateBinary();
        if (s_txIdleSem == NULL)
        {
            return kStatus_Fail;
        }
    }

    if (s_diagnosticMode && s_canInitialized && (s_canMode == kCanModeClassic_c))
    {
        return kStatus_Success;
    }

    if (!CAN_GetClassicTimingConfig(sourceClockHz, &timingConfig))
    {
        return kStatus_Fail;
    }

    NVIC_DisableIRQ(CAN0_MB_IRQn);
    if (s_canInitialized)
    {
        FLEXCAN_Deinit(CAN0);
        s_canInitialized = false;
    }

    FLEXCAN_GetDefaultConfig(&config);
    config.enableIndividMask = true;
    config.baudRate = CAN_CLASSIC_BITRATE;
    config.timingConfig = timingConfig;

    FLEXCAN_Init(CAN0, &config, sourceClockHz);
    CAN_ConfigureDiagnosticRxFifo(CAN_DIAG_DATA_DEFAULT_ID);
    FLEXCAN_SetTxMbConfig(CAN0, CAN_DIAG_TX_MB, true);

    s_rxHead = 0U;
    s_rxTail = 0U;
    s_txHead = 0U;
    s_txTail = 0U;
    s_txBusy = false;
    s_txFlushWaiting = false;
    s_diagnosticRxOverflow = false;
    CAN_DBG_RESET();

    s_canInitialized = true;
    s_canMode = kCanModeClassic_c;
    s_diagnosticMode = true;

    CAN_EnableDiagnosticInterrupts();
    return kStatus_Success;
}

void CAN_ReleaseDiagnostics(void)
{
    s_diagnosticMode = false;
    NVIC_DisableIRQ(CAN0_MB_IRQn);

    if (s_canInitialized)
    {
        FLEXCAN_DisableMbInterrupts(CAN0, CAN_DIAG_INT_MASK);
        FLEXCAN_SetTxMbConfig(CAN0, CAN_DIAG_TX_MB, false);
        FLEXCAN_ClearMbStatusFlags(CAN0, CAN_DIAG_INT_MASK);
    }

    NVIC_ClearPendingIRQ(CAN0_MB_IRQn);

    taskENTER_CRITICAL();
    s_rxHead = 0U;
    s_rxTail = 0U;
    s_txHead = 0U;
    s_txTail = 0U;
    s_txBusy = false;
    s_txFlushWaiting = false;
    s_diagnosticRxOverflow = false;
    taskEXIT_CRITICAL();
}

status_t CAN_SendDiagnosticFrame(uint16_t identifier, uint8_t length, const uint8_t *data)
{
    canClassicItem_t item = {0};
    flexcan_frame_t frame = {0};
    status_t status = kStatus_Success;

    if (!s_canInitialized || !s_diagnosticMode || (s_canMode != kCanModeClassic_c) ||
        (identifier > 0x7FFU) || (length == 0U) || (length > CAN_CLASSIC_FRAME_LENGTH) ||
        (data == NULL))
    {
        return kStatus_InvalidArgument;
    }

    item.identifier = identifier;
    item.length = length;
    for (uint8_t i = 0U; i < length; i++)
    {
        item.data[i] = data[i];
    }
    CAN_PackClassicTxFrame(&item, &frame);

    taskENTER_CRITICAL();
    if (!s_txBusy && (s_txHead == s_txTail))
    {
        status = FLEXCAN_WriteTxMb(CAN0, CAN_DIAG_TX_MB, &frame);
        if (status == kStatus_Success)
        {
            s_txBusy = true;
            CAN_DBG_INC(txDirectCount);
            CAN_DBG_SET(lastTxId, identifier);
        }
    }
    else
    {
        const uint32_t used = s_txHead - s_txTail;

        if (used < CAN_DIAG_TX_RING_SIZE)
        {
            s_txRing[s_txHead & CAN_DIAG_TX_RING_MASK] = item;
            s_txHead++;
            CAN_DBG_INC(txQueuedCount);
            CAN_DBG_HIGH_WATER(txRingHighWater, used + 1U);
            status = kStatus_Success;
        }
        else
        {
            CAN_DBG_INC(txBusyDropCount);
            status = kStatus_FLEXCAN_TxBusy;
        }
    }
    taskEXIT_CRITICAL();

    return status;
}

status_t CAN_PopDiagnosticFrame(canRxFrame_t *frame, bool *hasFrame)
{
    bool overflow;
    uint32_t tail;

    if ((frame == NULL) || (hasFrame == NULL))
    {
        return kStatus_InvalidArgument;
    }

    *hasFrame = false;
    if (!s_canInitialized || !s_diagnosticMode)
    {
        return kStatus_Success;
    }

    if (s_diagnosticRxOverflow)
    {
        taskENTER_CRITICAL();
        overflow = s_diagnosticRxOverflow;
        s_diagnosticRxOverflow = false;
        taskEXIT_CRITICAL();
        if (overflow)
        {
            return kStatus_Fail;
        }
    }

    tail = s_rxTail;
    if (s_rxHead == tail)
    {
        return kStatus_Success;
    }

    __DMB();
    const canClassicItem_t *item = &s_rxRing[tail & CAN_DIAG_RX_RING_MASK];
    frame->identifier = item->identifier;
    frame->length = item->length;
    frame->flags = item->flags;
    for (uint8_t i = 0U; i < item->length; i++)
    {
        frame->data[i] = item->data[i];
    }
    __DMB();
    s_rxTail = tail + 1U;
    *hasFrame = true;
    return kStatus_Success;
}

status_t CAN_FlushDiagnosticTx(uint32_t timeoutMs)
{
    bool waitNeeded = false;

    if (!s_diagnosticMode || (s_txIdleSem == NULL))
    {
        return kStatus_Success;
    }

    (void)xSemaphoreTake(s_txIdleSem, 0U);

    taskENTER_CRITICAL();
    if (s_txBusy || (s_txHead != s_txTail))
    {
        s_txFlushWaiting = true;
        waitNeeded = true;
    }
    taskEXIT_CRITICAL();

    if (!waitNeeded)
    {
        return kStatus_Success;
    }

    if (xSemaphoreTake(s_txIdleSem, pdMS_TO_TICKS(timeoutMs)) == pdPASS)
    {
        return kStatus_Success;
    }

    taskENTER_CRITICAL();
    s_txFlushWaiting = false;
    taskEXIT_CRITICAL();
    CAN_DBG_INC(txFlushTimeoutCount);
    return kStatus_Timeout;
}

status_t CAN_TryReadResponse(canRxFrame_t *frame, bool *hasFrame)
{
    status_t result;
    uint8_t dataLength;

    if ((frame == NULL) || (hasFrame == NULL))
    {
        return kStatus_InvalidArgument;
    }

    *hasFrame = false;
    frame->identifier = 0U;
    frame->length = 0U;
    frame->flags = 0U;

    if (!s_canInitialized || s_diagnosticMode)
    {
        return kStatus_Fail;
    }

    if (s_canMode == kCanModeFd_c)
    {
        flexcan_fd_frame_t rxFrame = {0};

        result = FLEXCAN_ReadFDRxMb(CAN0, CAN_TEST_RX_MB, &rxFrame);
        if (result == kStatus_Fail)
        {
            return kStatus_Success;
        }
        if ((result != kStatus_Success) && (result != kStatus_FLEXCAN_RxOverflow))
        {
            return result;
        }

        dataLength = rxFrame.edl ? CAN_GetFdPayloadLength((uint8_t)rxFrame.length)
                                 : (uint8_t)((rxFrame.length <= 8U) ? rxFrame.length : 8U);
        frame->identifier = (rxFrame.id & CAN_ID_STD_MASK) >> CAN_ID_STD_SHIFT;
        frame->length = dataLength;
        if (rxFrame.edl)
        {
            frame->flags |= CAN_RX_FLAG_FD;
        }
        if (rxFrame.brs)
        {
            frame->flags |= CAN_RX_FLAG_BRS;
        }
        if (result == kStatus_FLEXCAN_RxOverflow)
        {
            frame->flags |= CAN_RX_FLAG_OVERRUN;
        }

        for (uint8_t i = 0U; i < dataLength; i++)
        {
            frame->data[i] = (uint8_t)(rxFrame.dataWord[i / 4U] >> (24U - ((i % 4U) * 8U)));
        }
    }
    else
    {
        flexcan_frame_t rxFrame = {0};

        result = FLEXCAN_ReadRxMb(CAN0, CAN_TEST_RX_MB, &rxFrame);
        if (result == kStatus_Fail)
        {
            return kStatus_Success;
        }
        if ((result != kStatus_Success) && (result != kStatus_FLEXCAN_RxOverflow))
        {
            return result;
        }

        dataLength = (uint8_t)((rxFrame.length <= 8U) ? rxFrame.length : 8U);
        frame->identifier = (rxFrame.id & CAN_ID_STD_MASK) >> CAN_ID_STD_SHIFT;
        frame->length = dataLength;
        if (result == kStatus_FLEXCAN_RxOverflow)
        {
            frame->flags |= CAN_RX_FLAG_OVERRUN;
        }

        for (uint8_t i = 0U; i < dataLength; i++)
        {
            const uint32_t dataWord = (i < 4U) ? rxFrame.dataWord0 : rxFrame.dataWord1;
            frame->data[i] = (uint8_t)(dataWord >> (24U - ((i % 4U) * 8U)));
        }
    }

    FLEXCAN_ClearMbStatusFlags(CAN0, (uint32_t)1U << CAN_TEST_RX_MB);
    *hasFrame = true;
    return kStatus_Success;
}
