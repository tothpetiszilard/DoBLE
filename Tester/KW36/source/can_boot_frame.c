#include "can_boot_frame.h"

#include "clock_config.h"
#include "fsl_clock.h"
#include "fsl_flexcan.h"

#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#define CAN_BOOT_FRAME_ID 0x321U
#define CAN_BOOT_FRAME_MB 0U
#define CAN_RESPONSE_MB 1U
#define CAN_DIAGNOSTIC_CONNECT_MB 2U
#define CAN_DIAGNOSTIC_DATA_MB 3U
#define CAN_RESPONSE_ID 0x432U
#define CAN_DIAGNOSTIC_CONNECT_BASE_ID 0x200U
#define CAN_DIAGNOSTIC_CONNECT_ID_MASK 0x7F0U
#define CAN_DIAGNOSTIC_DATA_ID 0x300U
#define CAN_DIAGNOSTIC_DATA_ID_MASK 0x7FFU
#define CAN_CLASSIC_FRAME_LENGTH 8U
#define CAN_CLASSIC_BITRATE 500000U
#define CAN_CLASSIC_TQ_COUNT 16U
#define CAN_CLASSIC_PROPSEG 4U
#define CAN_CLASSIC_PHASE_SEG1 7U
#define CAN_CLASSIC_PHASE_SEG2 1U
#define CAN_CLASSIC_RJW 1U
#define CAN_FD_NOMINAL_BITRATE 500000U
#define CAN_FD_NOMINAL_TQ_COUNT 32U
#define CAN_FD_NOMINAL_SJW_TQ 7U
#define CAN_FD_NOMINAL_SEG1_TQ 7U
#define CAN_FD_NOMINAL_SEG2_TQ 7U
#define CAN_FD_NOMINAL_PROPSEG_TQ 17U
#define CAN_FD_DATA_BITRATE 2000000U
#define CAN_FD_DATA_TQ_COUNT 8U
#define CAN_FD_DATA_SJW_TQ 2U
#define CAN_FD_DATA_SEG1_TQ 5U
#define CAN_FD_DATA_SEG2_TQ 2U
#define CAN_FD_DATA_PROPSEG_TQ 0U
#define CAN_FD_FRAME_DLC_64_BYTES 15U
#define CAN_FD_FRAME_WORD_COUNT 16U
#define CAN_DIAGNOSTIC_RX_QUEUE_DEPTH 16U
#define CAN_SOURCE_CLOCK_HZ (CLOCK_GetFreq(kCLOCK_Osc0ErClk) / 2U)

static bool s_canInitialized = false;
static canMode_t s_canMode = kCanModeClassic_c;
static volatile bool s_diagnosticMode = false;
static QueueHandle_t s_diagnosticRxQueue = NULL;
static volatile bool s_diagnosticRxOverflow = false;

typedef struct
{
    uint32_t identifier;
    uint8_t length;
    uint8_t flags;
    uint8_t data[CAN_CLASSIC_FRAME_LENGTH];
} canDiagnosticRxItem_t;

