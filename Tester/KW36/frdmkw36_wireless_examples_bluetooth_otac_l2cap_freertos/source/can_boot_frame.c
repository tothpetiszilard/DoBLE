#include "can_boot_frame.h"

#include "clock_config.h"
#include "fsl_clock.h"
#include "fsl_flexcan.h"

#define CAN_BOOT_FRAME_ID 0x321U
#define CAN_BOOT_FRAME_MB 0U
#define CAN_CLASSIC_FRAME_LENGTH 8U
#define CAN_CLASSIC_BITRATE 500000U
#define CAN_CLASSIC_TQ_COUNT 16U
#define CAN_CLASSIC_PROPSEG 4U
#define CAN_CLASSIC_PHASE_SEG1 7U
#define CAN_CLASSIC_PHASE_SEG2 1U
#define CAN_CLASSIC_RJW 1U
#define CAN_FD_NOMINAL_BITRATE 500000U
#define CAN_FD_DATA_BITRATE 2000000U
#define CAN_FD_DATA_TQ_COUNT 8U
#define CAN_FD_DATA_PHASE_SEG1 4U
#define CAN_FD_DATA_PHASE_SEG2 1U
#define CAN_FD_DATA_PROP_SEG 0U
#define CAN_FD_DATA_RJW 1U
#define CAN_FD_FRAME_DLC_64_BYTES 15U
#define CAN_FD_FRAME_WORD_COUNT 16U
#define CAN_SOURCE_CLOCK_HZ (CLOCK_GetFreq(kCLOCK_Osc0ErClk) / 2U)

static bool s_canInitialized = false;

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

    timingConfig->fphaseSeg1 = CAN_FD_DATA_PHASE_SEG1;
    timingConfig->fphaseSeg2 = CAN_FD_DATA_PHASE_SEG2;
    timingConfig->fpropSeg = CAN_FD_DATA_PROP_SEG;
    timingConfig->frJumpwidth = CAN_FD_DATA_RJW;

    return true;
}

static status_t CAN_Configure(canMode_t mode)
{
    flexcan_config_t config;
    flexcan_timing_config_t timingConfig = {0};
    const uint32_t sourceClockHz = CAN_SOURCE_CLOCK_HZ;

    FLEXCAN_GetDefaultConfig(&config);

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
    }
    else if (mode == kCanModeFd_c)
    {
        config.baudRate = CAN_FD_NOMINAL_BITRATE;
        config.baudRateFD = CAN_FD_DATA_BITRATE;
        if (!FLEXCAN_FDCalculateImprovedTimingValues(config.baudRate,
                                                     config.baudRateFD,
                                                     sourceClockHz,
                                                     &timingConfig))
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
    }
    else
    {
        return kStatus_InvalidArgument;
    }

    s_canInitialized = true;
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
