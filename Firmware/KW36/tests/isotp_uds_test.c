#include "isotp.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct
{
    uint32_t canId;
    uint8_t length;
    uint8_t flags;
    uint8_t data[ISOTP_FD_FRAME_SIZE];
} MockCanFrame;

#define MAX_MOCK_TX_FRAMES (64U)

static MockCanFrame s_txFrames[MAX_MOCK_TX_FRAMES];
static unsigned s_txCount = 0U;
static unsigned s_busyOnCall = 0U;
static unsigned s_txCallNum = 0U;

static void ResetMock(void)
{
    memset(s_txFrames, 0, sizeof(s_txFrames));
    s_txCount = 0U;
    s_busyOnCall = 0U;
    s_txCallNum = 0U;
}

static IsoTp_TxStatusType MockSendFrame(uint32_t canId,
                                        uint8_t length,
                                        const uint8_t *data,
                                        uint8_t flags)
{
    s_txCallNum++;
    if ((s_busyOnCall != 0U) && (s_txCallNum == s_busyOnCall))
    {
        return ISOTP_TX_BUSY;
    }

    assert(s_txCount < MAX_MOCK_TX_FRAMES);
    assert(length <= ISOTP_FD_FRAME_SIZE);
    s_txFrames[s_txCount].canId = canId;
    s_txFrames[s_txCount].length = length;
    s_txFrames[s_txCount].flags = flags;
    memcpy(s_txFrames[s_txCount].data, data, length);
    s_txCount++;
    return ISOTP_TX_OK;
}

static void TestConfigValidation(void)
{
    const uint8_t req[] = {0x22U, 0xF1U, 0x90U};
    IsoTp_ConfigType cfg = {
        .txCanId = 0x7E0U,
        .rxCanId = 0x7E8U,
        .frameSize = ISOTP_CLASSIC_FRAME_SIZE,
        .isFd = false,
        .brs = true,
        .extId = false,
    };

    IsoTp_Init(MockSendFrame);

    /* CAN 2.0 with BRS must be rejected */
    assert(!IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));

    /* Invalid frame size must be rejected */
    cfg.brs = false;
    cfg.frameSize = 16U;
    assert(!IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));

    /* Standard ID > 0x7FF must be rejected */
    cfg.frameSize = ISOTP_CLASSIC_FRAME_SIZE;
    cfg.txCanId = 0x800U;
    assert(!IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));
}