static status_t CAN_ReadDiagnosticMailbox(canDiagnosticRxItem_t *item, bool *hasFrame)
{
    flexcan_frame_t rxFrame = {0};
    status_t readStatus;

    *hasFrame = false;
    for (uint8_t mbIdx = CAN_DIAGNOSTIC_CONNECT_MB; mbIdx <= CAN_DIAGNOSTIC_DATA_MB; mbIdx++)
    {
        const uint32_t mbMask = (uint32_t)1U << mbIdx;

        if ((FLEXCAN_GetMbStatusFlags(CAN0, mbMask) & mbMask) == 0U)
        {
            continue;
        }

        readStatus = FLEXCAN_ReadRxMb(CAN0, mbIdx, &rxFrame);
        FLEXCAN_ClearMbStatusFlags(CAN0, mbMask);
        if ((readStatus != kStatus_Success) && (readStatus != kStatus_FLEXCAN_RxOverflow))
        {
            continue;
        }

        item->identifier = (rxFrame.id & CAN_ID_STD_MASK) >> CAN_ID_STD_SHIFT;
        item->length = (uint8_t)((rxFrame.length <= CAN_CLASSIC_FRAME_LENGTH)
                                     ? rxFrame.length
                                     : CAN_CLASSIC_FRAME_LENGTH);
        item->flags = (readStatus == kStatus_FLEXCAN_RxOverflow) ? CAN_RX_FLAG_OVERRUN : 0U;
        for (uint8_t i = 0U; i < item->length; i++)
        {
            const uint32_t dataWord = (i < 4U) ? rxFrame.dataWord0 : rxFrame.dataWord1;
            item->data[i] = (uint8_t)(dataWord >> (24U - ((i % 4U) * 8U)));
        }
        *hasFrame = true;
        return kStatus_Success;
    }

    return kStatus_Success;
}

static void CAN_EnableDiagnosticRxInterrupt(void)
{
    const uint32_t mbMask = ((uint32_t)1U << CAN_DIAGNOSTIC_CONNECT_MB) |
                            ((uint32_t)1U << CAN_DIAGNOSTIC_DATA_MB);

    FLEXCAN_ClearMbStatusFlags(CAN0, mbMask);
    FLEXCAN_EnableMbInterrupts(CAN0, mbMask);
    NVIC_ClearPendingIRQ(CAN0_IRQn);
    NVIC_SetPriority(CAN0_IRQn, configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY + 1U);
    NVIC_EnableIRQ(CAN0_IRQn);
}

void CAN0_IRQHandler(void)
{
    BaseType_t higherPriorityTaskWoken = pdFALSE;

    if (s_diagnosticRxQueue != NULL)
    {
        canDiagnosticRxItem_t item;
        bool hasFrame;

        (void)CAN_ReadDiagnosticMailbox(&item, &hasFrame);
        if ((hasFrame != false) && (s_diagnosticMode != false))
        {
            if (xQueueSendFromISR(s_diagnosticRxQueue, &item, &higherPriorityTaskWoken) != pdPASS)
            {
                s_diagnosticRxOverflow = true;
            }
        }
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
                                CAN_RESPONSE_MB,
                                FLEXCAN_RX_MB_STD_MASK(CAN_RESPONSE_ID, 1U, 1U));

    if (mode == kCanModeFd_c)
    {
        FLEXCAN_SetFDRxMbConfig(CAN0, CAN_RESPONSE_MB, &rxConfig, true);
    }
    else
    {
        FLEXCAN_SetRxMbConfig(CAN0, CAN_RESPONSE_MB, &rxConfig, true);
    }
}

static void CAN_ConfigureDiagnosticMailbox(canMode_t mode)
{
    flexcan_rx_mb_config_t rxConfig = {0};

    rxConfig.format = kFLEXCAN_FrameFormatStandard;
    rxConfig.type = kFLEXCAN_FrameTypeData;
    FLEXCAN_SetRxIndividualMask(CAN0,
                                CAN_DIAGNOSTIC_CONNECT_MB,
                                FLEXCAN_RX_MB_STD_MASK(CAN_DIAGNOSTIC_CONNECT_ID_MASK, 1U, 1U));
    rxConfig.id = FLEXCAN_ID_STD(CAN_DIAGNOSTIC_CONNECT_BASE_ID);

    if (mode == kCanModeFd_c)
    {
        FLEXCAN_SetFDRxMbConfig(CAN0, CAN_DIAGNOSTIC_CONNECT_MB, &rxConfig, true);
    }
    else
    {
        FLEXCAN_SetRxMbConfig(CAN0, CAN_DIAGNOSTIC_CONNECT_MB, &rxConfig, true);
    }

    rxConfig.id = FLEXCAN_ID_STD(CAN_DIAGNOSTIC_DATA_ID);
    FLEXCAN_SetRxIndividualMask(CAN0,
                                CAN_DIAGNOSTIC_DATA_MB,
                                FLEXCAN_RX_MB_STD_MASK(CAN_DIAGNOSTIC_DATA_ID_MASK, 1U, 1U));
    if (mode == kCanModeFd_c)
    {
        FLEXCAN_SetFDRxMbConfig(CAN0, CAN_DIAGNOSTIC_DATA_MB, &rxConfig, true);
    }
    else
    {
        FLEXCAN_SetRxMbConfig(CAN0, CAN_DIAGNOSTIC_DATA_MB, &rxConfig, true);
    }
}

