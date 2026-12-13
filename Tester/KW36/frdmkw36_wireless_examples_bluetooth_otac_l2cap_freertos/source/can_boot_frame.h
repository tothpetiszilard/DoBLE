#ifndef CAN_BOOT_FRAME_H
#define CAN_BOOT_FRAME_H

#include "fsl_common.h"

typedef enum _can_mode
{
    kCanModeClassic_c = 0U,
    kCanModeFd_c = 1U
} canMode_t;

status_t CAN_SetModeAndTransmit(canMode_t mode);

#endif
