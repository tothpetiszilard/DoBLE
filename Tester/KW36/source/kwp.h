/* Partial implementation of Keyword Protocol 2000 */

#ifndef KWP2000_H_
#define KWP2000_H_

#include <stdint.h>

#define KWP_OK      (0U)
#define KWP_ERR     (1U)
#define KWP_PENDING (2U)

typedef uint8_t Kwp_ReturnType;

extern Kwp_ReturnType Kwp_Init(void);
extern Kwp_ReturnType Kwp_DeInit(void);
extern void Kwp_Process(void);
extern void Kwp_Tick(void);

extern Kwp_ReturnType Kwp_RequestData(uint8_t ecuId, uint8_t did);
extern Kwp_ReturnType Kwp_GetDataFromECU(uint8_t *const dataPtr);
extern void Kwp_CancelRequest(void);

extern void Kwp_Receive(uint8_t *dataPtr, uint16_t len);
extern void Kwp_TxConfirmation(uint8_t result);

#endif /* KWP2000_H_ */

