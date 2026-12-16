/*! *********************************************************************************
 * \defgroup app
 * @{
 ********************************************************************************** */
/*! *********************************************************************************
* Copyright 2015, Freescale Semiconductor, Inc.
* Copyright 2016-2019 NXP
* All rights reserved.
*
* \file
*
* This file is the app configuration file which is pre included.
*
* SPDX-License-Identifier: BSD-3-Clause
********************************************************************************** */


#ifndef APP_PREINCLUDE_H
#define APP_PREINCLUDE_H

/*! *********************************************************************************
 * 	Board Configuration
 ********************************************************************************** */
/* Disable unused keyboard module */
#define gKeyBoardSupported_d    0
#define gKBD_KeysCount_c        0

/* Specifies the number of physical LEDs on the target board */
#define gLEDsOnTargetBoardCnt_c 4

/* Specifies if the LED operation is inverted. LED On = GPIO Set */
#define gLED_InvertedMode_d     1

/* External SPI EEPROM is not used (OTAP removed) */
#define gEepromType_d           gEepromDevice_None_c

/*! *********************************************************************************
 * 	App Configuration
 ********************************************************************************** */
 /*! Maximum number of connections supported for this application */
#define gAppMaxConnections_c           1

/*! Number of credit-based channels supported */
#define gL2caMaxLeCbChannels_c         2

/*! Enable/disable use of bonding capability */
#define gAppUseBonding_d   1

/*! Enable/disable use of pairing procedure */
#define gAppUsePairing_d   1

/*! Enable/disable use of privacy */
#define gAppUsePrivacy_d   0

#define gPasskeyValue_c                999999

#if (gAppUseBonding_d) && (!gAppUsePairing_d)
  #error "Enable pairing to make use of bonding"
#endif

/*! Repeated Attempts - Mitigation for pairing attacks */
#define gRepeatedAttempts_d             0

/*! *********************************************************************************
 * 	Framework Configuration
 ********************************************************************************** */
/* enable NVM to be used as non volatile storage management by the host stack */
#define gAppUseNvm_d                    1

/* Defines Num of Serial Manager interfaces */
#define gSerialManagerMaxInterfaces_c   0

/* Defines Size for Timer Task*/
#define gTmrTaskStackSize_c  500

/* Defines pools by block size and number of blocks. Must be aligned to 4 bytes.*/
#define AppPoolsDetails_c \
         _block_size_  88  _number_of_blocks_    7 _eol_  \
         _block_size_ 256  _number_of_blocks_    2 _eol_  \
         _block_size_ 312  _number_of_blocks_    2 _eol_  \
         _block_size_ 392  _number_of_blocks_    1 _eol_

/* Defines number of timers needed by the application */
#define gTmrApplicationTimers_c         2

/* Defines number of timers needed by the protocol stack */
#if defined(gAppMaxConnections_c) && defined(gL2caMaxLeCbChannels_c)
    #define gTmrStackTimers_c (3 + (gAppMaxConnections_c * 2) + gL2caMaxLeCbChannels_c)
#else
    #define gTmrStackTimers_c (7)
#endif

/* Set this define TRUE if the PIT frequency is an integer number of MHZ */
#define gTMR_PIT_FreqMultipleOfMHZ_d    0

/* Enables / Disables the precision timers platform component */
#define gTimestamp_Enabled_d            0

/* Enable/Disable PowerDown functionality in PwrLib */
#define cPWR_UsePowerDownMode           0

/* Enable/Disable BLE Link Layer DSM */
#define cPWR_BLE_LL_Enable              0

/* Default Deep Sleep Mode*/
#define cPWR_DeepSleepMode              3

/*! *********************************************************************************
 * 	RTOS Configuration
 ********************************************************************************** */
/* Defines the RTOS used */
#define FSL_RTOS_FREE_RTOS      1

/* Defines number of OS events used */
#define osNumberOfEvents        5

/* Defines main task stack size */
#define gMainThreadStackSize_c  1024

/* Defines total heap size used by the OS */
#define gTotalHeapSize_c        11000

/*
 * Unified RTOS Task Priority Table (OSA priority scale: lower = higher FreeRTOS priority;
 * PRIORITY_OSA_TO_RTOS(p) = configMAX_PRIORITIES - p - 2 = 16 - p).
 *
 *  Task             | OSA | FreeRTOS | Role
 *  -----------------+-----+----------+--------------------------------------------
 *  FreeRTOS Tmr Svc |  -  |    17    | Deferred ISR event-group signaling
 *  BLE Controller   |  1  |    15    | Hard real-time BLE link layer
 *  Framework Timers |  2  |    14    | BLE stack and application timers (TMR_Task)
 *  BLE Host         |  4  |    12    | L2CAP / GAP / GATT / SMP host stack
 *  App Main         |  6  |    10    | BLE application event loop & L2CAP dispatch
 *  DiagCore         |  7  |     9    | Event-driven CAN / VWTP2.0 / KWP2000 engine
 *  App Idle (NVM)   | 15  |     1    | Background NvIdle() loop (just above IDLE=0)
 *  FreeRTOS Idle    |  -  |     0    | Kernel idle task
 */
#define gControllerTaskPriority_c       (1U)
#define gTmrTaskPriority_c              (2U)
#define gHost_TaskPriority_c            (4U)
#define gMainThreadPriority_c           (6U)
#define gDiagTaskPriority_c             (7U)
#define gAppIdleTaskPriority_c          (15U)

/*! *********************************************************************************
 * 	Diagnostics & CAN Debug Instrumentation Options
 *  Override via compiler flags (-DDIAG_DEBUG_ENABLE=0) or edit defaults below.
 ********************************************************************************** */
#ifndef DIAG_DEBUG_ENABLE
#ifdef DEBUG
#define DIAG_DEBUG_ENABLE               (1)
#else
#define DIAG_DEBUG_ENABLE               (0)
#endif
#endif

#ifndef CAN_DEBUG_STATS_ENABLE
#define CAN_DEBUG_STATS_ENABLE          (DIAG_DEBUG_ENABLE)
#endif

#ifndef DIAG_DEBUG_TRACE_FRAMES
#define DIAG_DEBUG_TRACE_FRAMES         (DIAG_DEBUG_ENABLE)
#endif
           
/*! *********************************************************************************
 * 	BLE Stack Configuration
 ********************************************************************************** */


/*! *********************************************************************************
 * 	NVM Module Configuration - gAppUseNvm_d shall be defined above as 1 or 0
 ********************************************************************************** */    
             
#if gAppUseNvm_d
    /* configure NVM module */
    #define  gNvStorageIncluded_d                (1)
    #define  gNvFragmentation_Enabled_d          (1)
    #define  gNvUseFlexNVM_d                     (0)
    #if gNvUseFlexNVM_d
        #define  gUnmirroredFeatureSet_d         (0)
    #else
        #define  gUnmirroredFeatureSet_d         (1)
    #endif
    #define  gNvRecordsCopiedBufferSize_c        (128)
#endif

/*! *********************************************************************************
 * 	Memory Pools Configuration
 ********************************************************************************** */ 
             
/* Defines pools by block size and number of blocks. Must be aligned to 4 bytes.
 * DO NOT MODIFY THIS DIRECTLY. CONFIGURE AppPoolsDetails_c
 * If gMaxBondedDevices_c increases, adjust memory pools
*/
#define PoolsDetails_c \
	 AppPoolsDetails_c


#endif /* APP_PREINCLUDE_H */

/*! *********************************************************************************
 * @}
 ********************************************************************************** */
