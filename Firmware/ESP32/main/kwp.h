/* Partial implementation of Keyword Protocol 2000 */

#ifndef KWP2000_H_
#define KWP2000_H_

#include <stdint.h>

#define KWP_OK           (0U)
#define KWP_ERR          (1U)
#define KWP_PENDING      (2U)
#define KWP_MORE    (3U)

/* Max KWP message size (SID + parameters) carried by the 256-byte TP2.0 buffers */
#define KWP_MAX_DATA_LEN (254U)

typedef uint8_t Kwp_ReturnType;

extern Kwp_ReturnType Kwp_Init(void);
extern Kwp_ReturnType Kwp_DeInit(void);
extern void Kwp_Process(void);
extern void Kwp_Tick(void);

extern Kwp_ReturnType Kwp_Request(uint8_t ecuId, const uint8_t *reqPtr, uint16_t reqLen);
/* KWP_MORE returns an identification record without completing the request. */
extern Kwp_ReturnType Kwp_GetResponse(const uint8_t **dataPtr, uint16_t *lenPtr);
extern void Kwp_CancelRequest(void);

extern void Kwp_Receive(uint8_t *dataPtr, uint16_t len);
extern void Kwp_TxConfirmation(uint8_t result);

#endif /* KWP2000_H_ */
