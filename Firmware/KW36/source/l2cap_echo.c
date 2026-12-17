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
#define mDiagnosticResponseHeaderLength_c (10U)
#define mDiagnosticStatusInvalid_c    (1U)
#define mDiagnosticStatusBusy_c       (2U)
#define mDiagnosticStatusCan_c        (3U)
#define mDiagnosticStatusEcu_c        (4U)
#define mDiagnosticStatusTimeout_c    (5U)
#define mDiagnosticStatusStack_c      (6U)
#define mDiagnosticStatusMore_c       (7U)
#define mKwpRequestType_c             (0x03U)
#define mKwpResponseType_c            (0x83U)
#define mKwpVersion_c                 (1U)
#define mKwpRequestHeaderLength_c     (8U)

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
static uint8_t sDiagnosticRequestId = 0U;
/* Only used from the diagnostic callback, which runs in the DiagCore task */
static uint8_t sDiagnosticResponse[mDiagnosticResponseHeaderLength_c + DIAG_MAX_DATA_LEN];

static void L2capEcho_SendDiagnosticResult(deviceId_t deviceId,
                                           uint16_t channelId,
                                           uint8_t status,
                                           uint8_t ecuId,
                                           uint8_t requestId,
                                           const uint8_t *data,
                                           uint16_t dataLength,
                                           uint8_t *pBuffer)
{
    uint16_t length = 0U;

    pBuffer[0] = 'D';
    pBuffer[1] = 'B';
    pBuffer[2] = 'L';
    pBuffer[3] = 'E';
    pBuffer[4] = mKwpResponseType_c;
    pBuffer[5] = mKwpVersion_c;
    pBuffer[6] = status;
    pBuffer[7] = ecuId;
    pBuffer[8] = requestId;

    if (((status == 0U) || (status == mDiagnosticStatusMore_c)) &&
        (data != NULL) && (dataLength > 0U) && (dataLength <= DIAG_MAX_DATA_LEN))
    {
        length = dataLength;
        (void)memcpy(&pBuffer[mDiagnosticResponseHeaderLength_c], data, length);
    }
    else if ((status == 0U) || (status == mDiagnosticStatusMore_c))
    {
        pBuffer[6] = mDiagnosticStatusEcu_c;
    }
    pBuffer[9] = (uint8_t)length;

    L2capEcho_SendData(deviceId,
                      channelId,
                      pBuffer,
                      (uint16_t)(mDiagnosticResponseHeaderLength_c + length));
}

static void L2capEcho_SendDiagnosticError(deviceId_t deviceId,
                                          uint16_t channelId,
                                          uint8_t status,
                                          uint8_t ecuId,
                                          uint8_t requestId)
{
    uint8_t response[mDiagnosticResponseHeaderLength_c];

    L2capEcho_SendDiagnosticResult(deviceId, channelId, status, ecuId, requestId,
                                   NULL, 0U, response);
}

static void L2capEcho_DiagnosticCallback(uint8_t status,
                                         uint8_t ecuId,
                                         const uint8_t *data,
                                         uint16_t dataLength)
{
    deviceId_t deviceId;
    uint16_t channelId;
    uint8_t requestId;
    bool shouldSend;

    taskENTER_CRITICAL();
    shouldSend = sDiagnosticChannelOpen && sDiagnosticRequestPending;
    deviceId = sDiagnosticDeviceId;
    channelId = sDiagnosticChannelId;
    requestId = sDiagnosticRequestId;
    if (status != DIAG_STATUS_MORE)
    {
        sDiagnosticRequestPending = false;
    }
    taskEXIT_CRITICAL();

    if (shouldSend)
    {
        uint8_t responseStatus = mDiagnosticStatusEcu_c;

        if (status == DIAG_STATUS_OK)
        {
            responseStatus = 0U;
        }
        else if (status == DIAG_STATUS_MORE)
        {
            responseStatus = mDiagnosticStatusMore_c;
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
                                       requestId,
                                       data,
                                       dataLength,
                                       sDiagnosticResponse);
    }
}

static void L2capEcho_StartDiagnostic(deviceId_t deviceId,
                                      uint16_t channelId,
                                      uint8_t ecuId,
                                      const uint8_t *pKwpRequest,
                                      uint16_t kwpRequestLength)
{
    uint8_t immediateStatus;
    Diag_ReturnType result;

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
        sDiagnosticRequestId = pKwpRequest[0];
        sDiagnosticRequestPending = true;
        taskEXIT_CRITICAL();

        result = Diag_Request(ecuId, pKwpRequest, kwpRequestLength);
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

    L2capEcho_SendDiagnosticError(deviceId,
                                  channelId,
                                  immediateStatus,
                                  ecuId,
                                  pKwpRequest[0]);
}

static void L2capEcho_HandleKwpRequest(deviceId_t deviceId,
                                       uint16_t channelId,
                                       const uint8_t *pRequest,
                                       uint16_t packetLength)
{
    uint8_t ecuId = (packetLength > 6U) ? pRequest[6] : 0U;
    uint8_t requestLength = (packetLength > 7U) ? pRequest[7] : 0U;
    uint8_t sid = (packetLength > mKwpRequestHeaderLength_c) ? pRequest[mKwpRequestHeaderLength_c] : 0U;

    if ((packetLength < (mKwpRequestHeaderLength_c + 1U)) ||
        (pRequest[5] != mKwpVersion_c) ||
        (requestLength == 0U) ||
        (requestLength > DIAG_MAX_DATA_LEN) ||
        (packetLength != (uint16_t)(mKwpRequestHeaderLength_c + requestLength)))
    {
        L2capEcho_SendDiagnosticError(deviceId, channelId,
                                      mDiagnosticStatusInvalid_c, ecuId, sid);
        return;
    }

    L2capEcho_StartDiagnostic(deviceId, channelId, ecuId,
                              &pRequest[mKwpRequestHeaderLength_c], requestLength);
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
        (pPacket[4] == mKwpRequestType_c))
    {
        L2capEcho_HandleKwpRequest(deviceId, channelId, pPacket, packetLength);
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
