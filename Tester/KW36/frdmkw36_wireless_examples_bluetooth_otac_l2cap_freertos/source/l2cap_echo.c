#include "l2cap_echo.h"

#include "ApplMain.h"
#include "Panic.h"

#define mL2capEchoPsm_c              (0x004FU)
#define mL2capEchoMaxSduLength_c     (512U)
#define mL2capEchoInitialCredits_c   (64U)

static void L2capEcho_DataCallback(deviceId_t deviceId,
                                   uint16_t channelId,
                                   uint8_t *pPacket,
                                   uint16_t packetLength)
{
    bleResult_t result = L2ca_SendLeCbData(deviceId, channelId, pPacket, packetLength);

    if (result != gBleSuccess_c)
    {
        panic(0, 0, (uint32_t)result, 0);
    }
}

static void L2capEcho_ControlCallback(l2capControlMessage_t *pMessage)
{
    bleResult_t result;

    switch (pMessage->messageType)
    {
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

bleResult_t L2capEcho_Config(void)
{
    bleResult_t result = L2ca_RegisterLePsm(mL2capEchoPsm_c, mL2capEchoMaxSduLength_c);

    if (result != gBleSuccess_c)
    {
        return result;
    }

    return App_RegisterLeCbCallbacks(L2capEcho_DataCallback, L2capEcho_ControlCallback);
}
