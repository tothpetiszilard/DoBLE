#ifndef DOBLE_L2CAP_H_
#define DOBLE_L2CAP_H_

#include <stdint.h>
#include "host/ble_l2cap.h"

int DobleL2cap_Init(void);
int DobleL2cap_RegisterServer(void);
void DobleL2cap_Disconnect(void);

#endif /* DOBLE_L2CAP_H_ */
