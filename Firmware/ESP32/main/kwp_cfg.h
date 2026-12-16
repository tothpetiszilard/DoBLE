/* Partial implementation of Keyword Protocol 2000 */

#ifndef KWP2000_CFG_H_
#define KWP2000_CFG_H_

#include "vwtp.h"

#define KWP_TP_OK               (VWTP_OK)
#define KWP_TP_ERR              (VWTP_ERR)

#define KWP_TIMEOUT_1SEC        (20U)
#define KWP_TIMEOUT_5SECS       (100U)

#define Kwp_ConnectTp(ecuId)    (VwTp_Connect(ecuId))
#define Kwp_DisconnectTp()      (VwTp_Disconnect(0U))
#define Kwp_SendTp(msg)         (VwTp_Send(0U, msg, sizeof(msg)))
#define Kwp_SendTpLen(msg, len) (VwTp_Send(0U, msg, len))

#endif /* KWP2000_CFG_H_ */
