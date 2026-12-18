#include "doble_l2cap.h"

#include <stdbool.h>
#include <string.h>
#include "diag_config.h"
#include "diagcore.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "os/os_mbuf.h"

#define DOBLE_COC_BUF_COUNT             (16U)

#define HANDSHAKE_REQUEST_LEN           (11U)
#define HANDSHAKE_RESPONSE_LEN          (17U)
#define HANDSHAKE_REQUEST_TYPE          (0x01U)
#define HANDSHAKE_RESPONSE_TYPE         (0x81U)
#define HANDSHAKE_PROTOCOL_MAJOR        (1U)
#define HANDSHAKE_PROTOCOL_MINOR        (0U)
#define HANDSHAKE_CLIENT_MACOS          (1U)
#define HANDSHAKE_DEVICE_ESP32          (2U)
#define HANDSHAKE_FW_MAJOR              (0U)
#define HANDSHAKE_FW_MINOR              (1U)
#define HANDSHAKE_FW_PATCH              (0U)
#define HANDSHAKE_CAPABILITY_CAN        (0x01U)
#define HANDSHAKE_CAPABILITY_UDS_ISOTP  (0x04U)
#define HANDSHAKE_STATUS_OK             (0U)
#define HANDSHAKE_STATUS_PROTOCOL       (1U)
#define HANDSHAKE_STATUS_CLIENT         (2U)

#define KWP_REQUEST_TYPE                (0x03U)
#define KWP_RESPONSE_TYPE               (0x83U)
#define KWP_VERSION                     (1U)
#define KWP_REQUEST_HEADER_LEN          (8U)
#define DIAG_RESPONSE_HEADER_LEN        (10U)
#define UDS_REQUEST_TYPE                (0x04U)
#define UDS_RESPONSE_TYPE               (0x84U)
#define UDS_VERSION                     (1U)
#define UDS_REQUEST_HEADER_LEN          (18U)
#define UDS_RESPONSE_HEADER_LEN         (14U)
#define UDS_RESPONSE_MAX_CHUNK_LEN      (256U)
#define UDS_SEND_RETRY_COUNT            (20U)
#define UDS_SEND_RETRY_DELAY_MS         (10U)
#define DIAG_PROTO_STATUS_OK            (0U)
#define DIAG_PROTO_STATUS_INVALID       (1U)
#define DIAG_PROTO_STATUS_BUSY          (2U)
#define DIAG_PROTO_STATUS_CAN           (3U)
#define DIAG_PROTO_STATUS_ECU           (4U)
#define DIAG_PROTO_STATUS_TIMEOUT       (5U)
#define DIAG_PROTO_STATUS_STACK         (6U)
#define DIAG_PROTO_STATUS_MORE          (7U)

static const char *TAG = "doble_l2cap";

static os_membuf_t s_cocMem[OS_MEMPOOL_SIZE(DOBLE_COC_BUF_COUNT, DOBLE_L2CAP_MTU)];
static struct os_mempool s_cocMempool;
static struct os_mbuf_pool s_cocMbufPool;

static portMUX_TYPE s_l2capMux = portMUX_INITIALIZER_UNLOCKED;
static struct ble_l2cap_chan *s_activeChan = NULL;
static bool s_channelOpen = false;
static bool s_requestPending = false;
static uint8_t s_requestSid = 0U;

/* Used only from the DiagCore completion callback */
static uint8_t s_diagResponseBuf[DIAG_RESPONSE_HEADER_LEN + DIAG_MAX_DATA_LEN];
static uint8_t s_udsResponseBuf[UDS_RESPONSE_HEADER_LEN + UDS_RESPONSE_MAX_CHUNK_LEN];
/* Used only from the NimBLE host task RX callback */
static uint8_t s_rxScratchBuf[UDS_REQUEST_HEADER_LEN + DIAG_UDS_MAX_TX_LEN];

static int DobleL2cap_ArmRx(struct ble_l2cap_chan *chan)
{
    struct os_mbuf *sduRx = os_mbuf_get_pkthdr(&s_cocMbufPool, 0);
    if (sduRx == NULL)
    {
        return BLE_HS_ENOMEM;
    }

    int rc = ble_l2cap_recv_ready(chan, sduRx);
    if (rc != 0)
    {
        os_mbuf_free_chain(sduRx);
    }
    return rc;
}

