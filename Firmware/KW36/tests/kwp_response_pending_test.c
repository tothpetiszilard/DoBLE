#include "kwp.h"
#include "kwp_cfg.h"

#include <assert.h>
#include <stddef.h>
#include <stdio.h>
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
    const uint8_t *response = NULL;
    uint16_t responseLength = 0U;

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
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_OK);
    assert(responseLength == 2U && response[0] == 0x61U);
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
    const char *parts[] = {"3C0937049AJ ", "2K1955119C  ", "1K0955559AF "};
    const uint8_t *response = NULL;
    uint16_t responseLength = 0U;
    uint8_t message[256];
    unsigned size = 0U;
    unsigned records = 0U;
    unsigned separators = 0U;
    char line[512];
    FILE *capture = fopen("App/fixtures/BCM.asc", "r");

    assert(capture != NULL);
    sentCount = 0U;
    StartRequest(0x20U, request, sizeof(request));
    assert(sentCount == 2U);
    while (fgets(line, sizeof(line), capture) != NULL)
    {
        double timestamp;
        unsigned channel, canId, flags, brs, dlc, length;
        char direction[8];
        int offset = 0;
        if (sscanf(line, "%lf CANFD %u %7s %x %u %u %x %u %n",
                   &timestamp, &channel, direction, &canId, &flags, &brs, &dlc, &length, &offset) != 8 ||
            timestamp < 7.4 || timestamp > 9.0 || canId != 0x300U)
        {
            continue;
        }
        uint8_t frame[8];
        assert(length <= sizeof(frame));
        for (unsigned i = 0U; i < length; i++)
        {
            unsigned byte;
            int consumed;
            assert(sscanf(line + offset, "%x %n", &byte, &consumed) == 1);
            frame[i] = (uint8_t)byte;
            offset += consumed;
        }
        if (length == 0U || (frame[0] >> 4U) > 3U)
        {
            continue;
        }
        assert(size + length - 1U <= sizeof(message));
        memcpy(message + size, frame + 1U, length - 1U);
        size += length - 1U;
        if ((frame[0] & 0x10U) == 0U)
        {
            continue;
        }
        assert(size >= 3U);
        assert((((message[0] & 0x7FU) << 8U) | message[1]) == size - 2U);
        Kwp_Receive(message, (uint16_t)size);
        Kwp_ReturnType result = Kwp_GetResponse(&response, &responseLength);
        if (size == 3U)
        {
            assert(result == KWP_PENDING);
            separators++;
        }
        else
        {
            assert(records < 3U);
            assert(result == (records < 2U ? KWP_MORE : KWP_OK));
            assert(responseLength == 48U);
            assert(memcmp(response + 2U, parts[records], 12U) == 0);
            records++;
        }
        size = 0U;
    }
    assert(ferror(capture) == 0);
    assert(fclose(capture) == 0);
    assert(records == 3U && separators == 2U && size == 0U);
    assert(sentCount == 2U);
    (void)Kwp_DeInit();
}

static void TestIncompleteIdentificationSequenceTimesOut(void)
{
    const uint8_t request[] = {0x1AU, 0x9BU};
    uint8_t parent[] = {0x80U, 0x02U, 0x5AU, 0x9BU};
    const uint8_t *response = NULL;
    uint16_t length = 0U;

    StartRequest(0x20U, request, sizeof(request));
    Kwp_Receive(parent, sizeof(parent));
    assert(Kwp_GetResponse(&response, &length) == KWP_MORE);
    for (unsigned tick = 0U; tick < KWP_TIMEOUT_5SECS; tick++)
    {
        Kwp_Tick();
    }
    Kwp_Process();
    assert(Kwp_GetResponse(&response, &length) == KWP_ERR);
    (void)Kwp_DeInit();
}

static void TestIdentificationSeparatorsAndLateRecords(void)
{
    const uint8_t request[] = {0x1AU, 0x9BU};
    const uint8_t measurement[] = {0x21U, 0x01U};
    uint8_t first[] = {0x80U, 0x02U, 0x5AU, 0x9BU};
    uint8_t separator[] = {0x80U, 0x01U, 0x5AU};
    uint8_t last[] = {0x00U, 0x02U, 0x5AU, 0x9BU};
    uint8_t value[] = {0x00U, 0x02U, 0x61U, 0x01U};
    const uint8_t *response = NULL;
    uint16_t length = 0U;

    StartRequest(0x20U, request, sizeof(request));
    Kwp_Receive(first, sizeof(first));
    assert(Kwp_GetResponse(&response, &length) == KWP_MORE);
    for (unsigned tick = 1U; tick < KWP_TIMEOUT_5SECS; tick++)
    {
        Kwp_Tick();
    }
    Kwp_Receive(separator, sizeof(separator));
    Kwp_Tick();
    Kwp_Process();
    assert(closeCount == 0U);
    assert(Kwp_GetResponse(&response, &length) == KWP_PENDING);
    Kwp_Receive(last, sizeof(last));
    assert(Kwp_GetResponse(&response, &length) == KWP_OK);

    assert(Kwp_Request(0x20U, measurement, sizeof(measurement)) == KWP_OK);
    Kwp_Process();
    Kwp_TxConfirmation(VWTP_OK);
    Kwp_Receive(last, sizeof(last));
    assert(Kwp_GetResponse(&response, &length) == KWP_PENDING);
    Kwp_Receive(value, sizeof(value));
    assert(Kwp_GetResponse(&response, &length) == KWP_OK);
    assert(length == 2U && response[0] == 0x61U);
    (void)Kwp_DeInit();
}

