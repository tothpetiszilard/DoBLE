#include "kwp.h"
#include "kwp_cfg.h"

#include <assert.h>
#include <stddef.h>

static unsigned closeCount;
static uint8_t sentSid;
static uint8_t sentOption;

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
    return VWTP_OK;
}

static void StartEcuIdentification(void)
{
    const uint8_t request[] = {0x21U, 0x00U};
    uint8_t sessionReply[] = {0x00U, 0x02U, 0x50U, 0x89U};

    assert(Kwp_Init() == KWP_OK);
    assert(Kwp_Request(0x07U, request, sizeof(request)) == KWP_PENDING);
    Kwp_Process();
    Kwp_TxConfirmation(VWTP_OK); /* TP2.0 channel established */
    Kwp_Process();
    Kwp_TxConfirmation(VWTP_OK);
    Kwp_Receive(sessionReply, sizeof(sessionReply));
    Kwp_Process();
    assert(sentSid == 0x1AU && sentOption == 0x9BU);
    Kwp_TxConfirmation(VWTP_OK);
    closeCount = 0U;
}

static void TestPendingKeepsSessionOpen(uint8_t lengthHigh)
{
    const uint8_t request[] = {0x21U, 0x00U};
    uint8_t pending[] = {lengthHigh, 0x03U, 0x7FU, 0x1AU, 0x78U};
    uint8_t finalReply[2U + 0x30U] = {0x00U, 0x30U, 0x5AU, 0x9BU};

    StartEcuIdentification();
    for (unsigned tick = 1U; tick < KWP_TIMEOUT_5SECS; tick++)
    {
        Kwp_Tick();
    }

    Kwp_Receive(pending, sizeof(pending));
    Kwp_Process();
    Kwp_Tick(); /* The original response deadline would have expired here. */
    Kwp_Process();
    assert(closeCount == 0U);
    assert(sentSid == 0x1AU);

    Kwp_Receive(finalReply, sizeof(finalReply));
    Kwp_Process();
    assert(closeCount == 0U);
    assert(sentSid == 0x1AU);
    assert(Kwp_Request(0x07U, request, sizeof(request)) == KWP_OK);
    Kwp_Process();
    assert(sentSid == 0x21U);
    (void)Kwp_DeInit();
}

static void TestPendingWithTruncatedPayloadFails(uint8_t lengthHigh, uint8_t lengthLow)
{
    uint8_t pending[] = {lengthHigh, lengthLow, 0x7FU, 0x1AU, 0x78U};
    const uint8_t *response = NULL;
    uint16_t responseLength = 0U;

    StartEcuIdentification();
    Kwp_Receive(pending, sizeof(pending));
    Kwp_Process();
    assert(closeCount == 1U);
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_ERR);
    (void)Kwp_DeInit();
}

int main(void)
{
    TestPendingKeepsSessionOpen(0x00U);
    TestPendingKeepsSessionOpen(0x80U);
    TestPendingWithTruncatedPayloadFails(0x80U, 0x04U);
    TestPendingWithTruncatedPayloadFails(0x81U, 0x03U);
    return 0;
}
