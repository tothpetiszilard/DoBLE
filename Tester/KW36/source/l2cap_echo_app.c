/*! *********************************************************************************
* \addtogroup BLE DoBLE L2CAP
* @{
********************************************************************************** */
/*! *********************************************************************************
* Copyright (c) 2015, Freescale Semiconductor, Inc.
* Copyright 2016-2020 NXP
* All rights reserved.
*
* \file
*
* This file is the source file for the BLE DoBLE test application
*
* SPDX-License-Identifier: BSD-3-Clause
********************************************************************************** */

/************************************************************************************
*************************************************************************************
* Include
*************************************************************************************
************************************************************************************/
#include "EmbeddedTypes.h"

/* Framework / Drivers */
#include "LED.h"
#include "TimersManager.h"
#include "Panic.h"
#if (cPWR_UsePowerDownMode)
#include "PWR_Interface.h"
#endif

/* BLE Host Stack */
#include "gatt_interface.h"
#include "gatt_server_interface.h"
#include "gatt_database.h"
#include "gap_interface.h"
#include "gatt_db_app_interface.h"
#include "gatt_db_handles.h"

/* Profile / Services */
#include "device_info_interface.h"

/* Connection Manager */
#include "ble_conn_manager.h"

#include "board.h"
#include "ApplMain.h"
#include "can_boot_frame.h"
#include "l2cap_echo_app.h"
#include "l2cap_echo.h"

/************************************************************************************
*************************************************************************************
* Private type definitions
*************************************************************************************
************************************************************************************/
typedef enum
{
#if gAppUseBonding_d
    fastWhiteListAdvState_c,
#endif
    fastAdvState_c,
    slowAdvState_c
} advType_t;

typedef struct advState_tag
{
    bool_t      advOn;
    advType_t   advType;
} advState_t;

/************************************************************************************
*************************************************************************************
* Private memory declarations
*************************************************************************************
************************************************************************************/

static deviceId_t   mPeerDeviceId = gInvalidDeviceId_c;

/* Advertising related local variables */
static advState_t   mAdvState;
static tmrTimerID_t mAdvTimerId;
static uint32_t     mAdvTimerTimeout = 0;

/* Service Data */
static disConfig_t  disServiceConfig = {(uint16_t)service_device_info};

/************************************************************************************
*************************************************************************************
* Private functions prototypes
*************************************************************************************
************************************************************************************/

/* Gatt and Att callbacks */
static void BleApp_AdvertisingCallback(gapAdvertisingEvent_t *pAdvertisingEvent);
static void BleApp_ConnectionCallback(deviceId_t peerDeviceId, gapConnectionEvent_t *pConnectionEvent);
static void BleApp_GattServerCallback(deviceId_t deviceId, gattServerEvent_t *pServerEvent);

static void BleApp_Config(void);
static void BleApp_Advertise(void);
static void AdvertisingTimerCallback(void *pParam);

/************************************************************************************
*************************************************************************************
* Public functions
*************************************************************************************
************************************************************************************/

/*! *********************************************************************************
* \brief    Initializes application specific functionality before the BLE stack init.
*
********************************************************************************** */
void BleApp_Init(void)
{
    if (CAN_SetModeAndTransmit(kCanModeClassic_c) != kStatus_Success)
    {
        panic(0, 0, 0, 0);
    }
}

/*! *********************************************************************************
* \brief    Starts the BLE application.
*
********************************************************************************** */
void BleApp_Start(void)
{
    if (mPeerDeviceId == gInvalidDeviceId_c)
    {
#if gAppUseBonding_d
        if (gcBondedDevices > 0U)
        {
            mAdvState.advType = fastWhiteListAdvState_c;
        }
        else
        {
            mAdvState.advType = fastAdvState_c;
        }
#else
        mAdvState.advType = fastAdvState_c;
#endif

        BleApp_Advertise();
    }
}

/*! *********************************************************************************
* \brief        Handles BLE generic callback.
*
* \param[in]    pGenericEvent    Pointer to gapGenericEvent_t.
********************************************************************************** */
void BleApp_GenericCallback(gapGenericEvent_t *pGenericEvent)
{
    /* Call BLE Conn Manager */
    BleConnManager_GenericEvent(pGenericEvent);

    switch (pGenericEvent->eventType)
    {
        case gInitializationComplete_c:
            BleApp_Config();
            break;

        case gAdvertisingParametersSetupComplete_c:
            (void)Gap_SetAdvertisingData(&gAppAdvertisingData, &gAppScanRspData);
            break;

        case gAdvertisingDataSetupComplete_c:
            (void)App_StartAdvertising(BleApp_AdvertisingCallback, BleApp_ConnectionCallback);
            break;

        case gAdvertisingSetupFailed_c:
            panic(0, 0, 0, 0);
            break;

        default:
            break;
    }
}

/************************************************************************************
*************************************************************************************
* Private functions
*************************************************************************************
************************************************************************************/

/*! *********************************************************************************
* \brief        Configures BLE Stack after initialization.
*
********************************************************************************** */
static void BleApp_Config(void)
{
    /* Common GAP configuration */
    BleConnManager_GapCommonConfig();

    /* Register stack callbacks */
    (void)App_RegisterGattServerCallback(BleApp_GattServerCallback);

    mAdvState.advOn = FALSE;

    /* Start Device Information Service */
    (void)Dis_Start(&disServiceConfig);

    if (L2capEcho_Config() != gBleSuccess_c)
    {
        panic(0, 0, 0, 0);
    }

    /* Allocate advertising timer */
    mAdvTimerId = TMR_AllocateTimer();

    BleApp_Start();
}

