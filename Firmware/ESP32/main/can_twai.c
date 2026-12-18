#include "can_twai.h"

#include <stdatomic.h>
#include <string.h>
#include "diag_config.h"
#include "diag_debug.h"
#include "driver/gpio.h"
#include "esp_attr.h"
#include "esp_rom_sys.h"
#include "esp_twai.h"
#include "esp_twai_onchip.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define CAN_DIAG_CONNECT_BASE_ID    (0x200U)
#define CAN_DIAG_CONNECT_ID_MASK    (0x780U) /* Matches 0x200..0x27F (all 7-bit VWTP ECU IDs) */
#define CAN_DIAG_DATA_DEFAULT_ID    (0x300U)
#define CAN_STD_ID_EXACT_MASK       (0x7FFU)
#define CAN_EXT_ID_EXACT_MASK       (0x1FFFFFFFU)

/* Power-of-2 ring/pool sizes */
#define CAN_DIAG_RX_RING_SIZE       (32U)
#define CAN_DIAG_RX_RING_MASK       (CAN_DIAG_RX_RING_SIZE - 1U)
#define CAN_DIAG_TX_POOL_SIZE       (16U)
#define CAN_DIAG_TX_POOL_MASK       (CAN_DIAG_TX_POOL_SIZE - 1U)

/* SIT1051AT/3 STB pin: LOW = Normal mode, HIGH = Standby mode */
#define CAN_STB_NORMAL_LEVEL        (0)
#define CAN_STB_STANDBY_LEVEL       (1)
#define CAN_STB_WAKE_SETTLE_US      (100U)

typedef enum
{
    kCanDiagProtoNone_c = 0U,
    kCanDiagProtoVwtp_c = 1U,
    kCanDiagProtoIsoTp_c = 2U
} canDiagProto_t;

typedef struct
{
    uint32_t identifier;
    uint8_t length;
    uint8_t flags;
    uint8_t data[CAN_CLASSIC_DATA_MAX];
} canRxItem_t;

typedef struct
{
    twai_frame_t frame;
    uint8_t data[CAN_CLASSIC_DATA_MAX];
} canTxSlot_t;

static twai_node_handle_t s_twaiNode = NULL;
static bool s_stbInitialized = false;
static volatile bool s_diagnosticMode = false;
static volatile canDiagProto_t s_diagProto = kCanDiagProtoNone_c;
static uint16_t s_diagDataRxId = CAN_DIAG_DATA_DEFAULT_ID;
static uint32_t s_isoTpRxId = 0U;
static volatile bool s_isoTpExtId = false;
static portMUX_TYPE s_canMux = portMUX_INITIALIZER_UNLOCKED;

/* Lock-free SPSC RX ring (producer: TWAI on_rx_done ISR, consumer: DiagCore task) */
static canRxItem_t s_rxRing[CAN_DIAG_RX_RING_SIZE];
static volatile uint32_t s_rxHead = 0U;
static volatile uint32_t s_rxTail = 0U;
static volatile bool s_rxOverflow = false;
static TaskHandle_t volatile s_rxNotifyTask = NULL;
static volatile uint32_t s_rxNotifyBit = 0U;

/* Persistent TX frame pool (twai_node_transmit holds pointers until on_tx_done ISR) */
static canTxSlot_t s_txPool[CAN_DIAG_TX_POOL_SIZE];
static volatile uint32_t s_txHead = 0U;
static volatile uint32_t s_txDone = 0U;

#if (CAN_DEBUG_STATS_ENABLE != 0)
volatile canDebugStats_t g_canDebug;
#endif

