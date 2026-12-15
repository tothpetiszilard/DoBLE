#include "l2cap_echo.h"

#include "ApplMain.h"
#include "can_boot_frame.h"
#include "diagcore.h"
#include "Panic.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <string.h>

#define mL2capEchoPsm_c              (0x004FU)
#define mL2capEchoMaxSduLength_c     (512U)
#define mL2capEchoInitialCredits_c   (64U)
#define mHandshakeRequestLength_c    (11U)
#define mHandshakeResponseLength_c   (17U)
#define mHandshakeRequestType_c      (0x01U)
#define mHandshakeResponseType_c     (0x81U)
#define mHandshakeProtocolMajor_c    (1U)
#define mHandshakeProtocolMinor_c    (0U)
#define mHandshakeClientMacOS_c      (1U)
#define mHandshakeDeviceKw36_c       (1U)
#define mHandshakeFirmwareMajor_c    (0U)
#define mHandshakeFirmwareMinor_c    (1U)
#define mHandshakeFirmwarePatch_c    (0U)
#define mHandshakeCapabilityCan_c    (0x01U)
#define mHandshakeCapabilityCanFd_c  (0x02U)
#define mHandshakeStatusOk_c         (0U)
#define mHandshakeStatusProtocol_c   (1U)
#define mHandshakeStatusClient_c     (2U)
#define mCanModeCommandVersion_c     (0x01U)
#define mCanModeCommandLength_c      (5U)
#define mCanModeResponseLength_c     (6U)
#define mCanReadResponseCommand_c    (0x02U)
#define mCanReadResponseHeaderLength_c (12U)
#define mCanReadResponseStatusNone_c (0U)
#define mCanReadResponseStatusFrame_c (1U)
#define mCanReadResponseStatusError_c (2U)
#define mDiagnosticRequestType_c      (0x02U)
#define mDiagnosticResponseType_c     (0x82U)
#define mDiagnosticVersion_c          (1U)
#define mDiagnosticRequestLength_c    (8U)
#define mDiagnosticResponseHeaderLength_c (10U)
#define mDiagnosticDataLength_c       (12U)
#define mDiagnosticStatusInvalid_c    (1U)
#define mDiagnosticStatusBusy_c       (2U)
#define mDiagnosticStatusCan_c        (3U)
#define mDiagnosticStatusEcu_c        (4U)
#define mDiagnosticStatusTimeout_c    (5U)
#define mDiagnosticStatusStack_c      (6U)

static void L2capEcho_SendData(deviceId_t deviceId,
                               uint16_t channelId,
                               const uint8_t *pPacket,
                               uint16_t packetLength)
{
    bleResult_t result = L2ca_SendLeCbData(deviceId, channelId, pPacket, packetLength);

    if (result != gBleSuccess_c)
    {
        panic(0, 0, (uint32_t)result, 0);
    }
}

static deviceId_t sDiagnosticDeviceId = gInvalidDeviceId_c;
static uint16_t sDiagnosticChannelId = gL2capCidNotApplicable_c;
static bool sDiagnosticChannelOpen = false;
static bool sDiagnosticRequestPending = false;

static void L2capEcho_SendDiagnosticResult(deviceId_t deviceId,
                                           uint16_t channelId,
                                           uint8_t status,
                                           uint8_t ecuId,
                                           uint8_t did,
                                           const uint8_t *data,
                                           uint8_t dataLength)
{
    uint8_t response[mDiagnosticResponseHeaderLength_c + mDiagnosticDataLength_c] = {
        'D', 'B', 'L', 'E', mDiagnosticResponseType_c, mDiagnosticVersion_c,
        status, ecuId, did, 0U
    };

    if (status == DIAG_STATUS_OK)
    {
        if ((data != NULL) && (dataLength == mDiagnosticDataLength_c))
        {
            response[9] = dataLength;
            (void)memcpy(&response[mDiagnosticResponseHeaderLength_c], data, dataLength);
        }
        else
        {
            response[6] = mDiagnosticStatusEcu_c;
        }
    }

    L2capEcho_SendData(deviceId,
                      channelId,
                      response,
                      (uint16_t)(mDiagnosticResponseHeaderLength_c + response[9]));
}

static void L2capEcho_DiagnosticCallback(uint8_t status,
                                         uint8_t ecuId,
                                         uint8_t did,
                                         const uint8_t *data,
                                         uint8_t dataLength)
{
    deviceId_t deviceId;
    uint16_t channelId;
    bool shouldSend;

    taskENTER_CRITICAL();
    shouldSend = sDiagnosticChannelOpen && sDiagnosticRequestPending;
    deviceId = sDiagnosticDeviceId;
    channelId = sDiagnosticChannelId;
    sDiagnosticRequestPending = false;
    taskEXIT_CRITICAL();

    if (shouldSend)
    {
        uint8_t responseStatus = mDiagnosticStatusEcu_c;

        if (status == DIAG_STATUS_OK)
        {
            responseStatus = 0U;
        }
        else if (status == DIAG_STATUS_CAN)
        {
            responseStatus = mDiagnosticStatusCan_c;
        }
        else if (status == DIAG_STATUS_TIMEOUT)
        {
            responseStatus = mDiagnosticStatusTimeout_c;
        }

        L2capEcho_SendDiagnosticResult(deviceId,
                                       channelId,
                                       responseStatus,
                                       ecuId,
                                       did,
                                       data,
                                       dataLength);
    }
}