static void TestClassicCan20SingleAndMultiFrame(void)
{
    const uint8_t reqSf[] = {0x22U, 0xF1U, 0x90U};
    const uint8_t respSf[] = {0x04U, 0x62U, 0xF1U, 0x90U, 0xAAU, 0x55U, 0x55U, 0x55U};
    const uint8_t *resp = NULL;
    uint16_t respLen = 0U;
    IsoTp_ConfigType cfg = {
        .txCanId = 0x7E0U,
        .rxCanId = 0x7E8U,
        .frameSize = ISOTP_CLASSIC_FRAME_SIZE,
        .isFd = false,
        .brs = false,
        .extId = false,
    };

    ResetMock();
    IsoTp_Init(MockSendFrame);
    assert(IsoTp_StartUdsRequest(&cfg, reqSf, sizeof(reqSf)));
    IsoTp_Process();

    /* Expect single 8-byte padded Classic CAN frame */
    assert(s_txCount == 1U);
    assert(s_txFrames[0].canId == 0x7E0U);
    assert(s_txFrames[0].length == 8U);
    assert(s_txFrames[0].flags == 0U);
    assert(s_txFrames[0].data[0] == 0x03U);
    assert(s_txFrames[0].data[1] == 0x22U);
    assert(s_txFrames[0].data[2] == 0xF1U);
    assert(s_txFrames[0].data[3] == 0x90U);
    assert(s_txFrames[0].data[4] == ISOTP_PADDING_BYTE);
    assert(s_txFrames[0].data[7] == ISOTP_PADDING_BYTE);

    /* Unrelated CAN ID must be ignored */
    IsoTp_Receive(0x7E9U, sizeof(respSf), respSf, 0U);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_PENDING);

    /* Deliver matching SF response */
    IsoTp_Receive(0x7E8U, sizeof(respSf), respSf, 0U);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_OK);
    assert(respLen == 4U);
    assert(memcmp(resp, &respSf[1], 4U) == 0);

    /* Multi-frame TX (10 bytes) + Multi-frame RX (120 bytes -> SN wraps past 0xF to 0x0) */
    uint8_t reqMf[10] = {0x2EU, 0xF1U, 0x90U, 1U, 2U, 3U, 4U, 5U, 6U, 7U};
    uint8_t fcCts[8] = {0x30U, 0x00U, 0x00U, 0x55U, 0x55U, 0x55U, 0x55U, 0x55U};

    ResetMock();
    assert(IsoTp_StartUdsRequest(&cfg, reqMf, sizeof(reqMf)));
    IsoTp_Process();
    assert(s_txCount == 1U);
    assert(s_txFrames[0].length == 8U);
    assert(s_txFrames[0].data[0] == 0x10U);
    assert(s_txFrames[0].data[1] == 0x0AU);
    assert(memcmp(&s_txFrames[0].data[2], reqMf, 6U) == 0);

    IsoTp_Receive(0x7E8U, sizeof(fcCts), fcCts, 0U);
    IsoTp_Process();
    assert(s_txCount == 2U);
    assert(s_txFrames[1].length == 8U);
    assert(s_txFrames[1].data[0] == 0x21U);
    assert(memcmp(&s_txFrames[1].data[1], &reqMf[6], 4U) == 0);
    assert(s_txFrames[1].data[5] == ISOTP_PADDING_BYTE);
    assert(s_txFrames[1].data[7] == ISOTP_PADDING_BYTE);

    /* Multi-frame RX of 120 bytes (6 in FF + 17 CFs -> SN 1..15, 0, 1) */
    uint8_t expectedRx[120];
    expectedRx[0] = 0x6EU;
    for (unsigned i = 1U; i < sizeof(expectedRx); i++)
    {
        expectedRx[i] = (uint8_t)i;
    }

    uint8_t ff[8] = {0x10U, 120U};
    memcpy(&ff[2], expectedRx, 6U);
    IsoTp_Receive(0x7E8U, 8U, ff, 0U);
    IsoTp_Process();

    /* Tester must have sent padded 8-byte FC(CTS) */
    assert(s_txCount == 3U);
    assert(s_txFrames[2].length == 8U);
    assert(s_txFrames[2].flags == 0U);
    assert(s_txFrames[2].data[0] == 0x30U);
    assert(s_txFrames[2].data[1] == ISOTP_RX_BLOCK_SIZE);
    assert(s_txFrames[2].data[2] == ISOTP_RX_STMIN);
    assert(s_txFrames[2].data[3] == ISOTP_PADDING_BYTE);

    unsigned offset = 6U;
    uint8_t sn = 1U;
    while (offset < sizeof(expectedRx))
    {
        uint8_t cf[8];
        unsigned rem = (unsigned)sizeof(expectedRx) - offset;
        unsigned chunk = (rem < 7U) ? rem : 7U;
        memset(cf, ISOTP_PADDING_BYTE, sizeof(cf));
        cf[0] = (uint8_t)(0x20U | (sn & 0x0FU));
        memcpy(&cf[1], &expectedRx[offset], chunk);
        IsoTp_Receive(0x7E8U, 8U, cf, 0U);
        offset += chunk;
        sn = (uint8_t)((sn + 1U) & 0x0FU);
    }

    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_OK);
    assert(respLen == sizeof(expectedRx));
    assert(memcmp(resp, expectedRx, sizeof(expectedRx)) == 0);
}