static void DobleL2cap_Send(struct ble_l2cap_chan *chan, const uint8_t *data, uint16_t len)
{
    if ((chan == NULL) || (data == NULL) || (len == 0U))
    {
        return;
    }

    struct os_mbuf *sduTx = os_mbuf_get_pkthdr(&s_cocMbufPool, 0);
    if (sduTx == NULL)
    {
        ESP_LOGW(TAG, "TX mbuf pool exhausted");
        return;
    }

    if (os_mbuf_append(sduTx, data, len) != 0)
    {
        os_mbuf_free_chain(sduTx);
        return;
    }

    int rc = ble_l2cap_send(chan, sduTx);
    if ((rc != 0) && (rc != BLE_HS_ESTALLED))
    {
        os_mbuf_free_chain(sduTx);
        ESP_LOGW(TAG, "ble_l2cap_send failed: rc=%d", rc);
    }
}

static void DobleL2cap_SendDiagnosticResult(struct ble_l2cap_chan *chan,
                                            uint8_t status,
                                            uint8_t ecuId,
                                            uint8_t requestSid,
                                            const uint8_t *data,
                                            uint16_t dataLength,
                                            uint8_t *outBuf)
{
    uint16_t length = 0U;

    outBuf[0] = 'D';
    outBuf[1] = 'B';
    outBuf[2] = 'L';
    outBuf[3] = 'E';
    outBuf[4] = KWP_RESPONSE_TYPE;
    outBuf[5] = KWP_VERSION;
    outBuf[6] = status;
    outBuf[7] = ecuId;
    outBuf[8] = requestSid;

    if (((status == DIAG_PROTO_STATUS_OK) || (status == DIAG_PROTO_STATUS_MORE)) && (data != NULL) &&
        (dataLength > 0U) && (dataLength <= DIAG_MAX_DATA_LEN))
    {
        length = dataLength;
        memcpy(&outBuf[DIAG_RESPONSE_HEADER_LEN], data, length);
    }
    else if ((status == DIAG_PROTO_STATUS_OK) || (status == DIAG_PROTO_STATUS_MORE))
    {
        outBuf[6] = DIAG_PROTO_STATUS_ECU;
    }
    outBuf[9] = (uint8_t)length;

    DobleL2cap_Send(chan, outBuf, (uint16_t)(DIAG_RESPONSE_HEADER_LEN + length));
}

static void DobleL2cap_SendDiagnosticError(struct ble_l2cap_chan *chan,
                                           uint8_t status,
                                           uint8_t ecuId,
                                           uint8_t requestSid)
{
    uint8_t response[DIAG_RESPONSE_HEADER_LEN];

    DobleL2cap_SendDiagnosticResult(chan, status, ecuId, requestSid, NULL, 0U, response);
}

static void DobleL2cap_DiagnosticCallback(uint8_t status,
                                          uint8_t ecuId,
                                          const uint8_t *data,
                                          uint16_t dataLength)
{
    struct ble_l2cap_chan *chan;
    uint8_t requestSid;
    bool shouldSend;

    portENTER_CRITICAL(&s_l2capMux);
    shouldSend = s_channelOpen && s_requestPending && (s_activeChan != NULL);
    chan = s_activeChan;
    requestSid = s_requestSid;
    if (status != DIAG_STATUS_MORE)
    {
        s_requestPending = false;
    }
    portEXIT_CRITICAL(&s_l2capMux);

    if (shouldSend)
    {
        uint8_t responseStatus = DIAG_PROTO_STATUS_ECU;

        if (status == DIAG_STATUS_OK)
        {
            responseStatus = DIAG_PROTO_STATUS_OK;
        }
        else if (status == DIAG_STATUS_MORE)
        {
            responseStatus = DIAG_PROTO_STATUS_MORE;
        }
        else if (status == DIAG_STATUS_CAN)
        {
            responseStatus = DIAG_PROTO_STATUS_CAN;
        }
        else if (status == DIAG_STATUS_TIMEOUT)
        {
            responseStatus = DIAG_PROTO_STATUS_TIMEOUT;
        }

        DobleL2cap_SendDiagnosticResult(chan, responseStatus, ecuId, requestSid,
                                        data, dataLength, s_diagResponseBuf);
    }
}

static uint32_t DobleL2cap_ReadBe32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24U) |
           ((uint32_t)p[1] << 16U) |
           ((uint32_t)p[2] << 8U) |
           (uint32_t)p[3];
}

static uint16_t DobleL2cap_ReadBe16(const uint8_t *p)
{
    return (uint16_t)(((uint16_t)p[0] << 8U) | (uint16_t)p[1]);
}