static void L2capEcho_HandleDiagnostic(deviceId_t deviceId,
                                       uint16_t channelId,
                                       const uint8_t *pRequest,
                                       uint16_t packetLength)
{
    uint8_t ecuId = (packetLength > 6U) ? pRequest[6] : 0U;
    uint8_t did = (packetLength > 7U) ? pRequest[7] : 0U;
    uint8_t immediateStatus = mDiagnosticStatusInvalid_c;
    Diag_ReturnType result;

    if ((packetLength != mDiagnosticRequestLength_c) ||
        (pRequest[5] != mDiagnosticVersion_c))
    {
        L2capEcho_SendDiagnosticResult(deviceId,
                                       channelId,
                                       immediateStatus,
                                       ecuId,
                                       did,
                                       NULL,
                                       0U);
        return;
    }

    taskENTER_CRITICAL();
    if (!sDiagnosticChannelOpen || sDiagnosticRequestPending)
    {
        taskEXIT_CRITICAL();
        immediateStatus = mDiagnosticStatusBusy_c;
    }
    else
    {
        sDiagnosticDeviceId = deviceId;
        sDiagnosticChannelId = channelId;
        sDiagnosticRequestPending = true;
        taskEXIT_CRITICAL();

        result = Diag_ReqDid(ecuId, did);
        if (result == DIAG_OK)
        {
            return;
        }

        taskENTER_CRITICAL();
        sDiagnosticRequestPending = false;
        taskEXIT_CRITICAL();
        if (result == DIAG_BUSY)
        {
            immediateStatus = mDiagnosticStatusBusy_c;
        }
        else if (result == DIAG_CAN_ERROR)
        {
            immediateStatus = mDiagnosticStatusCan_c;
        }
        else if (result == DIAG_ERR)
        {
            immediateStatus = mDiagnosticStatusStack_c;
        }
        else
        {
            immediateStatus = mDiagnosticStatusEcu_c;
        }
    }

    L2capEcho_SendDiagnosticResult(deviceId,
                                   channelId,
                                   immediateStatus,
                                   ecuId,
                                   did,
                                   NULL,
                                   0U);
}

static void L2capEcho_HandleHandshake(deviceId_t deviceId,
                                      uint16_t channelId,
                                      const uint8_t *pRequest)
{
    uint8_t response[mHandshakeResponseLength_c] = {
        'D', 'B', 'L', 'E', mHandshakeResponseType_c,
        mHandshakeProtocolMajor_c, mHandshakeProtocolMinor_c,
        pRequest[7], pRequest[8], pRequest[9], pRequest[10],
        mHandshakeDeviceKw36_c,
        mHandshakeFirmwareMajor_c, mHandshakeFirmwareMinor_c, mHandshakeFirmwarePatch_c,
        mHandshakeCapabilityCan_c | mHandshakeCapabilityCanFd_c,
        mHandshakeStatusOk_c
    };

    if ((pRequest[5] != mHandshakeProtocolMajor_c) ||
        (pRequest[6] != mHandshakeProtocolMinor_c))
    {
        response[16] = mHandshakeStatusProtocol_c;
    }
    else if (pRequest[10] != mHandshakeClientMacOS_c)
    {
        response[16] = mHandshakeStatusClient_c;
    }

    L2capEcho_SendData(deviceId, channelId, response, sizeof(response));
}