static void TestCanFdWithoutBrs(void)
{
    const uint8_t *resp = NULL;
    uint16_t respLen = 0U;
    IsoTp_ConfigType cfg = {
        .txCanId = 0x710U,
        .rxCanId = 0x77AU,
        .frameSize = ISOTP_FD_FRAME_SIZE,
        .isFd = true,
        .brs = false,
        .extId = false,
    };

    /* 1. CAN FD SF <= 7 bytes: 1-byte PCI, padded to 8 bytes, FD flag set, BRS clear */
    const uint8_t reqSmall[] = {0x22U, 0xF1U, 0x90U};
    ResetMock();
    IsoTp_Init(MockSendFrame);
    assert(IsoTp_StartUdsRequest(&cfg, reqSmall, sizeof(reqSmall)));
    IsoTp_Process();
    assert(s_txCount == 1U);
    assert(s_txFrames[0].length == 8U);
    assert(s_txFrames[0].flags == ISOTP_CAN_FLAG_FD);
    assert(s_txFrames[0].data[0] == 0x03U);
    assert(s_txFrames[0].data[4] == ISOTP_PADDING_BYTE);

    /* 2. CAN FD SF 8..62 bytes (20 bytes -> 2-byte escape PCI, total 22B -> padded to 24B) */
    uint8_t reqMed[20];
    reqMed[0] = 0x2EU;
    for (unsigned i = 1U; i < sizeof(reqMed); i++)
    {
        reqMed[i] = (uint8_t)(0xA0U + i);
    }
    ResetMock();
    assert(IsoTp_StartUdsRequest(&cfg, reqMed, sizeof(reqMed)));
    IsoTp_Process();
    assert(s_txCount == 1U);
    assert(s_txFrames[0].length == 24U);
    assert(s_txFrames[0].flags == ISOTP_CAN_FLAG_FD);
    assert(s_txFrames[0].data[0] == 0x00U);
    assert(s_txFrames[0].data[1] == 20U);
    assert(memcmp(&s_txFrames[0].data[2], reqMed, 20U) == 0);
    assert(s_txFrames[0].data[22] == ISOTP_PADDING_BYTE);
    assert(s_txFrames[0].data[23] == ISOTP_PADDING_BYTE);

    /* CAN FD 2-byte SF RX (18 bytes in a 20-byte FD frame) */
    uint8_t rxFdSf[20];
    rxFdSf[0] = 0x00U;
    rxFdSf[1] = 18U;
    for (unsigned i = 0U; i < 18U; i++)
    {
        rxFdSf[2U + i] = (uint8_t)(0x6EU + i);
    }
    IsoTp_Receive(0x77AU, sizeof(rxFdSf), rxFdSf, ISOTP_CAN_FLAG_FD);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_OK);
    assert(respLen == 18U);
    assert(memcmp(resp, &rxFdSf[2], 18U) == 0);

    /* 3. CAN FD multi-frame TX (130 bytes -> FF 64B [62B], CF1 64B [63B], CF2 8B [5B + 2B pad]) */
    uint8_t reqBig[130];
    for (unsigned i = 0U; i < sizeof(reqBig); i++)
    {
        reqBig[i] = (uint8_t)i;
    }
    uint8_t fc[8] = {0x30U, 0x00U, 0x00U, 0x55U, 0x55U, 0x55U, 0x55U, 0x55U};

    ResetMock();
    assert(IsoTp_StartUdsRequest(&cfg, reqBig, sizeof(reqBig)));
    IsoTp_Process();
    assert(s_txCount == 1U);
    assert(s_txFrames[0].length == 64U);
    assert(s_txFrames[0].flags == ISOTP_CAN_FLAG_FD);
    assert(s_txFrames[0].data[0] == 0x10U);
    assert(s_txFrames[0].data[1] == 130U);
    assert(memcmp(&s_txFrames[0].data[2], reqBig, 62U) == 0);

    IsoTp_Receive(0x77AU, sizeof(fc), fc, ISOTP_CAN_FLAG_FD);
    IsoTp_Process();
    assert(s_txCount == 3U);
    assert(s_txFrames[1].length == 64U);
    assert(s_txFrames[1].flags == ISOTP_CAN_FLAG_FD);
    assert(s_txFrames[1].data[0] == 0x21U);
    assert(memcmp(&s_txFrames[1].data[1], &reqBig[62], 63U) == 0);
    assert(s_txFrames[2].length == 8U);
    assert(s_txFrames[2].flags == ISOTP_CAN_FLAG_FD);
    assert(s_txFrames[2].data[0] == 0x22U);
    assert(memcmp(&s_txFrames[2].data[1], &reqBig[125], 5U) == 0);
    assert(s_txFrames[2].data[6] == ISOTP_PADDING_BYTE);
    assert(s_txFrames[2].data[7] == ISOTP_PADDING_BYTE);
}