static void DobleL2cap_WriteBe32(uint8_t *p, uint32_t value)
{
    p[0] = (uint8_t)(value >> 24U);
    p[1] = (uint8_t)(value >> 16U);
    p[2] = (uint8_t)(value >> 8U);
    p[3] = (uint8_t)value;
}

static void DobleL2cap_WriteBe16(uint8_t *p, uint16_t value)
{
    p[0] = (uint8_t)(value >> 8U);
    p[1] = (uint8_t)value;
}

static void DobleL2cap_SendRetry(struct ble_l2cap_chan *chan, const uint8_t *data, uint16_t len)
{
    if ((chan == NULL) || (data == NULL) || (len == 0U))
    {
        return;
    }

    for (uint8_t attempt = 0U; attempt < UDS_SEND_RETRY_COUNT; attempt++)
    {
        struct os_mbuf *sduTx = os_mbuf_get_pkthdr(&s_cocMbufPool, 0);
        if (sduTx != NULL)
        {
            if (os_mbuf_append(sduTx, data, len) != 0)
            {
                os_mbuf_free_chain(sduTx);
                return;
            }
            int rc = ble_l2cap_send(chan, sduTx);
            if ((rc == 0) || (rc == BLE_HS_ESTALLED))
            {
                return;
            }
            os_mbuf_free_chain(sduTx);
            if (rc != BLE_HS_ENOMEM)
            {
                ESP_LOGW(TAG, "ble_l2cap_send failed: rc=%d", rc);
                return;
            }
        }
        vTaskDelay(pdMS_TO_TICKS(UDS_SEND_RETRY_DELAY_MS));
    }

    ESP_LOGW(TAG, "TX mbuf pool exhausted after retries");
}

static void DobleL2cap_SendUdsPacket(struct ble_l2cap_chan *chan,
                                     uint8_t status,
                                     uint32_t rxCanId,
                                     uint8_t requestSid,
                                     const uint8_t *data,
                                     uint16_t dataLength,
                                     uint8_t *outBuf,
                                     bool allowRetry)
{
    uint16_t length = 0U;

    outBuf[0] = 'D';
    outBuf[1] = 'B';
    outBuf[2] = 'L';
    outBuf[3] = 'E';
    outBuf[4] = UDS_RESPONSE_TYPE;
    outBuf[5] = UDS_VERSION;
    outBuf[6] = status;
    DobleL2cap_WriteBe32(&outBuf[7], rxCanId);
    outBuf[11] = requestSid;

    if (((status == DIAG_PROTO_STATUS_OK) || (status == DIAG_PROTO_STATUS_MORE)) &&
        (data != NULL) && (dataLength > 0U) && (dataLength <= UDS_RESPONSE_MAX_CHUNK_LEN))
    {
        length = dataLength;
        memcpy(&outBuf[UDS_RESPONSE_HEADER_LEN], data, length);
    }
    else if ((status == DIAG_PROTO_STATUS_OK) || (status == DIAG_PROTO_STATUS_MORE))
    {
        outBuf[6] = DIAG_PROTO_STATUS_ECU;
    }
    DobleL2cap_WriteBe16(&outBuf[12], length);

    if (allowRetry)
    {
        DobleL2cap_SendRetry(chan, outBuf, (uint16_t)(UDS_RESPONSE_HEADER_LEN + length));
    }
    else
    {
        DobleL2cap_Send(chan, outBuf, (uint16_t)(UDS_RESPONSE_HEADER_LEN + length));
    }
}

static void DobleL2cap_SendUdsError(struct ble_l2cap_chan *chan,
                                    uint8_t status,
                                    uint32_t rxCanId,
                                    uint8_t requestSid)
{
    uint8_t response[UDS_RESPONSE_HEADER_LEN];

    DobleL2cap_SendUdsPacket(chan, status, rxCanId, requestSid, NULL, 0U, response, false);
}