static void TestEspIdentificationCaptureReplay(void)
{
    const uint8_t request[] = {0x1AU, 0x9BU};
    const uint8_t *response = NULL;
    uint16_t responseLength = 0U;
    uint8_t message[256];
    unsigned size = 0U;
    unsigned pendingCount = 0U;
    unsigned records = 0U;
    char line[512];
    FILE *capture = fopen("App/fixtures/ESP.asc", "r");

    assert(capture != NULL);
    sentCount = 0U;
    StartRequest(0x03U, request, sizeof(request));
    assert(sentCount == 2U);

    /* A 5A continuation without a preceding 80-flagged 5A 9B must be ignored. */
    uint8_t strayContinuation[] = {0x00U, 0x0DU, 0x5AU, 'T', ' ', 'M', 'K', '6', '0', ' ', ' ', ' ', ' ', ' ', ' '};
    Kwp_Receive(strayContinuation, sizeof(strayContinuation));
    assert(Kwp_GetResponse(&response, &responseLength) == KWP_PENDING);

    while (fgets(line, sizeof(line), capture) != NULL)
    {
        double timestamp;
        unsigned channel, canId, flags, brs, dlc, length;
        char direction[8];
        int offset = 0;
        if (sscanf(line, "%lf CANFD %u %7s %x %u %u %x %u %n",
                   &timestamp, &channel, direction, &canId, &flags, &brs, &dlc, &length, &offset) != 8 ||
            timestamp < 10.12 || timestamp > 10.60 || canId != 0x300U)
        {
            continue;
        }
        uint8_t frame[8];
        assert(length <= sizeof(frame));
        for (unsigned i = 0U; i < length; i++)
        {
            unsigned byte;
            int consumed;
            assert(sscanf(line + offset, "%x %n", &byte, &consumed) == 1);
            frame[i] = (uint8_t)byte;
            offset += consumed;
        }
        if (length == 0U || (frame[0] >> 4U) > 3U)
        {
            continue;
        }
        assert(size + length - 1U <= sizeof(message));
        memcpy(message + size, frame + 1U, length - 1U);
        size += length - 1U;
        if ((frame[0] & 0x10U) == 0U)
        {
            continue;
        }
        assert(size >= 3U);
        assert((((message[0] & 0x7FU) << 8U) | message[1]) == size - 2U);
        Kwp_Receive(message, (uint16_t)size);
        Kwp_ReturnType result = Kwp_GetResponse(&response, &responseLength);
        if (size == 5U && message[2] == 0x7FU && message[3] == 0x1AU && message[4] == 0x78U)
        {
            assert(result == KWP_PENDING);
            pendingCount++;
        }
        else if (records == 0U)
        {
            assert(result == KWP_MORE);
            assert(responseLength == 36U);
            assert(memcmp(response + 2U, "1K0907379AC ", 12U) == 0);
            records++;
        }
        else
        {
            assert(records == 1U);
            assert(result == KWP_OK);
            assert(responseLength == 13U);
            assert(response[0] == 0x5AU);
            assert(memcmp(response + 1U, "T MK60      ", 12U) == 0);
            records++;
        }
        size = 0U;
    }
    assert(ferror(capture) == 0);
    assert(fclose(capture) == 0);
    assert(pendingCount == 3U && records == 2U && size == 0U);
    assert(sentCount == 2U);
    (void)Kwp_DeInit();
}

int main(void)
{
    TestPendingKeepsSessionOpen(0x00U);
    TestPendingKeepsSessionOpen(0x80U);
    TestPendingWithTruncatedPayloadFails(0x80U, 0x04U);
    TestPendingWithTruncatedPayloadFails(0x81U, 0x03U);
    TestBcmIdentificationCaptureReplay();
    TestEspIdentificationCaptureReplay();
    TestIncompleteIdentificationSequenceTimesOut();
    TestIdentificationSeparatorsAndLateRecords();
    return 0;
}