static IRAM_ATTR bool CAN_OnRxDone(twai_node_handle_t handle,
                                   const twai_rx_done_event_data_t *edata,
                                   void *userCtx)
{
    BaseType_t higherPriorityTaskWoken = pdFALSE;
    uint8_t rxBuf[CAN_CLASSIC_DATA_MAX];
    twai_frame_t rxFrame = {
        .buffer = rxBuf,
        .buffer_len = sizeof(rxBuf),
    };
    (void)edata;
    (void)userCtx;

    CAN_DBG_INC(rxIsrCount);

    if (twai_node_receive_from_isr(handle, &rxFrame) != ESP_OK)
    {
        return false;
    }

    if (!s_diagnosticMode || rxFrame.header.rtr)
    {
        return false;
    }

    if (s_diagProto == kCanDiagProtoIsoTp_c)
    {
        if ((rxFrame.header.ide != 0U) != s_isoTpExtId)
        {
            return false;
        }
    }
    else if (rxFrame.header.ide != 0U)
    {
        return false;
    }

    uint8_t len = (uint8_t)twaifd_dlc2len(rxFrame.header.dlc);
    if (len > CAN_CLASSIC_DATA_MAX)
    {
        len = CAN_CLASSIC_DATA_MAX;
    }

    uint32_t head = s_rxHead;
    uint32_t used = head - s_rxTail;
    if (used < CAN_DIAG_RX_RING_SIZE)
    {
        canRxItem_t *slot = &s_rxRing[head & CAN_DIAG_RX_RING_MASK];

        if (rxFrame.header.ide != 0U)
        {
            slot->identifier = rxFrame.header.id & CAN_EXT_ID_EXACT_MASK;
            slot->flags = CAN_RX_FLAG_EXT;
        }
        else
        {
            slot->identifier = rxFrame.header.id & CAN_STD_ID_EXACT_MASK;
            slot->flags = 0U;
        }
        slot->length = len;
        for (uint8_t i = 0U; i < len; i++)
        {
            slot->data[i] = rxBuf[i];
        }
        atomic_thread_fence(memory_order_release);
        s_rxHead = head + 1U;

        CAN_DBG_INC(rxFrameCount);
        CAN_DBG_SET(lastRxId, (uint16_t)slot->identifier);
        CAN_DBG_HIGH_WATER(rxRingHighWater, used + 1U);
    }
    else
    {
        s_rxOverflow = true;
        CAN_DBG_INC(rxRingOverflowCount);
    }

    if (s_rxNotifyTask != NULL)
    {
        (void)xTaskNotifyFromISR(s_rxNotifyTask,
                                 s_rxNotifyBit,
                                 eSetBits,
                                 &higherPriorityTaskWoken);
    }

    return (higherPriorityTaskWoken == pdTRUE);
}

static IRAM_ATTR bool CAN_OnTxDone(twai_node_handle_t handle,
                                   const twai_tx_done_event_data_t *edata,
                                   void *userCtx)
{
    (void)handle;
    (void)edata;
    (void)userCtx;

    s_txDone++;
    CAN_DBG_INC(txIsrCount);
    return false;
}

static IRAM_ATTR bool CAN_OnError(twai_node_handle_t handle,
                                  const twai_error_event_data_t *edata,
                                  void *userCtx)
{
    (void)handle;
    (void)edata;
    (void)userCtx;

    CAN_DBG_INC(busErrorCount);
    return false;
}

void CAN_InitHardware(void)
{
    if (s_stbInitialized)
    {
        return;
    }

    const gpio_config_t stbCfg = {
        .pin_bit_mask = (1ULL << (uint32_t)DOBLE_CAN_STB_GPIO),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };

    (void)gpio_config(&stbCfg);
    (void)gpio_set_level(DOBLE_CAN_STB_GPIO, CAN_STB_STANDBY_LEVEL);
    s_stbInitialized = true;
}

void CAN_SetDiagnosticNotifyTask(void *taskHandle, uint32_t notifyBit)
{
    portENTER_CRITICAL(&s_canMux);
    s_rxNotifyTask = (TaskHandle_t)taskHandle;
    s_rxNotifyBit = notifyBit;
    portEXIT_CRITICAL(&s_canMux);
}

void CAN_SetDiagnosticDataRxId(uint16_t rxId)
{
    if (!s_diagnosticMode || (s_twaiNode == NULL) || (s_diagProto != kCanDiagProtoVwtp_c) ||
        (rxId > 0x7FFU) || (rxId == s_diagDataRxId))
    {
        return;
    }

    const twai_mask_filter_config_t filterCfg = twai_make_dual_filter(
        CAN_DIAG_CONNECT_BASE_ID,
        CAN_DIAG_CONNECT_ID_MASK,
        rxId,
        CAN_STD_ID_EXACT_MASK,
        false);

    if (twai_node_disable(s_twaiNode) == ESP_OK)
    {
        (void)twai_node_config_mask_filter(s_twaiNode, 0U, &filterCfg);
        (void)twai_node_enable(s_twaiNode);
        s_diagDataRxId = rxId;
    }
}

