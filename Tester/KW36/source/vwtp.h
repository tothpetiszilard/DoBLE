#ifndef VWTP_20_H_
#define VWTP_20_H_

#include <stdint.h>

#define VWTP_OK         ((uint8_t)0U)
#define VWTP_ERR        ((uint8_t)1U)
#define VWTP_PENDING    ((uint8_t)2U)

typedef uint8_t VwTp_ReturnType;

extern VwTp_ReturnType VwTp_Init(void);
extern void VwTp_Process(void);
extern void VwTp_Tick(void);
extern VwTp_ReturnType VwTp_Connect(uint8_t ecuId);
extern void VwTp_Disconnect(uint8_t chId);
extern VwTp_ReturnType VwTp_Send(uint8_t chId, const uint8_t *buffer, uint16_t len);
extern void VwTp_Receive(uint16_t canId, uint8_t dlc, const uint8_t *dataPtr);

#endif /* VWTP_20_H_ */

