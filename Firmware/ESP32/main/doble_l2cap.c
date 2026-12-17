#include "doble_l2cap.h"

#include <stdbool.h>
#include <string.h>
#include "diag_config.h"
#include "diagcore.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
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
#define HANDSHAKE_STATUS_OK             (0U)
#define HANDSHAKE_STATUS_PROTOCOL       (1U)
#define HANDSHAKE_STATUS_CLIENT         (2U)

#define KWP_REQUEST_TYPE                (0x03U)
#define KWP_RESPONSE_TYPE               (0x83U)
#define KWP_VERSION                     (1U)
#define KWP_REQUEST_HEADER_LEN          (8U)
#define DIAG_RESPONSE_HEADER_LEN        (10U)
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
/* Used only from the NimBLE host task RX callback */
static uint8_t s_rxScratchBuf[KWP_REQUEST_HEADER_LEN + DIAG_MAX_DATA_LEN];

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

static void DobleL2cap_HandleHandshake(struct ble_l2cap_chan *chan, const uint8_t *req)
{
    uint8_t response[HANDSHAKE_RESPONSE_LEN] = {
        'D', 'B', 'L', 'E', HANDSHAKE_RESPONSE_TYPE,
        HANDSHAKE_PROTOCOL_MAJOR, HANDSHAKE_PROTOCOL_MINOR,
        req[7], req[8], req[9], req[10],
        HANDSHAKE_DEVICE_ESP32,
        HANDSHAKE_FW_MAJOR, HANDSHAKE_FW_MINOR, HANDSHAKE_FW_PATCH,
        HANDSHAKE_CAPABILITY_CAN,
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