static void TestCanFdWithBrsAndExtendedId(void)
{
    const uint8_t *resp = NULL;
    uint16_t respLen = 0U;
    IsoTp_ConfigType cfg = {
        .txCanId = 0x18DA10F1UL,
        .rxCanId = 0x18DAF110UL,
        .frameSize = ISOTP_FD_FRAME_SIZE,
        .isFd = true,
        .brs = true,
        .extId = true,
    };
    const uint8_t req[] = {0x19U, 0x02U, 0xFFU};
    const uint8_t expectedFlags = ISOTP_CAN_FLAG_FD | ISOTP_CAN_FLAG_BRS | ISOTP_CAN_FLAG_EXT;

    ResetMock();
    IsoTp_Init(MockSendFrame);
    assert(IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));
    IsoTp_Process();

    assert(s_txCount == 1U);
    assert(s_txFrames[0].canId == 0x18DA10F1UL);
    assert(s_txFrames[0].length == 8U);
    assert(s_txFrames[0].flags == expectedFlags);

    /* Multi-frame 64B CAN FD response (140 bytes -> FF 62B, CF1 63B, CF2 15B in 16B FD frame) */
    uint8_t expectedRx[140];
    expectedRx[0] = 0x59U;
    for (unsigned i = 1U; i < sizeof(expectedRx); i++)
    {
        expectedRx[i] = (uint8_t)(0xFFU - i);
    }

    uint8_t ff[64] = {0x10U, 140U};
    memcpy(&ff[2], expectedRx, 62U);
    /* Missing EXT flag must be ignored */
    IsoTp_Receive(0x18DAF110UL, 64U, ff, ISOTP_CAN_FLAG_FD | ISOTP_CAN_FLAG_BRS);
    IsoTp_Process();
    assert(s_txCount == 1U);

    /* With EXT flag -> accepted, tester sends FC with FD+BRS+EXT */
    IsoTp_Receive(0x18DAF110UL, 64U, ff, expectedFlags);
    IsoTp_Process();
    assert(s_txCount == 2U);
    assert(s_txFrames[1].length == 8U);
    assert(s_txFrames[1].flags == expectedFlags);
    assert(s_txFrames[1].data[0] == 0x30U);

    uint8_t cf1[64];
    cf1[0] = 0x21U;
    memcpy(&cf1[1], &expectedRx[62], 63U);
    IsoTp_Receive(0x18DAF110UL, 64U, cf1, expectedFlags);

    uint8_t cf2[16];
    cf2[0] = 0x22U;
    memcpy(&cf2[1], &expectedRx[125], 15U);
    IsoTp_Receive(0x18DAF110UL, 16U, cf2, expectedFlags);

    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_OK);
    assert(respLen == sizeof(expectedRx));
    assert(memcmp(resp, expectedRx, sizeof(expectedRx)) == 0);
}

static void TestFlowControlBlockSizeStMinAndBusyRetry(void)
{
    uint8_t req[25];
    for (unsigned i = 0U; i < sizeof(req); i++)
    {
        req[i] = (uint8_t)i;
    }
    IsoTp_ConfigType cfg = {
        .txCanId = 0x7E0U,
        .rxCanId = 0x7E8U,
        .frameSize = ISOTP_CLASSIC_FRAME_SIZE,
        .isFd = false,
        .brs = false,
        .extId = false,
    };

    ResetMock();
    IsoTp_Init(MockSendFrame);
    assert(IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));
    IsoTp_Process();
    assert(s_txCount == 1U); /* FF (6 bytes) */

    /* FC(CTS, BS=2, STmin=10 ms), inject TX busy on 2nd call (CF1) */
    uint8_t fcBlock[8] = {0x30U, 0x02U, 0x0AU, 0x55U, 0x55U, 0x55U, 0x55U, 0x55U};
    s_busyOnCall = 2U;
    IsoTp_Receive(0x7E8U, 8U, fcBlock, 0U);
    IsoTp_Process();
    assert(s_txCount == 1U); /* Busy: CF1 not yet sent */

    /* Retry succeeds */
    IsoTp_Process();
    assert(s_txCount == 2U); /* CF1 sent, now waiting 10 ms STmin */
    assert(s_txFrames[1].data[0] == 0x21U);

    IsoTp_Tick(5U);
    IsoTp_Process();
    assert(s_txCount == 2U); /* Still within STmin */

    IsoTp_Tick(5U);
    IsoTp_Process();
    assert(s_txCount == 3U); /* CF2 sent; BS=2 reached -> waiting for next FC */
    assert(s_txFrames[2].data[0] == 0x22U);

    /* FC(WAIT) extends N_Bs without sending CF3 */
    uint8_t fcWait[8] = {0x31U, 0x00U, 0x00U, 0x55U, 0x55U, 0x55U, 0x55U, 0x55U};
    IsoTp_Tick(900U);
    IsoTp_Receive(0x7E8U, 8U, fcWait, 0U);
    IsoTp_Tick(900U); /* Would have timed out without WAIT reset */
    IsoTp_Process();
    assert(s_txCount == 3U);
    assert(IsoTp_GetResult(NULL, NULL) == ISOTP_RESULT_PENDING);

    /* Final FC(CTS, BS=0, STmin=0xF5 -> 1 ms) completes CF3 */
    uint8_t fcFinal[8] = {0x30U, 0x00U, 0xF5U, 0x55U, 0x55U, 0x55U, 0x55U, 0x55U};
    IsoTp_Receive(0x7E8U, 8U, fcFinal, 0U);
    IsoTp_Process();
    assert(s_txCount == 4U); /* CF3 sent (remaining 5 bytes) */
    assert(s_txFrames[3].data[0] == 0x23U);
}