/*! *********************************************************************************
* \brief        Configures GAP Advertise parameters. Advertise will start after
*               the parameters are set.
*
********************************************************************************** */
static void BleApp_Advertise(void)
{
    switch (mAdvState.advType)
    {
#if gAppUseBonding_d
        case fastWhiteListAdvState_c:
            gAdvParams.minInterval = gFastConnMinAdvInterval_c;
            gAdvParams.maxInterval = gFastConnMaxAdvInterval_c;
            gAdvParams.filterPolicy = gProcessWhiteListOnly_c;
            mAdvTimerTimeout = gFastConnWhiteListAdvTime_c;
            break;
#endif
        case fastAdvState_c:
            gAdvParams.minInterval = gFastConnMinAdvInterval_c;
            gAdvParams.maxInterval = gFastConnMaxAdvInterval_c;
            gAdvParams.filterPolicy = gProcessAll_c;
            mAdvTimerTimeout = gFastConnAdvTime_c - gFastConnWhiteListAdvTime_c;
            break;

        case slowAdvState_c:
            gAdvParams.minInterval = gReducedPowerMinAdvInterval_c;
            gAdvParams.maxInterval = gReducedPowerMinAdvInterval_c;
            gAdvParams.filterPolicy = gProcessAll_c;
            mAdvTimerTimeout = gReducedPowerAdvTime_c;
            break;

        default:
            break;
    }

    /* Set advertising parameters */
    (void)Gap_SetAdvertisingParameters(&gAdvParams);
}

/*! *********************************************************************************
* \brief        Handles BLE Advertising callback from host stack.
*
* \param[in]    pAdvertisingEvent    Pointer to gapAdvertisingEvent_t.
********************************************************************************** */
static void BleApp_AdvertisingCallback(gapAdvertisingEvent_t *pAdvertisingEvent)
{
    switch (pAdvertisingEvent->eventType)
    {
        case gAdvertisingStateChanged_c:
            mAdvState.advOn = !mAdvState.advOn;

            if (mAdvState.advOn)
            {
                LED_StopFlashingAllLeds();
                Led1Flashing();
                (void)TMR_StartLowPowerTimer(mAdvTimerId, gTmrLowPowerSecondTimer_c,
                                             TmrSeconds(mAdvTimerTimeout), AdvertisingTimerCallback, NULL);
            }
            break;

        case gAdvertisingCommandFailed_c:
            Led2On();
            panic(0, 0, 0, 0);
            break;

        default:
            break;
    }
}

/*! *********************************************************************************
* \brief        Handles BLE Connection callback from host stack.
*
* \param[in]    peerDeviceId        Peer device ID.
* \param[in]    pConnectionEvent    Pointer to gapConnectionEvent_t.
********************************************************************************** */
static void BleApp_ConnectionCallback(deviceId_t peerDeviceId, gapConnectionEvent_t *pConnectionEvent)
{
    /* Connection Manager to handle Host Stack interactions */
    BleConnManager_GapPeripheralEvent(peerDeviceId, pConnectionEvent);

    switch (pConnectionEvent->eventType)
    {
        case gConnEvtConnected_c:
            mAdvState.advOn = FALSE;
            (void)TMR_StopTimer(mAdvTimerId);
            mPeerDeviceId = peerDeviceId;

            LED_StopFlashingAllLeds();
            Led1On();

#if (cPWR_UsePowerDownMode)
            PWR_DisallowDeviceToSleep();
#endif
            break;

        case gConnEvtDisconnected_c:
            mPeerDeviceId = gInvalidDeviceId_c;

            /* Close the VWTP channel and release CAN diagnostics */
            L2capEcho_Disconnect();

            LED_StopFlashingAllLeds();
            Led1Flashing();
            Led2Flashing();
            Led3Flashing();
            Led4Flashing();

            BleApp_Start();
            break;

        default:
            break;
    }
}

/*! *********************************************************************************
* \brief        Handles GATT server callback from host stack.
*
* \param[in]    deviceId        Peer device ID.
* \param[in]    pServerEvent    Pointer to gattServerEvent_t.
********************************************************************************** */
static void BleApp_GattServerCallback(deviceId_t deviceId, gattServerEvent_t *pServerEvent)
{
    switch (pServerEvent->eventType)
    {
        case gEvtError_c:
        {
            attErrorCode_t attError = (attErrorCode_t)(pServerEvent->eventData.procedureError.error & 0xFFU);
            if ((attError == gAttErrCodeInsufficientEncryption_c)    ||
                (attError == gAttErrCodeInsufficientAuthorization_c) ||
                (attError == gAttErrCodeInsufficientAuthentication_c))
            {
#if gAppUsePairing_d
#if gAppUseBonding_d
                bool_t isBonded = FALSE;

                if ((gBleSuccess_c == Gap_CheckIfBonded(deviceId, &isBonded, NULL)) &&
                    (TRUE == isBonded))
#endif /* gAppUseBonding_d */
                {
                    (void)Gap_SendSlaveSecurityRequest(deviceId, &gPairingParameters);
                }
#endif /* gAppUsePairing_d */
            }
            break;
        }

        default:
            break;
    }
}

/*! *********************************************************************************
* \brief        Handles advertising timer callback.
*
* \param[in]    pParam        Callback parameters.
********************************************************************************** */
static void AdvertisingTimerCallback(void *pParam)
{
    (void)pParam;

    (void)Gap_StopAdvertising();

    switch (mAdvState.advType)
    {
#if gAppUseBonding_d
        case fastWhiteListAdvState_c:
            mAdvState.advType = fastAdvState_c;
            break;
#endif
        case fastAdvState_c:
            mAdvState.advType = slowAdvState_c;
            break;

        default:
            break;
    }

    BleApp_Advertise();
}
/*! *********************************************************************************
* @}
********************************************************************************** */