static esp_err_t CAN_InitTwaiNode(const twai_mask_filter_config_t *filterCfg, canDiagProto_t proto)
{
    esp_err_t err;

    if (s_twaiNode != NULL)
    {
        (void)twai_node_disable(s_twaiNode);
        (void)twai_node_delete(s_twaiNode);
        s_twaiNode = NULL;
    }

    const twai_onchip_node_config_t nodeCfg = {
        .io_cfg = {
            .tx = (gpio_num_t)DOBLE_CAN_TX_GPIO,
            .rx = (gpio_num_t)DOBLE_CAN_RX_GPIO,
            .quanta_clk_out = GPIO_NUM_NC,
            .bus_off_indicator = GPIO_NUM_NC,
        },
        .bit_timing = {
            .bitrate = DOBLE_CAN_BITRATE_HZ,
        },
        .fail_retry_cnt = -1,
        .tx_queue_depth = CAN_DIAG_TX_POOL_SIZE,
        .intr_priority = 2,
        .flags = {
            .no_receive_rtr = 1,
        },
    };

    err = twai_new_node_onchip(&nodeCfg, &s_twaiNode);
    if (err != ESP_OK)
    {
        s_twaiNode = NULL;
        return err;
    }

    err = twai_node_config_mask_filter(s_twaiNode, 0U, filterCfg);
    if (err != ESP_OK)
    {
        (void)twai_node_delete(s_twaiNode);
        s_twaiNode = NULL;
        return err;
    }

    const twai_event_callbacks_t cbs = {
        .on_rx_done = CAN_OnRxDone,
        .on_tx_done = CAN_OnTxDone,
        .on_error = CAN_OnError,
    };
    err = twai_node_register_event_callbacks(s_twaiNode, &cbs, NULL);
    if (err != ESP_OK)
    {
        (void)twai_node_delete(s_twaiNode);
        s_twaiNode = NULL;
        return err;
    }

    s_rxHead = 0U;
    s_rxTail = 0U;
    s_rxOverflow = false;
    s_txHead = 0U;
    s_txDone = 0U;
    CAN_DBG_RESET();

    /* Wake SIT1051AT/3 from standby before enabling TWAI */
    (void)gpio_set_level(DOBLE_CAN_STB_GPIO, CAN_STB_NORMAL_LEVEL);
    esp_rom_delay_us(CAN_STB_WAKE_SETTLE_US);

    s_diagProto = proto;
    s_diagnosticMode = true;
    err = twai_node_enable(s_twaiNode);
    if (err != ESP_OK)
    {
        s_diagnosticMode = false;
        s_diagProto = kCanDiagProtoNone_c;
        (void)gpio_set_level(DOBLE_CAN_STB_GPIO, CAN_STB_STANDBY_LEVEL);
        (void)twai_node_delete(s_twaiNode);
        s_twaiNode = NULL;
        return err;
    }

    return ESP_OK;
}

esp_err_t CAN_ConfigureForDiagnostics(void)
{
    CAN_InitHardware();

    if (s_diagnosticMode && (s_twaiNode != NULL) && (s_diagProto == kCanDiagProtoVwtp_c))
    {
        return ESP_OK;
    }

    const twai_mask_filter_config_t filterCfg = twai_make_dual_filter(
        CAN_DIAG_CONNECT_BASE_ID,
        CAN_DIAG_CONNECT_ID_MASK,
        CAN_DIAG_DATA_DEFAULT_ID,
        CAN_STD_ID_EXACT_MASK,
        false);
    s_diagDataRxId = CAN_DIAG_DATA_DEFAULT_ID;
    return CAN_InitTwaiNode(&filterCfg, kCanDiagProtoVwtp_c);
}

esp_err_t CAN_ConfigureForIsoTp(uint32_t rxId, bool extId)
{
    if (extId ? (rxId > CAN_EXT_ID_EXACT_MASK) : (rxId > CAN_STD_ID_EXACT_MASK))
    {
        return ESP_ERR_INVALID_ARG;
    }

    CAN_InitHardware();

    const twai_mask_filter_config_t filterCfg = {
        .id = rxId,
        .mask = extId ? CAN_EXT_ID_EXACT_MASK : CAN_STD_ID_EXACT_MASK,
        .is_ext = extId,
        .dual_filter = false,
    };

    if (s_diagnosticMode && (s_twaiNode != NULL) && (s_diagProto == kCanDiagProtoIsoTp_c))
    {
        if ((s_isoTpRxId != rxId) || (s_isoTpExtId != extId))
        {
            esp_err_t err = twai_node_disable(s_twaiNode);
            if (err != ESP_OK)
            {
                return err;
            }
            err = twai_node_config_mask_filter(s_twaiNode, 0U, &filterCfg);
            if (err != ESP_OK)
            {
                (void)twai_node_enable(s_twaiNode);
                return err;
            }
            portENTER_CRITICAL(&s_canMux);
            s_isoTpRxId = rxId;
            s_isoTpExtId = extId;
            s_rxHead = 0U;
            s_rxTail = 0U;
            s_rxOverflow = false;
            portEXIT_CRITICAL(&s_canMux);
            return twai_node_enable(s_twaiNode);
        }
        return ESP_OK;
    }

    s_isoTpRxId = rxId;
    s_isoTpExtId = extId;
    return CAN_InitTwaiNode(&filterCfg, kCanDiagProtoIsoTp_c);
}