static void DobleL2cap_UdsCallback(uint8_t status,
                                   uint32_t rxCanId,
                                   uint8_t requestSid,
                                   const uint8_t *data,
                                   uint16_t dataLength)
{
    struct ble_l2cap_chan *chan;
    bool shouldSend;

    portENTER_CRITICAL(&s_l2capMux);
    shouldSend = s_channelOpen && s_requestPending && (s_activeChan != NULL);
    chan = s_activeChan;
    s_requestPending = false;
    portEXIT_CRITICAL(&s_l2capMux);

    if (!shouldSend)
    {
        return;
    }

    if ((status == DIAG_STATUS_OK) && (data != NULL) && (dataLength > 0U))
    {
        uint16_t offset = 0U;

        while (offset < dataLength)
        {
            const uint16_t remaining = (uint16_t)(dataLength - offset);
            const uint16_t chunkLen = (remaining > UDS_RESPONSE_MAX_CHUNK_LEN)
                                          ? UDS_RESPONSE_MAX_CHUNK_LEN
                                          : remaining;
            const uint8_t chunkStatus = ((offset + chunkLen) < dataLength)
                                            ? DIAG_PROTO_STATUS_MORE
                                            : DIAG_PROTO_STATUS_OK;

            if (!s_channelOpen)
            {
                return;
            }

            DobleL2cap_SendUdsPacket(chan, chunkStatus, rxCanId, requestSid,
                                     &data[offset], chunkLen, s_udsResponseBuf, true);
            offset = (uint16_t)(offset + chunkLen);
        }
    }
    else
    {
        uint8_t responseStatus = DIAG_PROTO_STATUS_ECU;

        if (status == DIAG_STATUS_CAN)
        {
            responseStatus = DIAG_PROTO_STATUS_CAN;
        }
        else if (status == DIAG_STATUS_TIMEOUT)
        {
            responseStatus = DIAG_PROTO_STATUS_TIMEOUT;
        }

        DobleL2cap_SendUdsPacket(chan, responseStatus, rxCanId, requestSid,
                                 NULL, 0U, s_udsResponseBuf, true);
    }
}

static void DobleL2cap_HandleUdsRequest(struct ble_l2cap_chan *chan,
                                        const uint8_t *req,
                                        uint16_t len)
{
    Diag_UdsConfigType cfg = {0};
    uint16_t reqLen = 0U;
    uint8_t sid = (len > UDS_REQUEST_HEADER_LEN) ? req[UDS_REQUEST_HEADER_LEN] : 0U;
    uint8_t immediateStatus;
    bool extId;

    if (len >= 14U)
    {
        cfg.txCanId = DobleL2cap_ReadBe32(&req[6]);
        cfg.rxCanId = DobleL2cap_ReadBe32(&req[10]);
    }
    if (len >= UDS_REQUEST_HEADER_LEN)
    {
        cfg.frameSize = req[14];
        cfg.options = req[15];
        reqLen = DobleL2cap_ReadBe16(&req[16]);
    }

    extId = ((cfg.options & DIAG_UDS_OPT_EXT_ID) != 0U);

    /* ESP32 supports Classic CAN 2.0 (frameSize == 8, no BRS) only */
    if ((len < (UDS_REQUEST_HEADER_LEN + 1U)) ||
        (req[5] != UDS_VERSION) ||
        (cfg.frameSize != 8U) ||
        ((cfg.options & (uint8_t)~DIAG_UDS_OPT_EXT_ID) != 0U) ||
        (extId ? ((cfg.txCanId > 0x1FFFFFFFUL) || (cfg.rxCanId > 0x1FFFFFFFUL))
               : ((cfg.txCanId > 0x7FFUL) || (cfg.rxCanId > 0x7FFUL))) ||
        (reqLen == 0U) ||
        (reqLen > DIAG_UDS_MAX_TX_LEN) ||
        (len != (uint16_t)(UDS_REQUEST_HEADER_LEN + reqLen)))
    {
        DobleL2cap_SendUdsError(chan, DIAG_PROTO_STATUS_INVALID, cfg.rxCanId, sid);
        return;
    }

    portENTER_CRITICAL(&s_l2capMux);
    if (!s_channelOpen || s_requestPending || (s_activeChan != chan))
    {
        portEXIT_CRITICAL(&s_l2capMux);
        immediateStatus = DIAG_PROTO_STATUS_BUSY;
    }
    else
    {
        s_requestSid = sid;
        s_requestPending = true;
        portEXIT_CRITICAL(&s_l2capMux);

        Diag_ReturnType result = Diag_UdsRequest(&cfg, &req[UDS_REQUEST_HEADER_LEN], reqLen);
        if (result == DIAG_OK)
        {
            return;
        }

        portENTER_CRITICAL(&s_l2capMux);
        s_requestPending = false;
        portEXIT_CRITICAL(&s_l2capMux);

        if (result == DIAG_BUSY)
        {
            immediateStatus = DIAG_PROTO_STATUS_BUSY;
        }
        else if (result == DIAG_CAN_ERROR)
        {
            immediateStatus = DIAG_PROTO_STATUS_CAN;
        }
        else if (result == DIAG_ERR)
        {
            immediateStatus = DIAG_PROTO_STATUS_STACK;
        }
        else
        {
            immediateStatus = DIAG_PROTO_STATUS_ECU;
        }
    }

    DobleL2cap_SendUdsError(chan, immediateStatus, cfg.rxCanId, sid);
}