static status_t CAN_Configure(canMode_t mode)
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
        FLEXCAN_SetTxMbConfig(CAN0, CAN_BOOT_FRAME_MB, true);
        CAN_ConfigureResponseMailbox(mode);
        CAN_ConfigureDiagnosticMailbox(mode);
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
        FLEXCAN_SetFDTxMbConfig(CAN0, CAN_BOOT_FRAME_MB, true);
        CAN_ConfigureResponseMailbox(mode);
        CAN_ConfigureDiagnosticMailbox(mode);
    }
    else
    {
        return kStatus_InvalidArgument;
    }

    s_canInitialized = true;
    s_canMode = mode;
    return kStatus_Success;
}

static status_t CAN_TransmitClassicFrame(void)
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

    return FLEXCAN_WriteTxMb(CAN0, CAN_BOOT_FRAME_MB, &frame);
}

static status_t CAN_TransmitFdFrame(void)
{
    flexcan_fd_frame_t frame = {0};

    frame.id = FLEXCAN_ID_STD(CAN_BOOT_FRAME_ID);
    frame.format = kFLEXCAN_FrameFormatStandard;
    frame.type = kFLEXCAN_FrameTypeData;
    frame.length = CAN_FD_FRAME_DLC_64_BYTES;
    frame.brs = 1U;
    for (uint32_t i = 0U; i < CAN_FD_FRAME_WORD_COUNT; i++)
    {
        const uint32_t firstByte = 0xA0U + i * 4U;
        frame.dataWord[i] = (firstByte << 24U) | ((firstByte + 1U) << 16U) | ((firstByte + 2U) << 8U) |
                            (firstByte + 3U);
    }

    return FLEXCAN_WriteFDTxMb(CAN0, CAN_BOOT_FRAME_MB, &frame);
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

    result = CAN_Configure(mode);
    if (result != kStatus_Success)
    {
        return result;
    }

    if (mode == kCanModeClassic_c)
    {
        return CAN_TransmitClassicFrame();
    }

    return CAN_TransmitFdFrame();
}

status_t CAN_ConfigureForDiagnostics(void)
{
    status_t result;

    if (s_diagnosticRxQueue == NULL)
    {
        s_diagnosticRxQueue = xQueueCreate(CAN_DIAGNOSTIC_RX_QUEUE_DEPTH,
                                           sizeof(canDiagnosticRxItem_t));
        if (s_diagnosticRxQueue == NULL)
        {
            return kStatus_Fail;
        }
    }

    if (s_diagnosticMode && s_canInitialized && (s_canMode == kCanModeClassic_c))
    {
        return kStatus_Success;
    }

    if (s_canInitialized)
    {
        FLEXCAN_Deinit(CAN0);
        s_canInitialized = false;
    }

    result = CAN_Configure(kCanModeClassic_c);
    if (result == kStatus_Success)
    {
        s_diagnosticMode = true;
        s_diagnosticRxOverflow = false;
        (void)xQueueReset(s_diagnosticRxQueue);
        CAN_EnableDiagnosticRxInterrupt();
    }
    return result;
}