static void L2capEcho_DataCallback(deviceId_t deviceId,
                                   uint16_t channelId,
                                   uint8_t *pPacket,
                                   uint16_t packetLength)
{
    if ((packetLength >= 5U) &&
        (pPacket[0] == 'D') &&
        (pPacket[1] == 'B') &&
        (pPacket[2] == 'L') &&
        (pPacket[3] == 'E') &&
        (pPacket[4] == mHandshakeRequestType_c))
    {
        if (packetLength == mHandshakeRequestLength_c)
        {
            L2capEcho_HandleHandshake(deviceId, channelId, pPacket);
        }
        return;
    }

    if ((packetLength >= 5U) &&
        (pPacket[0] == 'D') &&
        (pPacket[1] == 'B') &&
        (pPacket[2] == 'L') &&
        (pPacket[3] == 'E') &&
        (pPacket[4] == mDiagnosticRequestType_c))
    {
        L2capEcho_HandleDiagnostic(deviceId, channelId, pPacket, packetLength);
        return;
    }

    if ((packetLength == mCanModeCommandLength_c) &&
        (pPacket[0] == 'C') &&
        (pPacket[1] == 'A') &&
        (pPacket[2] == 'N') &&
        (pPacket[4] == mCanReadResponseCommand_c))
    {
        uint8_t response[mCanReadResponseHeaderLength_c + CAN_RX_DATA_MAX] = {
            'C', 'A', 'N', mCanModeCommandVersion_c, mCanReadResponseCommand_c, mCanReadResponseStatusNone_c,
            0U, 0U, 0U, 0U, 0U, 0U};
        canRxFrame_t frame = {0};
        bool hasFrame = false;
        status_t status;
        uint16_t responseLength = mCanReadResponseHeaderLength_c;

        if (pPacket[3] != mCanModeCommandVersion_c)
        {
            response[5] = mCanReadResponseStatusError_c;
        }
        else
        {
            status = CAN_TryReadResponse(&frame, &hasFrame);
            if (status != kStatus_Success)
            {
                response[5] = mCanReadResponseStatusError_c;
            }
            else if (hasFrame)
            {
                response[5] = mCanReadResponseStatusFrame_c;
                response[6] = frame.flags;
                response[7] = frame.length;
                response[8] = (uint8_t)(frame.identifier >> 24U);
                response[9] = (uint8_t)(frame.identifier >> 16U);
                response[10] = (uint8_t)(frame.identifier >> 8U);
                response[11] = (uint8_t)frame.identifier;
                (void)memcpy(&response[mCanReadResponseHeaderLength_c], frame.data, frame.length);
                responseLength += frame.length;
            }
        }

        L2capEcho_SendData(deviceId, channelId, response, responseLength);
        return;
    }

    if ((packetLength == mCanModeCommandLength_c) &&
        (pPacket[0] == 'C') &&
        (pPacket[1] == 'A') &&
        (pPacket[2] == 'N'))
    {
        uint8_t response[mCanModeResponseLength_c] = {'C', 'A', 'N', mCanModeCommandVersion_c, pPacket[4], 0U};

        if ((pPacket[3] != mCanModeCommandVersion_c) || (pPacket[4] > (uint8_t)kCanModeFd_c))
        {
            response[5] = 1U;
        }
        else if (CAN_SetModeAndTransmit((canMode_t)pPacket[4]) != kStatus_Success)
        {
            response[5] = 2U;
        }

        L2capEcho_SendData(deviceId, channelId, response, sizeof(response));
        return;
    }
}

static void L2capEcho_ControlCallback(l2capControlMessage_t *pMessage)
{
    bleResult_t result;

    switch (pMessage->messageType)
    {
        case gL2ca_LePsmConnectionComplete_c:
        {
            l2caLeCbConnectionComplete_t *pConnection = &pMessage->messageData.connectionComplete;

            if (pConnection->result == gSuccessful_c)
            {
                taskENTER_CRITICAL();
                sDiagnosticDeviceId = pConnection->deviceId;
                sDiagnosticChannelId = pConnection->cId;
                sDiagnosticChannelOpen = true;
                taskEXIT_CRITICAL();
            }
            break;
        }

        case gL2ca_LePsmDisconnectNotification_c:
            L2capEcho_Disconnect();
            break;

        case gL2ca_LePsmConnectRequest_c:
        {
            l2caLeCbConnectionRequest_t *pRequest = &pMessage->messageData.connectionRequest;

            result = L2ca_ConnectLePsm(pRequest->lePsm,
                                       pRequest->deviceId,
                                       mL2capEchoInitialCredits_c);
            if (result != gBleSuccess_c)
            {
                panic(0, 0, (uint32_t)result, 0);
            }
            break;
        }

        case gL2ca_NoPeerCredits_c:
        {
            l2caLeCbNoPeerCredits_t *pCredits = &pMessage->messageData.noPeerCredits;

            result = L2ca_SendLeCredit(pCredits->deviceId,
                                       pCredits->cId,
                                       mL2capEchoInitialCredits_c);
            if (result != gBleSuccess_c)
            {
                panic(0, 0, (uint32_t)result, 0);
            }
            break;
        }

        case gL2ca_Error_c:
            panic(0, 0, (uint32_t)pMessage->messageData.error.result, 0);
            break;

        default:
            break;
    }
}

void L2capEcho_Disconnect(void)
{
    taskENTER_CRITICAL();
    sDiagnosticChannelOpen = false;
    sDiagnosticRequestPending = false;
    sDiagnosticDeviceId = gInvalidDeviceId_c;
    sDiagnosticChannelId = gL2capCidNotApplicable_c;
    taskEXIT_CRITICAL();

    (void)Diag_DeInit();
}

bleResult_t L2capEcho_Config(void)
{
    bleResult_t result = L2ca_RegisterLePsm(mL2capEchoPsm_c, mL2capEchoMaxSduLength_c);

    if (result != gBleSuccess_c)
    {
        return result;
    }

    result = Diag_Init(L2capEcho_DiagnosticCallback);
    if (result != DIAG_OK)
    {
        return gBleUnexpectedError_c;
    }

    return App_RegisterLeCbCallbacks(L2capEcho_DataCallback, L2capEcho_ControlCallback);
}