static void DobleL2cap_HandleHandshake(struct ble_l2cap_chan *chan, const uint8_t *req)
{
    uint8_t response[HANDSHAKE_RESPONSE_LEN] = {
        'D', 'B', 'L', 'E', HANDSHAKE_RESPONSE_TYPE,
        HANDSHAKE_PROTOCOL_MAJOR, HANDSHAKE_PROTOCOL_MINOR,
        req[7], req[8], req[9], req[10],
        HANDSHAKE_DEVICE_ESP32,
        HANDSHAKE_FW_MAJOR, HANDSHAKE_FW_MINOR, HANDSHAKE_FW_PATCH,
        HANDSHAKE_CAPABILITY_CAN | HANDSHAKE_CAPABILITY_UDS_ISOTP,
        HANDSHAKE_STATUS_OK
    };

    if ((req[5] != HANDSHAKE_PROTOCOL_MAJOR) || (req[6] != HANDSHAKE_PROTOCOL_MINOR))
    {
        response[16] = HANDSHAKE_STATUS_PROTOCOL;
    }
    else if (req[10] != HANDSHAKE_CLIENT_MACOS)
    {
        response[16] = HANDSHAKE_STATUS_CLIENT;
    }

    DobleL2cap_Send(chan, response, sizeof(response));
}

static void DobleL2cap_HandleKwpRequest(struct ble_l2cap_chan *chan,
                                        const uint8_t *req,
                                        uint16_t len)
{
    uint8_t ecuId = (len > 6U) ? req[6] : 0U;
    uint8_t reqLen = (len > 7U) ? req[7] : 0U;
    uint8_t sid = (len > KWP_REQUEST_HEADER_LEN) ? req[KWP_REQUEST_HEADER_LEN] : 0U;
    uint8_t immediateStatus;

    if ((len < (KWP_REQUEST_HEADER_LEN + 1U)) ||
        (req[5] != KWP_VERSION) ||
        (reqLen == 0U) ||
        (reqLen > DIAG_MAX_DATA_LEN) ||
        (len != (uint16_t)(KWP_REQUEST_HEADER_LEN + reqLen)))
    {
        DobleL2cap_SendDiagnosticError(chan, DIAG_PROTO_STATUS_INVALID, ecuId, sid);
        return;
    }

    portENTER_CRITICAL(&s_l2capMux);
    if (!s_channelOpen || s_requestPending || (s_activeChan != chan))
    {
        portEXIT_CRITICAL(&s_l2capMux);
        immediateStatus = DIAG_PROTO_STATUS_BUSY;
    }
    else
    {
        s_requestSid = sid;
        s_requestPending = true;
        portEXIT_CRITICAL(&s_l2capMux);

        Diag_ReturnType result = Diag_Request(ecuId, &req[KWP_REQUEST_HEADER_LEN], reqLen);
        if (result == DIAG_OK)
        {
            return;
        }

        portENTER_CRITICAL(&s_l2capMux);
        s_requestPending = false;
        portEXIT_CRITICAL(&s_l2capMux);

        if (result == DIAG_BUSY)
        {
            immediateStatus = DIAG_PROTO_STATUS_BUSY;
        }
        else if (result == DIAG_CAN_ERROR)
        {
            immediateStatus = DIAG_PROTO_STATUS_CAN;
        }
        else if (result == DIAG_ERR)
        {
            immediateStatus = DIAG_PROTO_STATUS_STACK;
        }
        else
        {
            immediateStatus = DIAG_PROTO_STATUS_ECU;
        }
    }

    DobleL2cap_SendDiagnosticError(chan, immediateStatus, ecuId, sid);
}

