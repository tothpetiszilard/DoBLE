#include "kwp.h"
#include "kwp_cfg.h"

#include <assert.h>
#include <stddef.h>
#include <string.h>

static unsigned closeCount;
static uint8_t sentSid;
static uint8_t sentOption;
static unsigned sentCount;

VwTp_ReturnType VwTp_Connect(uint8_t ecuId)
{
    (void)ecuId;
    return VWTP_OK;
}

void VwTp_Disconnect(uint8_t chId)
{
    (void)chId;
    closeCount++;
}

VwTp_ReturnType VwTp_Send(uint8_t chId, const uint8_t *buffer, uint16_t len)
{
    (void)chId;
    assert(len >= 4U);
    sentSid = buffer[2];
    sentOption = buffer[3];
    sentCount++;
    return VWTP_OK;
}

static void StartRequest(uint8_t ecu, const uint8_t *request, uint16_t length)
{
    uint8_t sessionReply[] = {0x00U, 0x02U, 0x50U, 0x89U};

    assert(Kwp_Init() == KWP_OK);
    assert(Kwp_Request(ecu, request, length) == KWP_PENDING);
    Kwp_Process();
    Kwp_TxConfirmation(VWTP_OK); /* TP2.0 channel established */
    Kwp_Process();
    assert(sentSid == 0x10U && sentOption == 0x89U);
    Kwp_TxConfirmation(VWTP_OK);
    Kwp_Receive(sessionReply, sizeof(sessionReply));
    Kwp_Process();
    assert(sentSid == request[0]);
    assert(sentOption == request[1]);
    Kwp_TxConfirmation(VWTP_OK);
    closeCount = 0U;
}

static void TestPendingKeepsSessionOpen(uint8_t lengthHigh)
{
    const uint8_t request[] = {0x21U, 0x00U};
    uint8_t pending[] = {lengthHigh, 0x03U, 0x7FU, 0x21U, 0x78U};
    uint8_t finalReply[] = {0x00U, 0x02U, 0x61U, 0x00U};

    StartRequest(0x07U, request, sizeof(request));
    for (unsigned tick = 1U; tick < KWP_TIMEOUT_5SECS; tick++)
    {
        Kwp_Tick();
    }

    Kwp_Receive(pending, sizeof(pending));
    Kwp_Process();
    Kwp_Tick(); /* The original response deadline would have expired here. */
    Kwp_Process();
    assert(closeCount == 0U);
    assert(sentSid == 0x21U);

    Kwp_Receive(finalReply, sizeof(finalReply));
    Kwp_Process();
    assert(closeCount == 0U);
    assert(sentSid == 0x21U);
    assert(Kwp_Request(0x07U, request, sizeof(request)) == KWP_OK);
    Kwp_Process();
    assert(sentSid == 0x21U);
    (void)Kwp_DeInit();
}

static void TestPendingWithTruncatedPayloadFails(uint8_t lengthHigh, uint8_t lengthLow)
{
    const uint8_t request[] = {0x21U, 0x00U};
    uint8_t pending[] = {lengthHigh, lengthLow, 0x7FU, 0x21U, 0x78U};
    const uint8_t *response = NULL;
    uint16_t responseLength = 0U;

    StartRequest(0x07U, request, sizeof(request));
    Kwp_Receive(pending, sizeof(pending));
    Kwp_Process();
    assert(closeCount == 0U);
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_ERR);
    (void)Kwp_DeInit();
}

static void TestBcmIdentificationCaptureReplay(void)
{
    const uint8_t request[] = {0x1AU, 0x9BU};
    const uint8_t parentReply[] = {
        0x80U, 0x30U, 0x5AU, 0x9BU,
        0x33U, 0x43U, 0x30U, 0x39U, 0x33U, 0x37U, 0x30U, 0x34U,
        0x39U, 0x41U, 0x4AU, 0x20U, 0xB2U, 0x32U, 0x30U, 0x32U,
        0x10U, 0x00U, 0x00U, 0x00U, 0x00U, 0x06U, 0x46U, 0x22U,
        0x05U, 0x2CU, 0x42U, 0x6FU, 0x72U, 0x64U, 0x6EU, 0x65U,
        0x74U, 0x7AU, 0x2DU, 0x53U, 0x47U, 0x20U, 0x20U, 0x20U, 0x20U,
        0x20U, 0x48U, 0x35U, 0x34U, 0x20U
    };
    const uint8_t lateEmptyReply[] = {0x80U, 0x01U, 0x5AU};
    const uint8_t wiperReply[] = {
        0x80U, 0x30U, 0x5AU, 0x9BU,
        0x32U, 0x4BU, 0x31U, 0x39U, 0x35U, 0x35U, 0x31U, 0x31U,
        0x39U, 0x43U, 0x20U, 0x20U, 0xB0U, 0x35U, 0x30U, 0x31U,
        0x21U, 0x00U, 0x97U, 0x95U, 0x00U, 0x06U, 0x46U, 0x22U,
        0x05U, 0x2CU, 0x57U, 0x69U, 0x73U, 0x63U, 0x68U, 0x65U,
        0x72U, 0x20U, 0x20U, 0x30U, 0x36U, 0x30U, 0x33U, 0x30U, 0x38U,
        0x20U, 0x30U, 0x32U, 0x31U, 0x20U
    };
    const uint8_t *response = NULL;
    uint16_t responseLength = 0U;

    sentCount = 0U;
    StartRequest(0x20U, request, sizeof(request));
    assert(sentCount == 2U);
    assert(sentSid == 0x1AU && sentOption == 0x9BU);

    Kwp_Receive((uint8_t *)lateEmptyReply, sizeof(lateEmptyReply));
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_PENDING);
    Kwp_Receive((uint8_t *)parentReply, sizeof(parentReply));
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_OK);
    assert(responseLength == sizeof(parentReply) - 2U);
    assert(memcmp(response, parentReply + 2U, responseLength) == 0);

    Kwp_Receive((uint8_t *)wiperReply, sizeof(wiperReply));
    Kwp_Process();
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_PENDING);

    assert(Kwp_Request(0x20U, request, sizeof(request)) == KWP_OK);
    Kwp_Process();
    Kwp_TxConfirmation(KWP_TP_OK);
    Kwp_Receive((uint8_t *)parentReply, sizeof(parentReply));
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_OK);
    assert(responseLength == sizeof(parentReply) - 2U);
    assert(memcmp(response, parentReply + 2U, responseLength) == 0);
    assert(sentCount == 3U);
    (void)Kwp_DeInit();
}

int main(void)
{
    TestPendingKeepsSessionOpen(0x00U);
    TestPendingKeepsSessionOpen(0x80U);
    TestPendingWithTruncatedPayloadFails(0x80U, 0x04U);
    TestPendingWithTruncatedPayloadFails(0x81U, 0x03U);
    TestBcmIdentificationCaptureReplay();
    return 0;
}