void CAN_ReleaseDiagnostics(void)
{
    s_diagnosticMode = false;
    s_diagProto = kCanDiagProtoNone_c;

    if (s_twaiNode != NULL)
    {
        (void)twai_node_disable(s_twaiNode);
        (void)twai_node_delete(s_twaiNode);
        s_twaiNode = NULL;
    }

    if (s_stbInitialized)
    {
        (void)gpio_set_level(DOBLE_CAN_STB_GPIO, CAN_STB_STANDBY_LEVEL);
    }

    portENTER_CRITICAL(&s_canMux);
    s_rxHead = 0U;
    s_rxTail = 0U;
    s_rxOverflow = false;
    s_txHead = 0U;
    s_txDone = 0U;
    portEXIT_CRITICAL(&s_canMux);
}

esp_err_t CAN_SendIsoTpFrame(uint32_t identifier, uint8_t length, const uint8_t *data, uint8_t flags)
{
    const bool isExt = ((flags & CAN_RX_FLAG_EXT) != 0U);

    if (!s_diagnosticMode || (s_twaiNode == NULL) || (data == NULL) ||
        (length == 0U) || (length > CAN_CLASSIC_DATA_MAX) ||
        ((flags & (uint8_t)~CAN_RX_FLAG_EXT) != 0U))
    {
        return ESP_ERR_INVALID_ARG;
    }

    if (isExt ? (identifier > CAN_EXT_ID_EXACT_MASK) : (identifier > CAN_STD_ID_EXACT_MASK))
    {
        return ESP_ERR_INVALID_ARG;
    }

    const uint32_t head = s_txHead;
    const uint32_t inFlight = head - s_txDone;
    if (inFlight >= CAN_DIAG_TX_POOL_SIZE)
    {
        CAN_DBG_INC(txBusyDropCount);
        return ESP_ERR_TIMEOUT;
    }

    canTxSlot_t *slot = &s_txPool[head & CAN_DIAG_TX_POOL_MASK];
    memset(&slot->frame, 0, sizeof(slot->frame));
    memcpy(slot->data, data, length);
    slot->frame.header.id = identifier;
    slot->frame.header.ide = isExt ? 1U : 0U;
    slot->frame.header.dlc = length;
    slot->frame.buffer = slot->data;
    slot->frame.buffer_len = length;

    s_txHead = head + 1U;
    esp_err_t err = twai_node_transmit(s_twaiNode, &slot->frame, 0);
    if (err != ESP_OK)
    {
        s_txHead = head;
        CAN_DBG_INC(txBusyDropCount);
        return err;
    }

    CAN_DBG_INC(txSubmittedCount);
    CAN_DBG_SET(lastTxId, (uint16_t)identifier);
    CAN_DBG_HIGH_WATER(txPoolHighWater, inFlight + 1U);
    return ESP_OK;
}

esp_err_t CAN_SendDiagnosticFrame(uint16_t identifier, uint8_t length, const uint8_t *data)
{
    return CAN_SendIsoTpFrame((uint32_t)identifier, length, data, 0U);
}

esp_err_t CAN_PopDiagnosticFrame(canRxFrame_t *frame, bool *hasFrame)
{
    if ((frame == NULL) || (hasFrame == NULL))
    {
        return ESP_ERR_INVALID_ARG;
    }

    *hasFrame = false;
    if (!s_diagnosticMode)
    {
        return ESP_OK;
    }

    if (s_rxOverflow)
    {
        portENTER_CRITICAL(&s_canMux);
        bool overflow = s_rxOverflow;
        s_rxOverflow = false;
        portEXIT_CRITICAL(&s_canMux);
        if (overflow)
        {
            return ESP_FAIL;
        }
    }

    const uint32_t tail = s_rxTail;
    if (s_rxHead == tail)
    {
        return ESP_OK;
    }

    atomic_thread_fence(memory_order_acquire);
    const canRxItem_t *item = &s_rxRing[tail & CAN_DIAG_RX_RING_MASK];
    frame->identifier = item->identifier;
    frame->length = item->length;
    frame->flags = item->flags;
    memcpy(frame->data, item->data, item->length);
    atomic_thread_fence(memory_order_release);
    s_rxTail = tail + 1U;
    *hasFrame = true;
    return ESP_OK;
}

esp_err_t CAN_FlushDiagnosticTx(uint32_t timeoutMs)
{
    if (!s_diagnosticMode || (s_twaiNode == NULL))
    {
        return ESP_OK;
    }

    esp_err_t err = twai_node_transmit_wait_all_done(s_twaiNode, (int)timeoutMs);
    if (err == ESP_ERR_TIMEOUT)
    {
        CAN_DBG_INC(txFlushTimeoutCount);
    }
    return err;
}