static void DobleL2cap_HandlePacket(struct ble_l2cap_chan *chan,
                                    const uint8_t *packet,
                                    uint16_t len)
{
    if ((len >= 5U) &&
        (packet[0] == 'D') && (packet[1] == 'B') &&
        (packet[2] == 'L') && (packet[3] == 'E'))
    {
        if (packet[4] == HANDSHAKE_REQUEST_TYPE)
        {
            if (len == HANDSHAKE_REQUEST_LEN)
            {
                DobleL2cap_HandleHandshake(chan, packet);
            }
            return;
        }

        if (packet[4] == KWP_REQUEST_TYPE)
        {
            DobleL2cap_HandleKwpRequest(chan, packet, len);
            return;
        }

        if (packet[4] == UDS_REQUEST_TYPE)
        {
            DobleL2cap_HandleUdsRequest(chan, packet, len);
            return;
        }
    }
}

static int DobleL2cap_EventCb(struct ble_l2cap_event *event, void *arg)
{
    (void)arg;

    switch (event->type)
    {
        case BLE_L2CAP_EVENT_COC_ACCEPT:
            return DobleL2cap_ArmRx(event->accept.chan);

        case BLE_L2CAP_EVENT_COC_CONNECTED:
            if (event->connect.status != 0)
            {
                ESP_LOGW(TAG, "L2CAP CoC connect failed: status=%d", event->connect.status);
                return 0;
            }
            portENTER_CRITICAL(&s_l2capMux);
            s_activeChan = event->connect.chan;
            s_channelOpen = true;
            s_requestPending = false;
            portEXIT_CRITICAL(&s_l2capMux);
#if (DIAG_DEBUG_LOG_ENABLE != 0)
            ESP_LOGI(TAG, "L2CAP CoC connected (PSM 0x%04X)", DOBLE_L2CAP_PSM);
#endif
            return 0;

        case BLE_L2CAP_EVENT_COC_DISCONNECTED:
#if (DIAG_DEBUG_LOG_ENABLE != 0)
            ESP_LOGI(TAG, "L2CAP CoC disconnected");
#endif
            DobleL2cap_Disconnect();
            return 0;

        case BLE_L2CAP_EVENT_COC_DATA_RECEIVED:
        {
            uint16_t len = 0U;

            if (event->receive.sdu_rx != NULL)
            {
                len = OS_MBUF_PKTLEN(event->receive.sdu_rx);
                if ((len > 0U) && (len <= sizeof(s_rxScratchBuf)))
                {
                    (void)os_mbuf_copydata(event->receive.sdu_rx, 0, len, s_rxScratchBuf);
                }
                else
                {
                    len = 0U;
                }
                os_mbuf_free_chain(event->receive.sdu_rx);
            }

            (void)DobleL2cap_ArmRx(event->receive.chan);

            if (len > 0U)
            {
                DobleL2cap_HandlePacket(event->receive.chan, s_rxScratchBuf, len);
            }
            return 0;
        }

        case BLE_L2CAP_EVENT_COC_TX_UNSTALLED:
            return 0;

        default:
            return 0;
    }
}

void DobleL2cap_Disconnect(void)
{
    portENTER_CRITICAL(&s_l2capMux);
    s_channelOpen = false;
    s_requestPending = false;
    s_activeChan = NULL;
    portEXIT_CRITICAL(&s_l2capMux);

    (void)Diag_DeInit();
}

int DobleL2cap_Init(void)
{
    int rc = os_mempool_init(&s_cocMempool, DOBLE_COC_BUF_COUNT, DOBLE_L2CAP_MTU,
                             s_cocMem, "doble_coc_pool");
    if (rc != 0)
    {
        return rc;
    }

    rc = os_mbuf_pool_init(&s_cocMbufPool, &s_cocMempool, DOBLE_L2CAP_MTU, DOBLE_COC_BUF_COUNT);
    if (rc != 0)
    {
        return rc;
    }

    if (Diag_Init(DobleL2cap_DiagnosticCallback) != DIAG_OK)
    {
        return -1;
    }

    if (Diag_InitUds(DobleL2cap_UdsCallback) != DIAG_OK)
    {
        return -1;
    }

    return 0;
}

int DobleL2cap_RegisterServer(void)
{
    int rc = ble_l2cap_create_server(DOBLE_L2CAP_PSM, DOBLE_L2CAP_MTU, DobleL2cap_EventCb, NULL);
    if ((rc != 0) && (rc != BLE_HS_EALREADY))
    {
        ESP_LOGE(TAG, "Failed to create L2CAP CoC server on PSM 0x%04X: rc=%d",
                 DOBLE_L2CAP_PSM, rc);
        return rc;
    }
    return 0;
}