void CAN_ReleaseDiagnostics(void)
{
    s_diagnosticMode = false;
    NVIC_DisableIRQ(CAN0_IRQn);
    if (s_canInitialized)
    {
        const uint32_t mbMask = ((uint32_t)1U << CAN_DIAGNOSTIC_CONNECT_MB) |
                                ((uint32_t)1U << CAN_DIAGNOSTIC_DATA_MB);
        FLEXCAN_DisableMbInterrupts(CAN0, mbMask);
        FLEXCAN_ClearMbStatusFlags(CAN0, mbMask);
    }
    NVIC_ClearPendingIRQ(CAN0_IRQn);
}

status_t CAN_SendDiagnosticFrame(uint16_t identifier, uint8_t length, const uint8_t *data)
{
    flexcan_frame_t frame = {0};

    if (!s_canInitialized || !s_diagnosticMode || (s_canMode != kCanModeClassic_c) ||
        (identifier > 0x7FFU) || (length == 0U) || (length > CAN_CLASSIC_FRAME_LENGTH) ||
        (data == NULL))
    {
        return kStatus_InvalidArgument;
    }

    frame.id = FLEXCAN_ID_STD(identifier);
    frame.format = kFLEXCAN_FrameFormatStandard;
    frame.type = kFLEXCAN_FrameTypeData;
    frame.length = length;
    frame.dataByte0 = (length > 0U) ? data[0] : 0U;
    frame.dataByte1 = (length > 1U) ? data[1] : 0U;
    frame.dataByte2 = (length > 2U) ? data[2] : 0U;
    frame.dataByte3 = (length > 3U) ? data[3] : 0U;
    frame.dataByte4 = (length > 4U) ? data[4] : 0U;
    frame.dataByte5 = (length > 5U) ? data[5] : 0U;
    frame.dataByte6 = (length > 6U) ? data[6] : 0U;
    frame.dataByte7 = (length > 7U) ? data[7] : 0U;
    return FLEXCAN_WriteTxMb(CAN0, CAN_BOOT_FRAME_MB, &frame);
}

status_t CAN_WaitReadDiagnosticFrame(canRxFrame_t *frame, uint32_t timeoutMs, bool *hasFrame)
{
    canDiagnosticRxItem_t item;
    bool queueOverflow;

    if ((frame == NULL) || (hasFrame == NULL))
    {
        return kStatus_InvalidArgument;
    }

    *hasFrame = false;
    if (!s_canInitialized || !s_diagnosticMode || (s_canMode != kCanModeClassic_c))
    {
        return kStatus_Success;
    }

    taskENTER_CRITICAL();
    queueOverflow = s_diagnosticRxOverflow;
    s_diagnosticRxOverflow = false;
    taskEXIT_CRITICAL();
    if (queueOverflow)
    {
        return kStatus_Fail;
    }

    if (xQueueReceive(s_diagnosticRxQueue, &item, pdMS_TO_TICKS(timeoutMs)) != pdPASS)
    {
        status_t readStatus = CAN_ReadDiagnosticMailbox(&item, hasFrame);
        if (readStatus != kStatus_Success)
        {
            return readStatus;
        }
        if (!*hasFrame)
        {
            return kStatus_Success;
        }
    }

    frame->identifier = item.identifier;
    frame->length = item.length;
    frame->flags = item.flags;
    for (uint8_t i = 0U; i < item.length; i++)
    {
        frame->data[i] = item.data[i];
    }
    *hasFrame = true;
    return kStatus_Success;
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

    if (!s_canInitialized)
    {
        return kStatus_Fail;
    }

    if (s_canMode == kCanModeFd_c)
    {
        flexcan_fd_frame_t rxFrame = {0};

        result = FLEXCAN_ReadFDRxMb(CAN0, CAN_RESPONSE_MB, &rxFrame);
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

        result = FLEXCAN_ReadRxMb(CAN0, CAN_RESPONSE_MB, &rxFrame);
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

    FLEXCAN_ClearMbStatusFlags(CAN0, (uint32_t)1U << CAN_RESPONSE_MB);
    *hasFrame = true;
    return kStatus_Success;
}
