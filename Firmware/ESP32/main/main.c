#include <string.h>
#include "can_twai.h"
#include "diag_config.h"
#include "doble_l2cap.h"
#include "esp_log.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

static const char *TAG = "doble_esp32";
static uint8_t s_ownAddrType;

void ble_store_config_init(void);

static int DobleBle_GapEvent(struct ble_gap_event *event, void *arg);

static void DobleBle_Advertise(void)
{
    struct ble_gap_adv_params advParams;
    struct ble_hs_adv_fields fields;
    int rc;

    memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.tx_pwr_lvl_is_present = 1;
    fields.tx_pwr_lvl = BLE_HS_ADV_TX_PWR_LVL_AUTO;
    fields.name = (uint8_t *)DOBLE_BLE_DEVICE_NAME;
    fields.name_len = (uint8_t)strlen(DOBLE_BLE_DEVICE_NAME);
    fields.name_is_complete = 1;

    rc = ble_gap_adv_set_fields(&fields);
    if (rc != 0)
    {
        ESP_LOGE(TAG, "ble_gap_adv_set_fields failed: rc=%d", rc);
        return;
    }

    memset(&advParams, 0, sizeof(advParams));
    advParams.conn_mode = BLE_GAP_CONN_MODE_UND;
    advParams.disc_mode = BLE_GAP_DISC_MODE_GEN;

    rc = ble_gap_adv_start(s_ownAddrType, NULL, BLE_HS_FOREVER,
                           &advParams, DobleBle_GapEvent, NULL);
    if (rc != 0)
    {
        ESP_LOGE(TAG, "ble_gap_adv_start failed: rc=%d", rc);
    }
}

static int DobleBle_GapEvent(struct ble_gap_event *event, void *arg)
{
    (void)arg;

    switch (event->type)
    {
        case BLE_GAP_EVENT_CONNECT:
            if (event->connect.status != 0)
            {
                ESP_LOGW(TAG, "BLE connect failed: status=%d", event->connect.status);
                DobleBle_Advertise();
            }
            else
            {
                ESP_LOGI(TAG, "BLE connected: handle=%u", event->connect.conn_handle);
            }
            return 0;

        case BLE_GAP_EVENT_DISCONNECT:
            ESP_LOGI(TAG, "BLE disconnected: reason=%d", event->disconnect.reason);
            DobleL2cap_Disconnect();
            DobleBle_Advertise();
            return 0;

        case BLE_GAP_EVENT_ADV_COMPLETE:
            DobleBle_Advertise();
            return 0;

        default:
            return 0;
    }
}

static void DobleBle_OnReset(int reason)
{
    ESP_LOGE(TAG, "NimBLE host reset: reason=%d", reason);
}

static void DobleBle_OnSync(void)
{
    int rc = ble_hs_util_ensure_addr(0);
    if (rc != 0)
    {
        ESP_LOGE(TAG, "ble_hs_util_ensure_addr failed: rc=%d", rc);
        return;
    }

    rc = ble_hs_id_infer_auto(0, &s_ownAddrType);
    if (rc != 0)
    {
        ESP_LOGE(TAG, "ble_hs_id_infer_auto failed: rc=%d", rc);
        return;
    }

    if (DobleL2cap_RegisterServer() != 0)
    {
        return;
    }

    DobleBle_Advertise();
    ESP_LOGI(TAG, "Advertising as %s (L2CAP PSM 0x%04X)", DOBLE_BLE_DEVICE_NAME, DOBLE_L2CAP_PSM);
}

static void DobleBle_HostTask(void *param)
{
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void app_main(void)
{
    esp_err_t ret = nvs_flash_init();
    if ((ret == ESP_ERR_NVS_NO_FREE_PAGES) || (ret == ESP_ERR_NVS_NEW_VERSION_FOUND))
    {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK(ret);

    /* Put SIT1051AT/3 STB pin into standby until a diagnostic session begins */
    CAN_InitHardware();

    ESP_ERROR_CHECK(nimble_port_init());

    ble_hs_cfg.reset_cb = DobleBle_OnReset;
    ble_hs_cfg.sync_cb = DobleBle_OnSync;
    ble_hs_cfg.store_status_cb = ble_store_util_status_rr;
    ble_hs_cfg.sm_io_cap = BLE_SM_IO_CAP_NO_IO;
    ble_hs_cfg.sm_bonding = 0;
    ble_hs_cfg.sm_mitm = 0;
    ble_hs_cfg.sm_sc = 1;

    ble_svc_gap_init();
    ble_svc_gatt_init();
    (void)ble_svc_gap_device_name_set(DOBLE_BLE_DEVICE_NAME);

    if (DobleL2cap_Init() != 0)
    {
        ESP_LOGE(TAG, "DobleL2cap_Init failed");
        return;
    }

    ble_store_config_init();
    nimble_port_freertos_init(DobleBle_HostTask);
}
