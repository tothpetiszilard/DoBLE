#include "vwtp_cfg.h"

#include "kwp.h"

VwTp_ChannelType vwtp_channels[1] = {
    {
        .cfg = {
            .mode = VWTP_DIAG,
            .rxId = 0U,
            .txId = 0x200U,
            .blockSize = 0x0FU,
            .ackTimeout = 0x8FU,
            .ips = 0x4FU,
            .txConfirmation = Kwp_TxConfirmation,
            .rxIndication = Kwp_Receive,
        },
    },
};