static void TestUdsResponsePendingAndErrors(void)
{
    const uint8_t req[] = {0x31U, 0x01U, 0x02U, 0x03U};
    const uint8_t nrc78[] = {0x03U, 0x7FU, 0x31U, 0x78U, 0x55U, 0x55U, 0x55U, 0x55U};
    const uint8_t posResp[] = {0x04U, 0x71U, 0x01U, 0x02U, 0x03U, 0x55U, 0x55U, 0x55U};
    const uint8_t *resp = NULL;
    uint16_t respLen = 0U;
    IsoTp_ConfigType cfg = {
        .txCanId = 0x7E0U,
        .rxCanId = 0x7E8U,
        .frameSize = ISOTP_CLASSIC_FRAME_SIZE,
        .isFd = false,
        .brs = false,
        .extId = false,
    };

    /* NRC 0x78 extends timeout from P2 (2000 ms) to P2* (5000 ms) */
    ResetMock();
    IsoTp_Init(MockSendFrame);
    assert(IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));
    IsoTp_Process();
    IsoTp_Tick(ISOTP_UDS_P2_TIMEOUT_MS - 10U);
    IsoTp_Receive(0x7E8U, sizeof(nrc78), nrc78, 0U);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_PENDING);

    IsoTp_Tick(ISOTP_UDS_P2_STAR_TIMEOUT_MS - 10U);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_PENDING);

    IsoTp_Receive(0x7E8U, sizeof(posResp), posResp, 0U);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_OK);
    assert(respLen == 4U && resp[0] == 0x71U);

    /* RX FF overflow > ISOTP_MAX_RX_LEN -> sends FC(OVFLW) and errors */
    ResetMock();
    assert(IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));
    IsoTp_Process();
    uint8_t ffOverflow[8] = {0x1FU, 0xFFU, 0x71U, 0x01U, 0x02U, 0x03U, 0x04U, 0x05U};
    IsoTp_Receive(0x7E8U, 8U, ffOverflow, 0U);
    IsoTp_Process();
    assert(s_txCount == 2U);
    assert(s_txFrames[1].data[0] == 0x32U); /* FC(OVFLW) */
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_ERR);

    /* P2 timeout */
    ResetMock();
    assert(IsoTp_StartUdsRequest(&cfg, req, sizeof(req)));
    IsoTp_Process();
    IsoTp_Tick(ISOTP_UDS_P2_TIMEOUT_MS);
    assert(IsoTp_GetResult(&resp, &respLen) == ISOTP_RESULT_TIMEOUT);
}

int main(void)
{
    TestConfigValidation();
    TestClassicCan20SingleAndMultiFrame();
    TestCanFdWithoutBrs();
    TestCanFdWithBrsAndExtendedId();
    TestFlowControlBlockSizeStMinAndBusyRetry();
    TestUdsResponsePendingAndErrors();
    printf("isotp_uds_test: all tests passed\n");
    return 0;
}
